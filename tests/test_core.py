"""Core-flow tests: weighment, labels, bundle and stock transitions, dispatch (incl. concurrency), permissions,
site isolation, payroll lock, consent, outbox idempotency and offline replay.  Run:  python3 -m unittest -v"""
import json, os, tempfile, threading, unittest, urllib.request, urllib.error
from http.server import ThreadingHTTPServer

TMP = tempfile.mkdtemp()
os.environ["SANGHAVI_DB"] = os.path.join(TMP, "test.sqlite3")
os.environ["QUIET"] = "1"
from app import db, seed, services as S, services_bc as Bc, api  # noqa: E402
from app.db import connect, tx, one, AppError  # noqa: E402
import server  # noqa: E402


def U(con, name):
    u = one(con, "SELECT * FROM users WHERE username=?", (name,))
    u["perms"] = api.ROLES[u["role"]]
    u["sites"] = [int(x) for x in u["sites"].split(",")] if u["sites"] else None
    return u


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seed.reset(os.environ["SANGHAVI_DB"])

    def setUp(self):
        self.con = connect()
        self.admin, self.helper, self.disp = U(self.con, "admin"), U(self.con, "helper"), U(self.con, "dispatch")

    def tearDown(self):
        self.con.close()

    def read(self, machine_code="M01", weight=21.3, mode="STABLE"):
        dev = one(self.con, "SELECT d.id FROM devices d JOIN machines m ON m.id=d.machine_id WHERE m.code=? AND d.kind='SCALE'", (machine_code,))["id"]
        with tx(self.con):
            S.sim_set(self.con, self.admin, dev, mode, weight, 0)
            return dev, S.scale_read(self.con, dev)

    def make_bundle(self, weight=21.3):
        _, r = self.read(weight=weight)
        m = one(self.con, "SELECT id FROM machines WHERE code='M01'")["id"]
        p = one(self.con, "SELECT id FROM products WHERE sku='FLT-16-30-500'")["id"]
        with tx(self.con):
            return S.create_bundle(self.con, self.helper, {"machine_id": m, "product_id": p, "capture_id": r["capture_id"], "shift": "DAY"})


class TestWeighmentAndLabels(Base):
    def test_bundle_from_fresh_stable_reading_and_label_has_no_weight(self):
        res = self.make_bundle(22.417)
        b = res["bundle"]
        self.assertEqual(b["status"], "AVAILABLE")
        self.assertAlmostEqual(b["weight"], 22.417, places=3)
        payload = json.loads(res["label"]["qr_payload"])
        self.assertEqual(set(payload), {"id", "m", "d", "s", "n"})
        self.assertNotIn("22.417", json.dumps(res["label"]))
        self.assertNotIn("weight", json.dumps(res["label"]).lower())

    def test_reading_cannot_be_reused(self):
        _, r = self.read()
        m = one(self.con, "SELECT id FROM machines WHERE code='M01'")["id"]
        p = one(self.con, "SELECT id FROM products WHERE sku='FLT-16-30-500'")["id"]
        body = {"machine_id": m, "product_id": p, "capture_id": r["capture_id"], "shift": "DAY"}
        with tx(self.con): S.create_bundle(self.con, self.helper, body)
        with self.assertRaises(AppError) as e:
            with tx(self.con): S.create_bundle(self.con, self.helper, body)
        self.assertEqual(e.exception.status, 409)

    def test_unstable_and_disconnected_scale_block_printing(self):
        dev, r = self.read(mode="UNSTABLE")
        self.assertFalse(r["stable"])
        m = one(self.con, "SELECT id FROM machines WHERE code='M01'")["id"]
        p = one(self.con, "SELECT id FROM products WHERE sku='FLT-16-30-500'")["id"]
        with self.assertRaises(AppError):
            with tx(self.con): S.create_bundle(self.con, self.helper, {"machine_id": m, "product_id": p, "capture_id": r["capture_id"], "shift": "DAY"})
        with tx(self.con): S.sim_set(self.con, self.admin, dev, "DISCONNECTED", None, None)
        with self.assertRaises(AppError) as e:
            with tx(self.con): S.scale_read(self.con, dev)
        self.assertEqual(e.exception.status, 503)
        with tx(self.con): S.sim_set(self.con, self.admin, dev, "STABLE", 21.0, 0)

    def test_reprint_and_retry_keep_ids_and_stock(self):
        res = self.make_bundle()
        uid = res["bundle"]["uid"]
        count = lambda: self.con.execute("SELECT COUNT(*) FROM bundles").fetchone()[0]
        moves = lambda: self.con.execute("SELECT COUNT(*) FROM stock_moves").fetchone()[0]
        n_b, n_m = count(), moves()
        with tx(self.con): S.reprint(self.con, self.helper, uid, "Label torn")
        self.assertEqual((count(), moves()), (n_b, n_m))
        jobs = self.con.execute("SELECT COUNT(*) FROM print_jobs WHERE bundle_id=?", (res["bundle"]["id"],)).fetchone()[0]
        self.assertEqual(jobs, 2)


class TestDispatch(Base):
    def _shipment(self):
        o = one(self.con, "SELECT id FROM orders WHERE no='SO-00002'")["id"]
        with tx(self.con):
            return S.create_shipment(self.con, self.disp, {"order_id": o, "vehicle": "MH19 TEST"})

    def test_duplicate_scan_confirm_lock_and_second_dispatch_rejected(self):
        uid = self.make_bundle()["bundle"]["uid"]
        s = self._shipment()
        with tx(self.con): S.scan(self.con, self.disp, s["id"], uid)
        with self.assertRaises(AppError) as e:
            with tx(self.con): S.scan(self.con, self.disp, s["id"], uid)
        self.assertIn("Duplicate", e.exception.msg)
        with tx(self.con): S.confirm_shipment(self.con, self.disp, s["id"])
        self.assertEqual(S.get_bundle(self.con, uid)["status"], "DISPATCHED")
        with self.assertRaises(AppError):
            with tx(self.con): S.scan(self.con, self.disp, s["id"], uid)   # locked
        s2 = self._shipment()
        with self.assertRaises(AppError) as e:
            with tx(self.con): S.scan(self.con, self.disp, s2["id"], uid)  # already dispatched
        self.assertIn("DISPATCHED", e.exception.msg)

    def test_concurrent_scans_only_one_wins(self):
        uid = self.make_bundle()["bundle"]["uid"]
        s1, s2 = self._shipment(), self._shipment()
        results, barrier = [], threading.Barrier(2)

        def go(sid):
            con = connect()
            barrier.wait()
            try:
                with tx(con): S.scan(con, self.disp, sid, uid)
                results.append("ok")
            except AppError as e:
                results.append(e.status)
            finally:
                con.close()
        ts = [threading.Thread(target=go, args=(x["id"],)) for x in (s1, s2)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(sorted(map(str, results)), ["409", "ok"])
        n = self.con.execute("SELECT COUNT(*) FROM shipment_lines sl JOIN bundles b ON b.id=sl.bundle_id WHERE b.uid=? AND removed=0", (uid,)).fetchone()[0]
        self.assertEqual(n, 1)

    def test_bundles_not_double_counted_in_stock(self):
        inv = S.inventory_summary(self.con, 1)
        self.assertFalse([q for q in inv["quantity"] if q["item_type"] == "PROD" and q["kind"] == "FG" and
                          one(self.con, "SELECT tracking FROM products WHERE id=?", (q["item_id"],))["tracking"] == "SERIAL"])

    def test_return_requires_inspection(self):
        uid = self.make_bundle()["bundle"]["uid"]
        s = self._shipment()
        with tx(self.con):
            S.scan(self.con, self.disp, s["id"], uid); S.confirm_shipment(self.con, self.disp, s["id"])
            r = S.create_return(self.con, self.disp, uid, "Transit damage")
        self.assertEqual(S.get_bundle(self.con, uid)["status"], "RETURNED_PENDING")
        with tx(self.con): S.inspect_return(self.con, U(self.con, "supervisor"), r["id"], "DAMAGED", "Crushed")
        self.assertEqual(S.get_bundle(self.con, uid)["status"], "DAMAGED")


class TestStockAndControls(Base):
    def test_negative_stock_blocked_and_reversal_needs_reason(self):
        wh = S.wh_of(self.con, 1, "RM")
        mat = one(self.con, "SELECT id FROM materials WHERE code='LABEL'")["id"]
        bal = S.balance(self.con, "MAT", mat, wh)
        with self.assertRaises(AppError):
            with tx(self.con): S.post_move(self.con, "t", 1, wh, "MAT", mat, -(bal + 1), "PCS", "TEST", "T1", S.biz_date(self.con))
        mid = one(self.con, "SELECT id FROM stock_moves ORDER BY id DESC LIMIT 1")["id"]
        with self.assertRaises(AppError):
            with tx(self.con): S.reverse_move(self.con, self.admin, mid, "")

    def test_stocktake_variance_posts_only_after_approval(self):
        wh = S.wh_of(self.con, 1, "RM")
        mat = one(self.con, "SELECT id FROM materials WHERE code='HDPE'")["id"]
        book = S.balance(self.con, "MAT", mat, wh)
        n = self.con.execute("SELECT COUNT(*) FROM stock_moves").fetchone()[0]
        with tx(self.con): st = S.stocktake_count(self.con, self.admin, {"warehouse_id": wh, "item_id": mat, "physical": book - 5})
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM stock_moves").fetchone()[0], n)
        with tx(self.con): S.stocktake_approve(self.con, U(self.con, "supervisor"), st["id"], "Count variance")
        self.assertAlmostEqual(S.balance(self.con, "MAT", mat, wh), book - 5, places=3)

    def test_payroll_lock_blocks_attendance(self):
        hr = U(self.con, "hr")
        per = one(self.con, "SELECT * FROM pay_periods WHERE kind='WEEKLY' AND status='OPEN'")
        with tx(self.con): Bc.lock_period(self.con, hr, per["id"])
        e = one(self.con, "SELECT id FROM employees WHERE pay_basis='DAILY' AND site_id=1")
        with self.assertRaises(AppError) as ex:
            with tx(self.con): Bc.mark_attendance(self.con, hr, {"employee_id": e["id"], "biz_date": per["start"], "status": "P"})
        self.assertEqual(ex.exception.status, 409)

    def test_opt_out_blocks_marketing_and_outbox_retry_does_not_duplicate(self):
        comms = U(self.con, "comms")
        with tx(self.con): c = Bc.inject_inbound(self.con, comms, {"channel": "WHATSAPP", "contact": "+91-90000-66666", "name": "T", "body": "STOP"})
        self.assertFalse(S.consent_ok(self.con, "+91-90000-66666", "WHATSAPP"))
        with tx(self.con): ob = S.enqueue(self.con, "mkt-test-1", "WHATSAPP", "+91-90000-66666", "Offer", "MARKETING", "T")
        self.assertEqual(ob["status"], "BLOCKED")
        with tx(self.con):
            o1 = S.enqueue(self.con, "tx-test-1", "WHATSAPP", "+91-90000-10001", "Hi", "TRANSACTIONAL", "T")
            o2 = S.enqueue(self.con, "tx-test-1", "WHATSAPP", "+91-90000-10001", "Hi", "TRANSACTIONAL", "T")
        self.assertEqual(o1["id"], o2["id"])
        with tx(self.con): S.dispatch_outbox(self.con, fail_recipient="+91-90000-10001")
        with tx(self.con): Bc.retry_outbox(self.con, comms, o1["id"]); S.dispatch_outbox(self.con)
        row = one(self.con, "SELECT * FROM outbox WHERE id=?", (o1["id"],))
        self.assertEqual(row["status"], "DELIVERED")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM outbox WHERE idem_key='tx-test-1'").fetchone()[0], 1)


class TestHttpPermissions(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def call(self, path, tok, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/{path}", data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
        try:
            r = urllib.request.urlopen(req); return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_roles_enforced_server_side(self):
        self.assertEqual(self.call("list/employees", "demo-helper")[0], 403)
        self.assertEqual(self.call("admin/reset", "demo-supervisor", {"confirm": "RESET"})[0], 403)
        self.assertEqual(self.call("ship/confirm", "demo-sales", {"shipment_id": 1})[0], 403)
        self.assertEqual(self.call("me", "nope")[0], 401)

    def test_wages_hidden_from_management(self):
        s, d = self.call("list/employees", "demo-management")
        self.assertEqual(s, 200)
        self.assertTrue(all(r["wage"] == "•••" for r in d["rows"]))
        s, d = self.call("list/employees", "demo-hr")
        self.assertTrue(all(isinstance(r["wage"], (int, float)) for r in d["rows"]))

    def test_site_isolation(self):
        s, d = self.call("list/bundles?size=500", "demo-helper")
        self.assertTrue(d["rows"] and all(r["site_id"] == 1 for r in d["rows"]))
        vrk = one(self.con, "SELECT id FROM machines WHERE site_id=2 LIMIT 1")["id"]
        self.assertEqual(self.call(f"station?machine_id={vrk}", "demo-helper")[0], 403)

    def raw(self, path, tok):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/{path}", headers={"Authorization": "Bearer " + tok})
        try:
            r = urllib.request.urlopen(req); return r.status, r.headers.get("Content-Type"), r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type"), e.read()

    def test_pdf_documents_and_their_permissions(self):
        for path, tok in (("pdf/quote?id=1", "demo-sales"), ("pdf/challan?id=1", "demo-dispatch"), ("pdf/payslip?id=1", "demo-hr"),
                          ("pdf/payslip?id=1&employee=E001", "demo-hr")):
            code, ctype, body = self.raw(path, tok)
            self.assertEqual((code, ctype), (200, "application/pdf"), path)
            self.assertTrue(body.startswith(b"%PDF-1.4") and body.rstrip().endswith(b"%%EOF"), path)
        _, _, ch = self.raw("pdf/challan?id=1", "demo-dispatch")
        self.assertIn(b"DELIVERY CHALLAN", ch)
        self.assertEqual(self.raw("pdf/payslip?id=1", "demo-management")[0], 403)   # no wage access
        self.assertEqual(self.raw("pdf/challan?id=1", "demo-sales")[0], 403)
        self.assertEqual(self.raw("pdf/quote?id=1", "demo-helper")[0], 403)

    def test_offline_replay_is_idempotent(self):
        o = one(self.con, "SELECT id FROM orders WHERE no='SO-00002'")["id"]
        s, sh = self.call("ship/create", "demo-dispatch", {"order_id": o, "vehicle": "OFF-1"})
        uid = self.make_bundle()["bundle"]["uid"]
        item = {"uuid": "q-1", "kind": "scan", "shipment_id": sh["id"], "uid": uid}
        r1 = self.call("offline/replay", "demo-dispatch", {"items": [item]})[1]
        r2 = self.call("offline/replay", "demo-dispatch", {"items": [item]})[1]
        self.assertEqual(r1[0]["status"], "SYNCED")
        self.assertTrue(r2[0].get("replayed"))
        self.assertEqual(self.call(f"shipment?id={sh['id']}", "demo-dispatch")[1]["count"], 1)


if __name__ == "__main__":
    unittest.main()

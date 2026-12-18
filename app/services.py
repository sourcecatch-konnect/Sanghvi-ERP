"""Shared domain services. Every state change goes through here (UI and tests use the same code)."""
import json, datetime as dt
from .db import AppError, rows, one, money, kg, audit

FRESH_SECONDS = 120          # a scale reading older than this cannot create a bundle
TOLERANCE_PCT = 8.0          # weight deviation from SKU standard that raises an exception
VALID = {                    # bundle state machine
    "PENDING_LABEL": {"AVAILABLE", "REJECTED"},
    "AVAILABLE": {"LOADED", "HOLD", "DAMAGED", "REJECTED", "CONVERTED"},
    "LOADED": {"AVAILABLE", "DISPATCHED"},
    "HOLD": {"AVAILABLE", "DAMAGED", "REJECTED"},
    "DISPATCHED": {"RETURNED_PENDING"},
    "RETURNED_PENDING": {"AVAILABLE", "DAMAGED", "REJECTED"},
    "DAMAGED": set(), "REJECTED": set(), "CONVERTED": set(),
}
REASON_REQUIRED = {"HOLD", "DAMAGED", "REJECTED"}


def now():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).replace(microsecond=0).isoformat() + "Z"


def biz_date(con):
    r = one(con, "SELECT v FROM meta WHERE k='biz_date'")
    return r["v"] if r else "2026-12-15"


def next_no(con, prefix):
    key = "seq_" + prefix
    r = one(con, "SELECT v FROM meta WHERE k=?", (key,))
    n = int(r["v"]) + 1 if r else 1
    con.execute("INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)", (key, str(n)))
    return f"{prefix}-{n:05d}"


def check_site(user, site_id):
    if user and user.get("sites") is not None and site_id not in user["sites"]:
        raise AppError(403, "This record belongs to a site outside your access.")


def need(val, field, msg=None):
    if val in (None, "", []):
        raise AppError(422, msg or f"{field} is required", field)
    return val


def pos(val, field):
    try:
        v = float(val)
    except (TypeError, ValueError):
        raise AppError(422, f"{field} must be a number", field)
    if v <= 0:
        raise AppError(422, f"{field} must be greater than zero", field)
    return v


# ---------------------------------------------------------------- quantity ledger
def balance(con, item_type, item_id, warehouse_id=None, site_id=None, upto=None):
    sql, a = "SELECT COALESCE(SUM(qty),0) q FROM stock_moves WHERE item_type=? AND item_id=?", [item_type, item_id]
    if warehouse_id: sql += " AND warehouse_id=?"; a.append(warehouse_id)
    if site_id: sql += " AND site_id=?"; a.append(site_id)
    if upto: sql += " AND biz_date<=?"; a.append(upto)
    return kg(con.execute(sql, a).fetchone()["q"])


def post_move(con, actor, site_id, warehouse_id, item_type, item_id, qty, unit, doc_type, doc_no, bd,
              note=None, reversal_of=None, allow_negative=False, estimated=0):
    if qty == 0:
        return None
    if qty < 0 and not allow_negative:
        bal = balance(con, item_type, item_id, warehouse_id)
        if bal + qty < -0.0005:
            name = item_label(con, item_type, item_id)
            wh = one(con, "SELECT code FROM warehouses WHERE id=?", (warehouse_id,))
            raise AppError(409, f"Insufficient stock of {name} in {wh['code'] if wh else warehouse_id}: balance {bal}, needed {-qty}")
    cur = con.execute("""INSERT INTO stock_moves(ts,biz_date,site_id,warehouse_id,item_type,item_id,qty,unit,doc_type,doc_no,reversal_of,estimated,note,actor)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (now(), bd, site_id, warehouse_id, item_type, item_id, kg(qty), unit, doc_type, doc_no,
                                                reversal_of, estimated, note, actor))
    return cur.lastrowid


def item_label(con, item_type, item_id):
    if item_type == "MAT":
        r = one(con, "SELECT code||' '||name n FROM materials WHERE id=?", (item_id,))
    else:
        r = one(con, "SELECT sku||' '||name n FROM products WHERE id=?", (item_id,))
    return r["n"] if r else f"{item_type}#{item_id}"


def wh_of(con, site_id, kind):
    r = one(con, "SELECT id FROM warehouses WHERE site_id=? AND kind=? AND active=1 ORDER BY id LIMIT 1", (site_id, kind))
    if not r:
        raise AppError(409, f"No {kind} warehouse configured for site")
    return r["id"]


def reverse_move(con, user, move_id, reason):
    m = one(con, "SELECT * FROM stock_moves WHERE id=?", (move_id,))
    if not m: raise AppError(404, "Movement not found")
    need(reason, "reason", "A reason is required to reverse a posted movement")
    if one(con, "SELECT id FROM stock_moves WHERE reversal_of=?", (move_id,)):
        raise AppError(409, "This movement has already been reversed")
    check_site(user, m["site_id"])
    mid = post_move(con, user["username"], m["site_id"], m["warehouse_id"], m["item_type"], m["item_id"], -m["qty"], m["unit"],
                    "REVERSAL", m["doc_no"], biz_date(con), note=reason, reversal_of=move_id)
    audit(con, user["username"], "move.reverse", f"move:{move_id}", {"reason": reason})
    return {"reversal_id": mid}


# ---------------------------------------------------------------- bundles / devices (Project A)
def transition(con, bundle, to, actor, reason=None, ref=None):
    frm = bundle["status"]
    if to not in VALID.get(frm, set()):
        raise AppError(409, f"Bundle {bundle['uid']} cannot move from {frm} to {to}")
    if to in REASON_REQUIRED or (frm in ("HOLD", "RETURNED_PENDING") and to == "AVAILABLE"):
        need(reason, "reason", "A reason is required for this status change")
    cur = con.execute("UPDATE bundles SET status=? WHERE id=? AND status=?", (to, bundle["id"], frm))
    if cur.rowcount != 1:
        raise AppError(409, f"Bundle {bundle['uid']} was changed by another session; refresh and retry")
    con.execute("INSERT INTO bundle_events(bundle_id,from_status,to_status,actor,reason,ref,ts) VALUES(?,?,?,?,?,?,?)",
                (bundle["id"], frm, to, actor, reason, ref, now()))
    bundle["status"] = to


def get_bundle(con, uid_or_id, user=None):
    b = one(con, "SELECT * FROM bundles WHERE uid=? OR id=?", (str(uid_or_id).strip().upper(), uid_or_id))
    if not b:
        raise AppError(404, f"Bundle {uid_or_id} not found")
    check_site(user, b["site_id"])
    return b


def label_payload(con, b):
    """Printed label + QR. Actual weight is deliberately excluded."""
    m = one(con, "SELECT code FROM machines WHERE id=?", (b["machine_id"],))
    p = one(con, "SELECT sku,name FROM products WHERE id=?", (b["product_id"],))
    qr = json.dumps({"id": b["uid"], "m": m["code"], "d": b["prod_date"], "s": b["shift"], "n": b["serial"]}, separators=(",", ":"))
    return {"uid": b["uid"], "product": f"{p['sku']} {p['name']}", "machine": m["code"], "date": b["prod_date"],
            "shift": b["shift"], "serial": b["serial"], "qr_payload": qr}


def sim_state(con, device_id):
    s = one(con, "SELECT * FROM sim_state WHERE device_id=?", (device_id,))
    if not s: raise AppError(404, "Device has no simulator")
    return s


def sim_set(con, user, device_id, mode=None, weight=None, printer_fail=None):
    s = sim_state(con, device_id)
    if mode:
        if mode not in ("STABLE", "UNSTABLE", "ZERO", "DISCONNECTED"):
            raise AppError(422, "Unknown simulator mode", "mode")
        con.execute("UPDATE sim_state SET mode=? WHERE device_id=?", (mode, device_id))
        con.execute("UPDATE devices SET status=? WHERE id=?", ("OFFLINE" if mode == "DISCONNECTED" else "ONLINE", device_id))
    if weight is not None:
        con.execute("UPDATE sim_state SET weight=? WHERE device_id=?", (pos(weight, "weight"), device_id))
    if printer_fail is not None:
        dev = one(con, "SELECT site_id, machine_id FROM devices WHERE id=?", (device_id,))
        con.execute("UPDATE sim_state SET printer_fail=? WHERE device_id IN (SELECT id FROM devices WHERE machine_id=?)",
                    (1 if printer_fail else 0, dev["machine_id"]))
    audit(con, user["username"], "simulator.set", f"device:{device_id}", {"mode": mode, "weight": weight, "printer_fail": printer_fail})
    return sim_state(con, device_id)


def scale_read(con, device_id):
    """Adapter boundary: the station only gets readings through here. In demo mode the source is the SIMULATOR."""
    d = one(con, "SELECT * FROM devices WHERE id=? AND kind='SCALE'", (device_id,))
    if not d: raise AppError(404, "Scale not found")
    s = sim_state(con, device_id)
    if s["mode"] == "DISCONNECTED":
        raise AppError(503, "Scale disconnected: printing is blocked until the scale reconnects")
    seq = s["seq"] + 1
    con.execute("UPDATE sim_state SET seq=? WHERE device_id=?", (seq, device_id))
    w = 0.0 if s["mode"] == "ZERO" else s["weight"]
    if s["mode"] == "UNSTABLE":
        w = kg(w + (0.35 if seq % 2 else -0.4))
    stable = 1 if s["mode"] == "STABLE" and w > 0 else 0
    cap = f"CAP-{d['code']}-{seq:05d}"
    ts = now()
    con.execute("INSERT INTO readings(capture_id,device_id,weight,unit,stable,ts) VALUES(?,?,?,?,?,?)", (cap, device_id, w, "KG", stable, ts))
    con.execute("UPDATE devices SET last_seen=? WHERE id=?", (ts, device_id))
    return {"capture_id": cap, "weight": w, "unit": "KG", "stable": bool(stable), "ts": ts, "source": "SIMULATED SCALE", "mode": s["mode"]}


def _age(ts):
    t = dt.datetime.fromisoformat(ts.rstrip("Z"))
    return (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - t).total_seconds()


def create_bundle(con, user, p):
    bd = p.get("biz_date") or biz_date(con)
    cap = need(p.get("capture_id"), "capture_id", "Take a fresh stable reading first")
    r = one(con, "SELECT * FROM readings WHERE capture_id=?", (cap,))
    if not r: raise AppError(404, "Reading not found")
    if r["used_bundle_id"]:
        raise AppError(409, f"Reading {cap} was already used for a bundle. Start a new weighing cycle.")
    if not r["stable"] or r["weight"] <= 0:
        raise AppError(409, "Reading is not stable. Wait for a stable weight.")
    if _age(r["ts"]) > FRESH_SECONDS:
        raise AppError(409, "Reading is stale. Take a fresh reading.")
    dev = one(con, "SELECT * FROM devices WHERE id=?", (r["device_id"],))
    mach = one(con, "SELECT * FROM machines WHERE id=?", (need(p.get("machine_id"), "machine_id"),))
    prod = one(con, "SELECT * FROM products WHERE id=?", (need(p.get("product_id"), "product_id"),))
    if not mach or not prod: raise AppError(404, "Machine or product not found")
    check_site(user, mach["site_id"])
    if dev["machine_id"] != mach["id"]:
        raise AppError(409, "The reading came from a scale attached to a different machine")
    if prod["tracking"] != "SERIAL":
        raise AppError(422, "Only serialized pipe products are weighed into bundles")
    if prod["permitted_machines"] and mach["code"] not in prod["permitted_machines"].split(","):
        raise AppError(422, f"{prod['sku']} is not permitted on {mach['code']}")
    shift = need(p.get("shift"), "shift")
    sc = one(con, "SELECT status FROM shift_closes WHERE site_id=? AND biz_date=? AND shift=?", (mach["site_id"], bd, shift))
    if sc and sc["status"] == "CLOSED":
        raise AppError(409, "This shift is closed. A supervisor must reopen it.")
    site = one(con, "SELECT code FROM sites WHERE id=?", (mach["site_id"],))
    serial = con.execute("SELECT COALESCE(MAX(serial),0)+1 FROM bundles WHERE machine_id=? AND prod_date=? AND shift=?",
                         (mach["id"], bd, shift)).fetchone()[0]
    uid = f"{site['code']}-{mach['code']}-{bd[2:4]}{bd[5:7]}{bd[8:10]}-{shift[0]}-{serial:03d}"
    batch = one(con, "SELECT id FROM batches WHERE machine_id=? AND product_id=? AND biz_date=? AND shift=? AND status='RUNNING'",
                (mach["id"], prod["id"], bd, shift))
    cur = con.execute("""INSERT INTO bundles(uid,product_id,machine_id,site_id,batch_id,shift,prod_date,serial,weight,device_id,capture_id,operator,helper,
        status,warehouse_id,source,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?, 'PENDING_LABEL', ?, 'WEIGHMENT', ?)""",
                      (uid, prod["id"], mach["id"], mach["site_id"], batch["id"] if batch else None, shift, bd, serial, r["weight"], dev["id"], cap,
                       p.get("operator") or user["name"], p.get("helper") or user["name"], wh_of(con, mach["site_id"], "FG"), now()))
    bid = cur.lastrowid
    con.execute("UPDATE readings SET used_bundle_id=? WHERE capture_id=?", (bid, cap))
    con.execute("INSERT INTO bundle_events(bundle_id,from_status,to_status,actor,reason,ref,ts) VALUES(?,?,?,?,?,?,?)",
                (bid, None, "PENDING_LABEL", user["username"], "Weighed", cap, now()))
    dev_pct = abs(r["weight"] - prod["std_wt"]) / prod["std_wt"] * 100
    if dev_pct > TOLERANCE_PCT:
        con.execute("INSERT INTO exceptions(site_id,kind,ref,detail,biz_date,shift) VALUES(?,?,?,?,?,?)",
                    (mach["site_id"], "WEIGHT_TOLERANCE", uid, f"{r['weight']} kg vs standard {prod['std_wt']} kg ({dev_pct:.1f}%)", bd, shift))
    job = _new_print_job(con, bid, "PRINT", None)
    res = _attempt_print(con, user, job)
    audit(con, user["username"], "bundle.create", uid, {"capture": cap})
    return {"bundle": get_bundle(con, bid), "job": res, "label": label_payload(con, get_bundle(con, bid)),
            "tolerance_warning": dev_pct > TOLERANCE_PCT}


def _new_print_job(con, bundle_id, kind, reason):
    no = next_no(con, "PJ")
    b = one(con, "SELECT * FROM bundles WHERE id=?", (bundle_id,))
    payload = json.dumps(label_payload(con, b))
    con.execute("INSERT INTO print_jobs(job_no,bundle_id,kind,status,reason,payload,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                (no, bundle_id, kind, "QUEUED", reason, payload, now(), now()))
    return one(con, "SELECT * FROM print_jobs WHERE job_no=?", (no,))


def _attempt_print(con, user, job):
    b = one(con, "SELECT * FROM bundles WHERE id=?", (job["bundle_id"],))
    fail = one(con, "SELECT MAX(s.printer_fail) f FROM sim_state s JOIN devices d ON d.id=s.device_id WHERE d.machine_id=?", (b["machine_id"],))["f"]
    status = "FAILED" if fail else "ACKNOWLEDGED"
    con.execute("UPDATE print_jobs SET status=?, attempts=attempts+1, updated_at=? WHERE id=?", (status, now(), job["id"]))
    if status == "ACKNOWLEDGED" and b["status"] == "PENDING_LABEL":
        transition(con, b, "AVAILABLE", user["username"], "Label acknowledged (simulated printer)", job["job_no"])
    return one(con, "SELECT * FROM print_jobs WHERE id=?", (job["id"],))


def retry_print(con, user, job_id):
    job = one(con, "SELECT * FROM print_jobs WHERE id=?", (job_id,))
    if not job: raise AppError(404, "Print job not found")
    check_site(user, one(con, "SELECT site_id FROM bundles WHERE id=?", (job["bundle_id"],))["site_id"])
    if job["status"] == "ACKNOWLEDGED":
        raise AppError(409, "Job already printed")
    return _attempt_print(con, user, job)


def reprint(con, user, bundle_uid, reason):
    b = get_bundle(con, bundle_uid, user)
    need(reason, "reason", "Reprints need a reason")
    if b["status"] in ("PENDING_LABEL", "CONVERTED", "DISPATCHED"):
        raise AppError(409, f"Cannot reprint a {b['status']} bundle")
    job = _new_print_job(con, b["id"], "REPRINT", reason)
    res = _attempt_print(con, user, job)
    audit(con, user["username"], "bundle.reprint", b["uid"], {"reason": reason})
    return res


def change_status(con, user, uid, to, reason):
    b = get_bundle(con, uid, user)
    if b["status"] == "LOADED":
        raise AppError(409, "Bundle is on a draft shipment; remove it from the shipment first")
    transition(con, b, to, user["username"], reason, "manual")
    audit(con, user["username"], "bundle.status", b["uid"], {"to": to, "reason": reason})
    return b


# ---------------------------------------------------------------- dispatch
def create_shipment(con, user, p):
    o = one(con, "SELECT * FROM orders WHERE id=?", (need(p.get("order_id"), "order_id"),))
    if not o: raise AppError(404, "Order not found")
    check_site(user, o["site_id"])
    if o["status"] in ("COMPLETED", "CANCELLED"): raise AppError(409, f"Order is {o['status']}")
    no = next_no(con, "SHP")
    con.execute("INSERT INTO shipments(no,order_id,site_id,vehicle,challan,status,created_by,created_at) VALUES(?,?,?,?,?,'DRAFT',?,?)",
                (no, o["id"], o["site_id"], need(p.get("vehicle"), "vehicle"), p.get("challan") or "", user["username"], now()))
    return one(con, "SELECT * FROM shipments WHERE no=?", (no,))


def _open_qty(con, ship, product_id):
    ol = one(con, "SELECT SUM(qty-dispatched-cancelled) q FROM order_lines WHERE order_id=? AND product_id=?", (ship["order_id"], product_id))
    loaded = con.execute("""SELECT COUNT(*) FROM shipment_lines sl JOIN bundles b ON b.id=sl.bundle_id
        WHERE sl.shipment_id=? AND sl.removed=0 AND b.product_id=?""", (ship["id"], product_id)).fetchone()[0]
    return (ol["q"] or 0) - loaded


def scan(con, user, shipment_id, uid):
    s = one(con, "SELECT * FROM shipments WHERE id=?", (shipment_id,))
    if not s: raise AppError(404, "Shipment not found")
    check_site(user, s["site_id"])
    if s["status"] != "DRAFT": raise AppError(409, f"Shipment {s['no']} is {s['status']} and locked")
    b = one(con, "SELECT * FROM bundles WHERE uid=?", (str(uid).strip().upper(),))
    if not b: raise AppError(404, f"Unknown bundle ID {uid}")
    if one(con, "SELECT id FROM shipment_lines WHERE shipment_id=? AND bundle_id=? AND removed=0", (s["id"], b["id"])):
        raise AppError(409, f"Duplicate scan: {b['uid']} is already on this shipment")
    if b["site_id"] != s["site_id"]: raise AppError(409, f"{b['uid']} is at another site")
    if b["status"] != "AVAILABLE":
        raise AppError(409, f"{b['uid']} is {b['status']} and cannot be loaded")
    if _open_qty(con, s, b["product_id"]) <= 0:
        raise AppError(409, f"{b['uid']} product is not on this order or the order quantity is already loaded")
    transition(con, b, "LOADED", user["username"], None, s["no"])   # atomic compare-and-set: only one session wins
    con.execute("UPDATE bundles SET shipment_id=? WHERE id=?", (s["id"], b["id"]))
    con.execute("INSERT INTO shipment_lines(shipment_id,bundle_id,ts) VALUES(?,?,?)", (s["id"], b["id"], now()))
    return shipment_detail(con, user, s["id"])


def remove_scan(con, user, shipment_id, uid):
    s = one(con, "SELECT * FROM shipments WHERE id=?", (shipment_id,))
    check_site(user, s["site_id"])
    if s["status"] != "DRAFT": raise AppError(409, "Shipment is locked")
    b = get_bundle(con, uid, user)
    line = one(con, "SELECT id FROM shipment_lines WHERE shipment_id=? AND bundle_id=? AND removed=0", (s["id"], b["id"]))
    if not line: raise AppError(404, "Bundle is not on this shipment")
    con.execute("UPDATE shipment_lines SET removed=1 WHERE id=?", (line["id"],))
    con.execute("UPDATE bundles SET shipment_id=NULL WHERE id=?", (b["id"],))
    transition(con, b, "AVAILABLE", user["username"], "Removed from draft shipment", s["no"])
    return shipment_detail(con, user, s["id"])


def shipment_detail(con, user, sid):
    s = one(con, """SELECT s.*, o.no order_no, p.name customer FROM shipments s JOIN orders o ON o.id=s.order_id
        JOIN parties p ON p.id=o.party_id WHERE s.id=?""", (sid,))
    if not s: raise AppError(404, "Shipment not found")
    check_site(user, s["site_id"])
    s["lines"] = rows(con, """SELECT b.uid, b.weight, b.status, pr.sku FROM shipment_lines sl JOIN bundles b ON b.id=sl.bundle_id
        JOIN products pr ON pr.id=b.product_id WHERE sl.shipment_id=? AND sl.removed=0 ORDER BY sl.id""", (sid,))
    s["count"] = len(s["lines"])
    s["total_kg"] = kg(sum(l["weight"] for l in s["lines"]))
    s["order_lines"] = rows(con, """SELECT pr.sku, ol.qty, ol.dispatched, ol.reserved, ol.cancelled FROM order_lines ol JOIN products pr ON pr.id=ol.product_id
        WHERE ol.order_id=?""", (s["order_id"],))
    return s


def confirm_shipment(con, user, sid):
    s = shipment_detail(con, user, sid)
    if s["status"] != "DRAFT": raise AppError(409, f"Shipment already {s['status']}")
    if not s["lines"]: raise AppError(422, "Scan at least one bundle before confirming")
    for l in s["lines"]:
        b = one(con, "SELECT * FROM bundles WHERE uid=?", (l["uid"],))
        transition(con, b, "DISPATCHED", user["username"], None, s["no"])
        con.execute("""UPDATE order_lines SET dispatched=dispatched+1, reserved=MAX(reserved-1,0)
            WHERE id=(SELECT id FROM order_lines WHERE order_id=? AND product_id=? AND qty-dispatched-cancelled>0 LIMIT 1)""",
                    (s["order_id"], b["product_id"]))
    con.execute("UPDATE shipments SET status='CONFIRMED', confirmed_at=? WHERE id=?", (now(), sid))
    left = con.execute("SELECT COALESCE(SUM(qty-dispatched-cancelled),0) FROM order_lines WHERE order_id=?", (s["order_id"],)).fetchone()[0]
    con.execute("UPDATE orders SET status=? WHERE id=?", ("COMPLETED" if left <= 0 else "PARTIAL", s["order_id"]))
    o = one(con, "SELECT o.*, p.phone FROM orders o JOIN parties p ON p.id=o.party_id WHERE o.id=?", (s["order_id"],))
    # outbox in the same transaction: the notification is created once and sent by the dispatcher
    enqueue(con, f"ship-{s['no']}", "WHATSAPP", o["phone"], f"Order {o['no']}: {s['count']} bundles dispatched on vehicle {s['vehicle']} ({s['no']}).",
            "TRANSACTIONAL", s["no"])
    audit(con, user["username"], "shipment.confirm", s["no"], {"bundles": s["count"], "kg": s["total_kg"]})
    return shipment_detail(con, user, sid)


def cancel_shipment(con, user, sid, reason):
    s = shipment_detail(con, user, sid)
    if s["status"] != "DRAFT": raise AppError(409, "Only draft shipments can be cancelled; use a return after confirmation")
    need(reason, "reason")
    for l in s["lines"]:
        remove_scan(con, user, sid, l["uid"])
    con.execute("UPDATE shipments SET status='CANCELLED' WHERE id=?", (sid,))
    audit(con, user["username"], "shipment.cancel", s["no"], {"reason": reason})
    return shipment_detail(con, user, sid)


def create_return(con, user, uid, reason):
    b = get_bundle(con, uid, user)
    if b["status"] != "DISPATCHED": raise AppError(409, "Only dispatched bundles can be returned")
    need(reason, "reason")
    no = next_no(con, "RET")
    transition(con, b, "RETURNED_PENDING", user["username"], reason, no)
    con.execute("INSERT INTO returns(no,shipment_id,bundle_id,reason,status,ts) VALUES(?,?,?,?,'PENDING_INSPECTION',?)",
                (no, b["shipment_id"], b["id"], reason, now()))
    sh = one(con, "SELECT order_id FROM shipments WHERE id=?", (b["shipment_id"],))
    if sh:
        con.execute("""UPDATE order_lines SET dispatched=dispatched-1 WHERE id=(SELECT id FROM order_lines WHERE order_id=? AND product_id=? AND dispatched>0 LIMIT 1)""",
                    (sh["order_id"], b["product_id"]))
    return one(con, "SELECT * FROM returns WHERE no=?", (no,))


def inspect_return(con, user, return_id, outcome, note):
    r = one(con, "SELECT * FROM returns WHERE id=?", (return_id,))
    if not r or r["status"] != "PENDING_INSPECTION": raise AppError(409, "Return is not pending inspection")
    if outcome not in ("AVAILABLE", "DAMAGED", "REJECTED"): raise AppError(422, "Outcome must be AVAILABLE, DAMAGED or REJECTED", "outcome")
    b = get_bundle(con, r["bundle_id"], user)
    transition(con, b, outcome, user["username"], need(note, "note", "Inspection note is required"), r["no"])
    con.execute("UPDATE bundles SET shipment_id=NULL WHERE id=?", (b["id"],))
    con.execute("UPDATE returns SET status='INSPECTED', outcome=?, inspected_by=? WHERE id=?", (outcome, user["username"], return_id))
    return one(con, "SELECT * FROM returns WHERE id=?", (return_id,))


# ---------------------------------------------------------------- shift reports
def shift_report(con, site_id, bd, shift=None):
    a, sql = [site_id, bd], ""
    if shift: sql = " AND b.shift=?"; a.append(shift)
    machines = rows(con, f"""SELECT m.code machine, COUNT(b.id) bundles, ROUND(SUM(b.weight),3) gross_kg,
        ROUND(SUM(CASE WHEN b.status NOT IN ('REJECTED','DAMAGED') THEN b.weight ELSE 0 END),3) accepted_kg,
        ROUND(SUM(CASE WHEN b.status IN ('REJECTED','DAMAGED') THEN b.weight ELSE 0 END),3) rejected_bundle_kg,
        ROUND(AVG(b.weight),3) avg_kg, MIN(b.weight) min_kg, MAX(b.weight) max_kg
        FROM bundles b JOIN machines m ON m.id=b.machine_id WHERE b.site_id=? AND b.prod_date=? AND b.source!='OPENING'{sql} GROUP BY m.code ORDER BY m.code""", a)
    scrap_kg = con.execute(f"SELECT COALESCE(SUM(kg),0) FROM scrap WHERE kind='GENERATED' AND site_id=? AND biz_date=?" + (" AND shift=?" if shift else ""),
                           a).fetchone()[0]
    tot = {k: kg(sum((m[k] or 0) for m in machines)) for k in ("bundles", "gross_kg", "accepted_kg", "rejected_bundle_kg")}
    tot["process_rejection_kg"] = kg(scrap_kg)
    tot["gross_production_kg"] = kg(tot["gross_kg"] + scrap_kg)
    pend = rows(con, "SELECT * FROM exceptions WHERE site_id=? AND biz_date=? AND status='OPEN'" + (" AND shift=?" if shift else ""), a)
    failed = rows(con, """SELECT j.job_no, b.uid, j.status FROM print_jobs j JOIN bundles b ON b.id=j.bundle_id
        WHERE b.site_id=? AND b.prod_date=? AND j.status IN ('FAILED','QUEUED')""" + (" AND b.shift=?" if shift else ""), a)
    close = one(con, "SELECT * FROM shift_closes WHERE site_id=? AND biz_date=? AND shift=?", (site_id, bd, shift)) if shift else None
    return {"machines": machines, "totals": tot, "open_exceptions": pend, "pending_print_jobs": failed, "close": close}


def close_shift(con, user, site_id, bd, shift):
    check_site(user, site_id)
    rep = shift_report(con, site_id, bd, shift)
    if rep["open_exceptions"] or rep["pending_print_jobs"]:
        raise AppError(409, f"Resolve {len(rep['open_exceptions'])} exception(s) and {len(rep['pending_print_jobs'])} pending print job(s) before closing")
    con.execute("""INSERT INTO shift_closes(site_id,biz_date,shift,status,closed_by,ts) VALUES(?,?,?,'CLOSED',?,?)
        ON CONFLICT(site_id,biz_date,shift) DO UPDATE SET status='CLOSED', closed_by=excluded.closed_by, ts=excluded.ts""",
                (site_id, bd, shift, user["username"], now()))
    audit(con, user["username"], "shift.close", f"{site_id}/{bd}/{shift}", rep["totals"])
    return shift_report(con, site_id, bd, shift)


def reopen_shift(con, user, site_id, bd, shift, reason):
    need(reason, "reason")
    cur = con.execute("UPDATE shift_closes SET status='REOPENED', reopen_reason=? WHERE site_id=? AND biz_date=? AND shift=? AND status='CLOSED'",
                      (reason, site_id, bd, shift))
    if cur.rowcount != 1: raise AppError(409, "Shift is not closed")
    audit(con, user["username"], "shift.reopen", f"{site_id}/{bd}/{shift}", {"reason": reason})
    return shift_report(con, site_id, bd, shift)


def resolve_exception(con, user, exc_id, resolution):
    e = one(con, "SELECT * FROM exceptions WHERE id=?", (exc_id,))
    if not e or e["status"] != "OPEN": raise AppError(409, "Exception is not open")
    check_site(user, e["site_id"])
    con.execute("UPDATE exceptions SET status='RESOLVED', resolved_by=?, resolution=? WHERE id=?",
                (user["username"], need(resolution, "resolution", "A resolution reason is required"), exc_id))
    audit(con, user["username"], "exception.resolve", f"exc:{exc_id}", {"resolution": resolution})
    return one(con, "SELECT * FROM exceptions WHERE id=?", (exc_id,))


# ---------------------------------------------------------------- inventory
def inventory_summary(con, site_id=None):
    sa = (" AND b.site_id=%d" % site_id) if site_id else ""
    serial = rows(con, f"""SELECT pr.sku, pr.name, b.status, COUNT(*) bundles, ROUND(SUM(b.weight),3) actual_kg FROM bundles b
        JOIN products pr ON pr.id=b.product_id WHERE b.status NOT IN ('DISPATCHED','CONVERTED'){sa} GROUP BY pr.sku,b.status ORDER BY pr.sku,b.status""")
    ms = (" AND m.site_id=%d" % site_id) if site_id else ""
    qty = rows(con, f"""SELECT m.item_type, m.item_id, w.code warehouse, w.kind, m.unit, ROUND(SUM(m.qty),3) qty, MAX(m.estimated) estimated
        FROM stock_moves m JOIN warehouses w ON w.id=m.warehouse_id WHERE 1=1{ms} GROUP BY m.item_type,m.item_id,m.warehouse_id HAVING ABS(SUM(m.qty))>0.0005""")
    for q in qty:
        q["item"] = item_label(con, q["item_type"], q["item_id"])
    return {"serialized": serial, "quantity": qty}


def transfer(con, user, p):
    fw = one(con, "SELECT * FROM warehouses WHERE id=?", (need(p.get("from_wh"), "from_wh"),))
    tw = one(con, "SELECT * FROM warehouses WHERE id=?", (need(p.get("to_wh"), "to_wh"),))
    if not fw or not tw or fw["id"] == tw["id"]: raise AppError(422, "Choose two different warehouses", "to_wh")
    check_site(user, fw["site_id"]); check_site(user, tw["site_id"])
    qty, it, iid = pos(p.get("qty"), "qty"), p.get("item_type", "MAT"), int(need(p.get("item_id"), "item_id"))
    unit = (one(con, "SELECT unit FROM materials WHERE id=?", (iid,)) if it == "MAT" else one(con, "SELECT unit FROM products WHERE id=?", (iid,)))["unit"]
    no, bd = next_no(con, "TRF"), biz_date(con)
    post_move(con, user["username"], fw["site_id"], fw["id"], it, iid, -qty, unit, "TRANSFER_OUT", no, bd)
    post_move(con, user["username"], tw["site_id"], tw["id"], it, iid, qty, unit, "TRANSFER_IN", no, bd)
    con.execute("INSERT INTO transfers(no,site_id,from_wh,to_wh,item_type,item_id,qty,status,issued_at,received_at,actor) VALUES(?,?,?,?,?,?,?,'RECEIVED',?,?,?)",
                (no, fw["site_id"], fw["id"], tw["id"], it, iid, qty, now(), now(), user["username"]))
    return one(con, "SELECT * FROM transfers WHERE no=?", (no,))


def stocktake_count(con, user, p):
    w = one(con, "SELECT * FROM warehouses WHERE id=?", (need(p.get("warehouse_id"), "warehouse_id"),))
    check_site(user, w["site_id"])
    it, iid = p.get("item_type", "MAT"), int(need(p.get("item_id"), "item_id"))
    cutoff = p.get("cutoff") or biz_date(con)
    book = balance(con, it, iid, w["id"], upto=cutoff)
    phys = float(need(p.get("physical"), "physical"))
    if phys < 0: raise AppError(422, "Physical count cannot be negative", "physical")
    no = next_no(con, "STK")
    con.execute("INSERT INTO stocktakes(no,site_id,warehouse_id,item_type,item_id,cutoff,book,physical,diff,status) VALUES(?,?,?,?,?,?,?,?,?,'PENDING_APPROVAL')",
                (no, w["site_id"], w["id"], it, iid, cutoff, book, phys, kg(phys - book)))
    return one(con, "SELECT * FROM stocktakes WHERE no=?", (no,))


def stocktake_approve(con, user, st_id, reason):
    s = one(con, "SELECT * FROM stocktakes WHERE id=?", (st_id,))
    if not s or s["status"] != "PENDING_APPROVAL": raise AppError(409, "Stocktake is not pending approval")
    check_site(user, s["site_id"])
    need(reason, "reason", "Variance approval needs a reason")
    unit = (one(con, "SELECT unit FROM materials WHERE id=?", (s["item_id"],)) if s["item_type"] == "MAT"
            else one(con, "SELECT unit FROM products WHERE id=?", (s["item_id"],)))["unit"]
    # adjustment is dated at the cutoff; movements after the cutoff are untouched
    mid = post_move(con, user["username"], s["site_id"], s["warehouse_id"], s["item_type"], s["item_id"], s["diff"], unit, "STOCKTAKE", s["no"],
                    s["cutoff"], note=reason, allow_negative=False) if s["diff"] else None
    con.execute("UPDATE stocktakes SET status='APPROVED', reason=?, approved_by=?, move_id=? WHERE id=?", (reason, user["username"], mid, st_id))
    audit(con, user["username"], "stocktake.approve", s["no"], {"diff": s["diff"], "reason": reason})
    return one(con, "SELECT * FROM stocktakes WHERE id=?", (st_id,))


def adjust(con, user, p):
    w = one(con, "SELECT * FROM warehouses WHERE id=?", (need(p.get("warehouse_id"), "warehouse_id"),))
    check_site(user, w["site_id"])
    q = float(need(p.get("qty"), "qty"))
    m = one(con, "SELECT unit FROM materials WHERE id=?", (int(need(p.get("item_id"), "item_id")),))
    no = next_no(con, "ADJ")
    post_move(con, user["username"], w["site_id"], w["id"], "MAT", int(p["item_id"]), q, m["unit"], "ADJUSTMENT", no, biz_date(con),
              note=need(p.get("reason"), "reason"))
    audit(con, user["username"], "stock.adjust", no, p)
    return {"no": no}


# ---------------------------------------------------------------- outbox (shared by dispatch, sales, comms)
def consent_ok(con, recipient, channel):
    c = one(con, "SELECT marketing FROM consents WHERE contact=? AND channel=?", (recipient, channel))
    return bool(c and c["marketing"])


def enqueue(con, idem_key, channel, recipient, body, category, ref):
    """Idempotent: the same key never creates a second message. Marketing is blocked without consent."""
    ex = one(con, "SELECT * FROM outbox WHERE idem_key=?", (idem_key,))
    if ex:
        return ex
    status, err = "QUEUED", None
    if category == "MARKETING" and not consent_ok(con, recipient, channel):
        status, err = "BLOCKED", "No marketing consent / opted out"
    con.execute("INSERT INTO outbox(idem_key,channel,recipient,body,category,status,error,ref,ts) VALUES(?,?,?,?,?,?,?,?,?)",
                (idem_key, channel, recipient, body, category, status, err, ref, now()))
    return one(con, "SELECT * FROM outbox WHERE idem_key=?", (idem_key,))


def dispatch_outbox(con, fail_recipient=None):
    """Simulated channel adapter. Assigns one provider id per message; retries reuse it."""
    sent = 0
    for m in rows(con, "SELECT * FROM outbox WHERE status IN ('QUEUED','RETRY')"):
        if fail_recipient and m["recipient"] == fail_recipient:
            con.execute("UPDATE outbox SET status='FAILED', attempts=attempts+1, error='Simulated provider timeout' WHERE id=?", (m["id"],))
            continue
        pid = m["provider_id"] or f"SIM-{m['channel'][:2]}-{m['id']:06d}"
        con.execute("UPDATE outbox SET status='DELIVERED', provider_id=?, attempts=attempts+1, error=NULL WHERE id=?", (pid, m["id"]))
        con.execute("UPDATE messages SET status='DELIVERED', provider_id=? WHERE outbox_id=?", (pid, m["id"]))
        sent += 1
    return sent

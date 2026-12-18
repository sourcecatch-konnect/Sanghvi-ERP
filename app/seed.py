"""Deterministic demo seed. Same data and IDs on every reset. All balances come from ledger postings."""
import json, datetime as dt, os
from .db import connect, SCHEMA, tx, one, rows, kg
from . import services as S, services_bc as B

DEMO_DATE = "2026-12-15"
SYS = {"username": "seed", "name": "Seed", "role": "admin", "sites": None}


def d(offset):
    return (dt.date.fromisoformat(DEMO_DATE) + dt.timedelta(days=offset)).isoformat()


def ins(con, table, **kw):
    cols = ",".join(kw)
    return con.execute(f"INSERT INTO {table}({cols}) VALUES({','.join('?' * len(kw))})", tuple(kw.values())).lastrowid


def reset(path=None):
    path = path or os.environ.get("SANGHAVI_DB") or os.path.join(os.path.dirname(__file__), "..", "data", "demo.sqlite3")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(path + suffix): os.remove(path + suffix)
    con = connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    with tx(con):
        seed(con)
    con.close()
    return path


def seed(con):
    ins(con, "meta", k="biz_date", v=DEMO_DATE)
    ins(con, "meta", k="demo_mode", v="1")
    # ---------------- masters
    jlg = ins(con, "sites", code="JLG", name="Jalgaon Factory", tz="Asia/Kolkata", address="Plot D-12, MIDC Jalgaon (demo)")
    vrk = ins(con, "sites", code="VRK", name="Varkhedi Factory", tz="Asia/Kolkata", address="Gat 41, Varkhedi (demo)")
    wh = {}
    for s, sc in ((jlg, "JLG"), (vrk, "VRK")):
        for kind, name, b in (("RM", "Raw material store", "R1"), ("WIP", "Machine floor WIP", "-"), ("FG", "Finished goods godown", "A1"), ("SCRAP", "Scrap yard", "-")):
            wh[(sc, kind)] = ins(con, "warehouses", site_id=s, code=f"{sc}-{kind}", name=name, bin=b, kind=kind,
                                 restriction="Serialized pipes + drippers" if kind == "FG" else None)
    wh[("JLG", "FG2")] = ins(con, "warehouses", site_id=jlg, code="JLG-FG-B2", name="Finished goods godown bay 2", bin="B2", kind="FG2", restriction="Drippers only")
    for u in (("KG", "Kilogram", 3, 0), ("PCS", "Pieces", 0, 1), ("BUNDLE", "Bundle", 0, 1), ("M", "Meter", 2, 0)):
        ins(con, "units", code=u[0], name=u[1], precision=u[2], whole=u[3])
    ins(con, "unit_conversions", from_unit="BUNDLE", to_unit="M", factor=500, note="Only for 500 m SKUs; per-SKU length governs")
    ins(con, "shifts", code="DAY", name="Day", start="08:00", end="20:00", crosses_midnight=0)
    ins(con, "shifts", code="NIGHT", name="Night", start="20:00", end="08:00", crosses_midnight=1)
    fam = {}
    for code, name, dt_, dpk, pc in (("FLAT", "Flat drip (inline flat dripper)", "Flat", 80, 18), ("HYD", "Hydrogol round drip", "Cylindrical", 45, 22),
                                     ("LAT", "Plain lateral", "None", 0, 15), ("DRP", "Moulded drippers", "Flat", 2500, 0)):
        fam[code] = ins(con, "families", code=code, name=name, dripper_type=dt_, drippers_per_kg=dpk, pack_cost=pc)
    mats = {}
    for code, name, cat, unit, rop in (("HDPE", "HDPE granules", "Polymer", "KG", 1500), ("LLDPE", "LLDPE granules", "Polymer", "KG", 800),
                                       ("MB-BLK", "Black masterbatch", "Additive", "KG", 120), ("DRIP-FLAT", "Flat dripper (bought-out)", "Dripper", "PCS", 50000),
                                       ("DRIP-INLINE", "Cylindrical dripper", "Dripper", "PCS", 30000), ("CORE", "Bundle core / tie set", "Packaging", "PCS", 300),
                                       ("PACK-FILM", "Stretch film", "Packaging", "KG", 60), ("LABEL", "Thermal label roll (pcs)", "Packaging", "PCS", 1000),
                                       ("REGRIND", "Regrind from reprocessing", "Polymer", "KG", 0), ("SCRAP-MIX", "Mixed process scrap", "Scrap", "KG", 0)):
        mats[code] = ins(con, "materials", code=code, name=name, category=cat, unit=unit, reorder_pt=rop)
    rates = [("HDPE", 98, "2026-04-01", "2026-10-31"), ("HDPE", 104, "2026-11-01", None), ("LLDPE", 112, "2026-04-01", None), ("MB-BLK", 185, "2026-04-01", None),
             ("DRIP-FLAT", 0.42, "2026-04-01", None), ("DRIP-INLINE", 0.95, "2026-04-01", None), ("CORE", 6.5, "2026-04-01", None), ("PACK-FILM", 160, "2026-04-01", None),
             ("LABEL", 0.35, "2026-04-01", None), ("REGRIND", 62, "2026-04-01", None), ("SCRAP-MIX", 28, "2026-04-01", None)]
    for code, r, f, t in rates:
        ins(con, "rates", kind="MATERIAL", ref=code, rate=r, unit="₹/" + ("PCS" if code in ("DRIP-FLAT", "DRIP-INLINE", "CORE", "LABEL") else "KG"), from_date=f, to_date=t)
    for ref, r, u in (("KWH_PER_KG", 0.62, "kWh/kg"), ("LABOUR_PER_KG", 4.2, "₹/kg"), ("MAINT_PER_KG", 1.1, "₹/kg"), ("RENT_PER_KG", 1.6, "₹/kg")):
        ins(con, "rates", kind="STANDARD", ref=ref, rate=r, unit=u, from_date="2026-04-01", note="Standard allowance")
    ins(con, "rates", kind="ALLOWANCE", ref="REJECTION_PCT", rate=2.5, unit="%", from_date="2026-04-01", note="Standard rejection allowance on material")
    for s in (jlg, vrk):
        ins(con, "tariffs", site_id=s, from_date="2026-04-01", energy_rate=8.5, fixed_monthly=45000 if s == jlg else 30000, pf_incentive_pct=1, note="Illustrative HT tariff")
    # recipes (3+ versions; FLAT v1 historical, v2 current, v3 draft)
    def recipe(fcode, ver, eff, status, lines):
        rid = ins(con, "recipes", family_id=fam[fcode], version=ver, effective=eff, status=status, approved_by="admin" if status == "APPROVED" else None)
        for comp, mc, basis, q, u in lines:
            ins(con, "recipe_lines", recipe_id=rid, component=comp, material_id=mats[mc], basis=basis, qty=q, unit=u)
        return rid
    pack = [("PACKAGING", "CORE", "PER_BUNDLE", 1, "PCS"), ("PACKAGING", "PACK-FILM", "PER_BUNDLE", 0.15, "KG"), ("PACKAGING", "LABEL", "PER_BUNDLE", 1, "PCS")]
    recipe("FLAT", 1, "2026-04-01", "APPROVED", [("MAIN", "HDPE", "PARTS", 72, "KG"), ("COATING", "LLDPE", "PARTS", 24, "KG"), ("MAIN", "MB-BLK", "PARTS", 4, "KG"),
                                                ("DRIPPER", "DRIP-FLAT", "PCS_PER_KG", 80, "PCS")] + pack)
    recipe("FLAT", 2, "2026-10-01", "APPROVED", [("MAIN", "HDPE", "PARTS", 68, "KG"), ("COATING", "LLDPE", "PARTS", 28, "KG"), ("MAIN", "MB-BLK", "PARTS", 4, "KG"),
                                                ("DRIPPER", "DRIP-FLAT", "PCS_PER_KG", 80, "PCS")] + pack)
    recipe("FLAT", 3, "2027-01-01", "DRAFT", [("MAIN", "HDPE", "PARTS", 60, "KG"), ("MAIN", "REGRIND", "PARTS", 8, "KG"), ("COATING", "LLDPE", "PARTS", 28, "KG"),
                                             ("MAIN", "MB-BLK", "PARTS", 4, "KG"), ("DRIPPER", "DRIP-FLAT", "PCS_PER_KG", 80, "PCS")] + pack)
    recipe("HYD", 1, "2026-04-01", "APPROVED", [("MAIN", "HDPE", "PARTS", 75, "KG"), ("COATING", "LLDPE", "PARTS", 21, "KG"), ("MAIN", "MB-BLK", "PARTS", 4, "KG"),
                                               ("DRIPPER", "DRIP-INLINE", "PCS_PER_KG", 45, "PCS")] + pack)
    recipe("LAT", 1, "2026-04-01", "APPROVED", [("MAIN", "HDPE", "PARTS", 80, "KG"), ("MAIN", "LLDPE", "PARTS", 17, "KG"), ("MAIN", "MB-BLK", "PARTS", 3, "KG")] + pack)
    recipe("DRP", 1, "2026-04-01", "APPROVED", [("MAIN", "HDPE", "PARTS", 100, "KG")])
    mach = {}
    for code, s, name, cap in (("M01", jlg, "Flat line 1", 200), ("M02", jlg, "Flat line 2", 200), ("M03", jlg, "Hydrogol line", 180), ("M04", jlg, "Dripper moulding", 60),
                               ("M05", vrk, "Lateral line 1", 220), ("M06", vrk, "Lateral line 2", 220), ("M07", vrk, "Hydrogol line VRK", 180)):
        mach[code] = ins(con, "machines", site_id=s, code=code, name=name, line=name.split()[0], capacity_kg_day=cap, speed_mpm=60, hours_day=22, days_week=6)
    prods = {}
    plist = [("FLT-16-30-500", "Flat drip 16mm 30cm 500m", "FLAT", 16, 30, 500, 21.0, 0.35, "M01,M02"),
             ("FLT-16-40-500", "Flat drip 16mm 40cm 500m", "FLAT", 16, 40, 500, 19.5, 0.35, "M01,M02"),
             ("FLT-16-60-600", "Flat drip 16mm 60cm 600m", "FLAT", 16, 60, 600, 21.5, 0.35, "M01,M02"),
             ("FLT-12-30-1000", "Flat drip 12mm 30cm 1000m", "FLAT", 12, 30, 1000, 26.0, 0.40, "M02"),
             ("HYD-16-40-400", "Hydrogol 16mm 40cm 400m", "HYD", 16, 40, 400, 24.0, 0.35, "M03,M07"),
             ("HYD-16-60-400", "Hydrogol 16mm 60cm 400m", "HYD", 16, 60, 400, 23.0, 0.35, "M03,M07"),
             ("HYD-20-50-300", "Hydrogol 20mm 50cm 300m", "HYD", 20, 50, 300, 25.5, 0.35, "M03,M07"),
             ("HYD-12-30-500", "Hydrogol 12mm 30cm 500m", "HYD", 12, 30, 500, 20.0, 0.35, "M03,M07"),
             ("LAT-16-200", "Lateral 16mm 200m", "LAT", 16, 0, 200, 18.0, 0.30, "M05,M06"),
             ("LAT-20-200", "Lateral 20mm 200m", "LAT", 20, 0, 200, 24.0, 0.30, "M05,M06"),
             ("LAT-12-400", "Lateral 12mm 400m", "LAT", 12, 0, 400, 20.0, 0.30, "M05,M06"),
             ("LAT-16-400", "Lateral 16mm 400m", "LAT", 16, 0, 400, 33.0, 0.40, "M05,M06")]
    for sku, name, f, dia, sp, ln, sw, pw, pm in plist:
        prods[sku] = ins(con, "products", sku=sku, name=name, family_id=fam[f], diameter_mm=dia, spacing_cm=sp, length_m=ln, std_wt=sw, pack_wt=pw,
                         tracking="SERIAL", unit="KG", permitted_machines=pm)
    prods["DRP-FLAT-2L"] = ins(con, "products", sku="DRP-FLAT-2L", name="Moulded flat dripper 2 LPH", family_id=fam["DRP"], std_wt=0.0004, pack_wt=0, tracking="QTY", unit="PCS", permitted_machines="M04")
    prods["DRP-FLAT-4L"] = ins(con, "products", sku="DRP-FLAT-4L", name="Moulded flat dripper 4 LPH", family_id=fam["DRP"], std_wt=0.0004, pack_wt=0, tracking="QTY", unit="PCS", permitted_machines="M04")
    emps = []
    people = [("Ravi Patil", "Machine operator", "DAY", "WEEKLY", 650), ("Sunil Bhosale", "Machine operator", "NIGHT", "WEEKLY", 650),
              ("Ganesh More", "Helper", "DAY", "DAILY", 480), ("Amit Wagh", "Helper", "NIGHT", "DAILY", 480), ("Kiran Sonawane", "Helper", "DAY", "DAILY", 480),
              ("Prakash Jadhav", "Storekeeper", "DAY", "MONTHLY", 19500), ("Meena Kulkarni", "Accounts executive", "DAY", "MONTHLY", 26000),
              ("Sachin Pawar", "Shift supervisor", "DAY", "MONTHLY", 32000), ("Rahul Chaudhari", "Dispatch clerk", "DAY", "MONTHLY", 18000),
              ("Vijay Deshmukh", "Maintenance technician", "DAY", "MONTHLY", 24000), ("Anil Mahajan", "Machine operator", "DAY", "WEEKLY", 650),
              ("Santosh Shinde", "Helper", "NIGHT", "DAILY", 480), ("Deepak Nikam", "Machine operator", "DAY", "WEEKLY", 650),
              ("Yogesh Thakare", "Helper", "DAY", "DAILY", 480), ("Pooja Salunkhe", "HR executive", "DAY", "MONTHLY", 22000)]
    for i, (n, des, sh, pb, w) in enumerate(people, 1):
        emps.append(ins(con, "employees", code=f"E{i:03d}", name=n, designation=des, site_id=vrk if i in (11, 12, 13, 14) else jlg, shift=sh, pay_basis=pb, wage=w, weekly_off="SAT"))
    parties = {}
    for code, name, c, s, ph, em, city, g in (("CUS-00001", "Shree Krishi Kendra (demo)", 1, 0, "+91-90000-10001", "orders@krishi-kendra.example", "Jalgaon", "27AAAAA0001A1Z1"),
                                              ("CUS-00002", "Vidarbha Agro Traders (demo)", 1, 0, "+91-90000-10002", "buy@vidarbha-agro.example", "Akola", "27AAAAA0002A1Z2"),
                                              ("CUS-00003", "Sahyadri Irrigation Pvt Ltd (demo)", 1, 0, "+91-90000-10003", "purchase@sahyadri-irr.example", "Nashik", "27AAAAA0003A1Z3"),
                                              ("CUS-00004", "Narmada Farm Supplies (demo)", 1, 0, "+91-90000-10004", "", "Dhule", ""),
                                              ("SUP-00001", "Deccan Polymers (demo)", 0, 1, "+91-90000-20001", "sales@deccan-poly.example", "Pune", "27AAAAA0005A1Z5"),
                                              ("SUP-00002", "Konkan Packaging (demo)", 0, 1, "+91-90000-20002", "", "Thane", "27AAAAA0006A1Z6")):
        parties[code] = ins(con, "parties", code=code, name=name, is_customer=c, is_supplier=s, contact=name.split()[0], phone=ph, email=em, city=city,
                            terms="30 days" if s else "Advance / 15 days", gstin=g)
    con.execute("INSERT INTO meta(k,v) VALUES('seq_CUS','4')")
    for kind, codes in (("SCRAP", ["Start-up purge", "Dripper misalignment", "Wall thickness"]), ("DAMAGE", ["Forklift damage", "Crushed core"]),
                        ("REJECTION", ["Dimensional", "Leak test fail"]), ("RETURN", ["Wrong spacing", "Transit damage"]),
                        ("ADJUSTMENT", ["Count variance", "Moisture loss"]), ("REPRINT", ["Label torn", "Smudged print"]),
                        ("DOWNTIME", ["Breakdown", "Power cut", "Die change", "No material"])):
        for c in codes: ins(con, "reasons", kind=kind, code=c.upper().replace(" ", "_")[:16], label=c)
    ins(con, "aliases", entity="materials", entity_id=mats["HDPE"], alias="HD granules", note="Old workbook name")
    ins(con, "aliases", entity="products", entity_id=prods["LAT-16-200"], alias="Lateral 16 (2 coil)", note="Legacy sheet label")
    users = [("admin", "Asha Admin", "admin", None), ("supervisor", "Sachin Pawar", "supervisor", None), ("helper", "Ganesh More", "helper", str(jlg)),
             ("stores", "Prakash Jadhav", "stores", None), ("dispatch", "Rahul Chaudhari", "dispatch", None), ("management", "Mgmt Viewer", "management", None),
             ("accounts", "Meena Kulkarni", "accounts", None), ("hr", "Pooja Salunkhe", "hr", None), ("sales", "Sneha Sales", "sales", None),
             ("comms", "Chetan Comms", "comms", None), ("vrkhelper", "Deepak Nikam", "helper", str(vrk))]
    for u, n, r, s in users:
        ins(con, "users", username=u, name=n, role=r, sites=s, token=f"demo-{u}")
    # ---------------- devices
    for code in ("M01", "M02", "M03", "M05", "M06", "M07"):
        site = jlg if code < "M05" else vrk
        sid = ins(con, "devices", site_id=site, machine_id=mach[code], kind="SCALE", code=f"SC-{code}", name=f"Platform scale {code}", protocol="RS232 (simulated)", status="ONLINE")
        ins(con, "devices", site_id=site, machine_id=mach[code], kind="PRINTER", code=f"PR-{code}", name=f"Label printer {code}", protocol="ZPL over TCP (simulated)", status="ONLINE")
        std = {"M01": 21.0, "M02": 21.0, "M03": 24.0, "M05": 18.0, "M06": 24.0, "M07": 24.0}[code]
        ins(con, "sim_state", device_id=sid, mode="STABLE", weight=std, printer_fail=0, seq=0)
    # ---------------- opening stock (quantity ledger)
    for sc, s in (("JLG", jlg), ("VRK", vrk)):
        for mc, q in (("HDPE", 6000), ("LLDPE", 2500), ("MB-BLK", 300), ("DRIP-FLAT", 400000), ("DRIP-INLINE", 150000), ("CORE", 1500), ("PACK-FILM", 220), ("LABEL", 5000)):
            if sc == "VRK" and mc == "DRIP-FLAT": continue
            u = one(con, "SELECT unit FROM materials WHERE id=?", (mats[mc],))["unit"]
            S.post_move(con, "seed", s, wh[(sc, "RM")], "MAT", mats[mc], q if sc == "JLG" else q / 2, u, "OPENING", "OPEN-2026", d(-30))
    S.post_move(con, "seed", vrk, wh[("VRK", "FG")], "LEGACY", prods["LAT-16-200"], 1450, "KG", "OPENING", "OPEN-2026", d(-30),
                note="Legacy aggregate pipe stock from workbook — ESTIMATED kg, not serialized", estimated=1)
    # ---------------- procurement
    po1 = B.create_po(con, SYS, {"supplier_id": parties["SUP-00001"], "site_id": jlg, "lines": [{"material_id": mats["HDPE"], "qty": 5000, "rate": 104},
                                                                                              {"material_id": mats["LLDPE"], "qty": 2000, "rate": 112}]})
    B.receive_grn(con, SYS, {"po_id": po1["id"], "challan": "DP/2611/882", "lines": [{"po_line_id": po1["lines"][0]["id"], "accepted": 2950, "rejected": 50, "lot": "HD-LOT-1121"},
                                                                                    {"po_line_id": po1["lines"][1]["id"], "accepted": 2000, "lot": "LL-LOT-1121"}]})
    B.create_po(con, SYS, {"supplier_id": parties["SUP-00002"], "site_id": jlg, "lines": [{"material_id": mats["PACK-FILM"], "qty": 150, "rate": 160},
                                                                                       {"material_id": mats["CORE"], "qty": 1000, "rate": 6.5}]})
    ins(con, "purchase_requests", no="PR-00001", site_id=jlg, material_id=mats["MB-BLK"], qty=200, needed_by=d(5), status="PENDING_APPROVAL", requested_by="stores")
    con.execute("INSERT INTO meta(k,v) VALUES('seq_PR','1')")
    # ---------------- historical production: batches + bundles (Dec 9 .. Dec 15)
    plan = {"M01": "FLT-16-30-500", "M02": "FLT-16-40-500", "M03": "HYD-16-40-400", "M05": "LAT-16-200", "M06": "LAT-20-200", "M07": "HYD-16-60-400"}
    n = 0
    for off in range(-6, 1):
        day = d(off)
        if dt.date.fromisoformat(day).weekday() == 6: continue   # Sunday off (6-day machines)
        con.execute("UPDATE meta SET v=? WHERE k='biz_date'", (day,))
        for mc, sku in plan.items():
            if mc == "M03" and off == -3: continue                  # deliberate missing production entry (data-health warning)
            site = jlg if mc < "M05" else vrk
            pid = prods[sku]
            p = one(con, "SELECT * FROM products WHERE id=?", (pid,))
            for shift in ("DAY", "NIGHT"):
                if off == 0 and shift == "NIGHT": continue
                bno = S.next_no(con, "BAT")
                status = "RUNNING"
                rec = one(con, "SELECT id FROM recipes WHERE family_id=? AND status='APPROVED' AND effective<=? ORDER BY effective DESC LIMIT 1", (p["family_id"], day))["id"]
                bid = ins(con, "batches", no=bno, site_id=site, machine_id=mach[mc], product_id=pid, shift=shift, biz_date=day, target_kg=100, recipe_id=rec, status=status,
                          operator="Ravi Patil", helper="Ganesh More", started_at=f"{day}T08:00:00Z", ended_at=None if off == 0 else f"{day}T19:30:00Z")
                cnt = 2 + (n % 3) + (1 if shift == "DAY" else 0)
                tot = 0
                for k in range(1, cnt + 1):
                    n += 1
                    w = kg(p["std_wt"] * (1 + (((n * 37) % 11) - 5) / 250))
                    tot += w
                    sc = "JLG" if site == jlg else "VRK"
                    uid = f"{sc}-{mc}-{day[2:4]}{day[5:7]}{day[8:10]}-{shift[0]}-{k:03d}"
                    b_id = ins(con, "bundles", uid=uid, product_id=pid, machine_id=mach[mc], site_id=site, batch_id=bid, shift=shift, prod_date=day, serial=k, weight=w,
                               capture_id=f"SEED-{uid}", operator="Ravi Patil", helper="Ganesh More", status="AVAILABLE", warehouse_id=wh[(sc, "FG")], source="WEIGHMENT",
                               created_at=f"{day}T10:00:00Z")
                    ins(con, "bundle_events", bundle_id=b_id, from_status=None, to_status="PENDING_LABEL", actor="helper", reason="Weighed (seed)", ref=f"SEED-{uid}", ts=f"{day}T10:00:00Z")
                    ins(con, "bundle_events", bundle_id=b_id, from_status="PENDING_LABEL", to_status="AVAILABLE", actor="helper", reason="Label acknowledged", ts=f"{day}T10:00:05Z")
                    ins(con, "print_jobs", job_no=S.next_no(con, "PJ"), bundle_id=b_id, kind="PRINT", status="ACKNOWLEDGED", attempts=1, created_at=f"{day}T10:00:01Z",
                        updated_at=f"{day}T10:00:05Z", payload=json.dumps({"uid": uid}))
                # material issue / consumption at standard + small variance (skip consumption once: missing-data warning)
                std = B.standard_usage(con, rec, tot, cnt)
                for mid, s in std.items():
                    q = s["standard"]
                    if q <= 0: continue
                    issue_q = kg(q * 1.03) if s["unit"] == "KG" else q
                    B.material_txn(con, SYS, {"kind": "ISSUE", "batch_id": bid, "material_id": mid, "qty": issue_q})
                    if not (mc == "M02" and off == -1 and shift == "DAY"):
                        B.material_txn(con, SYS, {"kind": "CONSUME", "batch_id": bid, "material_id": mid, "qty": kg(q * (1.01 + (n % 3) / 100)) if s["unit"] == "KG" else q})
                        if s["unit"] == "KG" and off < 0 and kg(issue_q - kg(q * (1.01 + (n % 3) / 100))) > 0:
                            B.material_txn(con, SYS, {"kind": "RETURN", "batch_id": bid, "material_id": mid, "qty": kg(issue_q - kg(q * (1.01 + (n % 3) / 100)))})
                if off < 0:
                    con.execute("UPDATE batches SET status='COMPLETED' WHERE id=?", (bid,))
                if off < 0 and n % 4 == 0:
                    rk = kg(1.2 + (n % 5) * 0.3)
                    con.execute("UPDATE batches SET reject_kg=? WHERE id=?", (rk, bid))
                    sn = S.next_no(con, "SCR")
                    ins(con, "scrap", no=sn, site_id=site, kind="GENERATED", batch_id=bid, machine_id=mach[mc], shift=shift, reason="Start-up purge", kg=rk, disposition="IN_SCRAP_STORE", biz_date=day)
                    S.post_move(con, "seed", site, wh[("JLG" if site == jlg else "VRK", "SCRAP")], "MAT", mats["SCRAP-MIX"], rk, "KG", "SCRAP", sn, day)
    # dripper moulding (quantity-tracked) on M04
    for off in (-2, -1, 0):
        day = d(off)
        con.execute("UPDATE meta SET v=? WHERE k='biz_date'", (day,))
        rec = one(con, "SELECT id FROM recipes WHERE family_id=?", (fam["DRP"],))["id"]
        bid = ins(con, "batches", no=S.next_no(con, "BAT"), site_id=jlg, machine_id=mach["M04"], product_id=prods["DRP-FLAT-2L"], shift="DAY", biz_date=day, target_kg=40,
                  recipe_id=rec, status="RUNNING", operator="Anil Mahajan", helper="Kiran Sonawane", started_at=f"{day}T08:00:00Z")
        B.material_txn(con, SYS, {"kind": "ISSUE", "batch_id": bid, "material_id": mats["HDPE"], "qty": 40})
        B.material_txn(con, SYS, {"kind": "CONSUME", "batch_id": bid, "material_id": mats["HDPE"], "qty": 38})
        B.record_output(con, SYS, {"batch_id": bid, "good_qty": 90000, "reject_kg": 0.8, "reason": "Flash / short shot"})
        if off < 0: B.complete_batch(con, SYS, bid)
    con.execute("UPDATE meta SET v=? WHERE k='biz_date'", (DEMO_DATE,))
    # coating mix examples
    for b in rows(con, "SELECT id FROM batches WHERE machine_id IN (?,?) AND biz_date=? ", (mach["M01"], mach["M02"], d(-1))):
        B.coating(con, SYS, {"batch_id": b["id"], "hdpe": 6.5, "lldpe": 18.2, "other": 0.8})
    # statuses: hold, damaged, rejected
    def setst(uid, to, reason):
        b = one(con, "SELECT * FROM bundles WHERE uid=?", (uid,))
        S.transition(con, b, to, "supervisor", reason, "seed")
    jl = [r["uid"] for r in rows(con, "SELECT uid FROM bundles WHERE site_id=? ORDER BY id", (jlg,))]
    setst(jl[3], "HOLD", "Wall thickness check pending"); setst(jl[9], "HOLD", "Customer-specific inspection")
    setst(jl[14], "DAMAGED", "Forklift damage"); setst(jl[20], "REJECTED", "Leak test fail")
    vr = [r["uid"] for r in rows(con, "SELECT uid FROM bundles WHERE site_id=? ORDER BY id", (vrk,))]
    setst(vr[5], "HOLD", "Coil diameter check")
    # ---------------- sales: quotes, orders, shipments
    con.execute("INSERT INTO meta(k,v) VALUES('biz_date_seed','1')")
    q1 = B.create_quote(con, SYS, {"party_id": parties["CUS-00001"], "lines": [{"product_id": prods["FLT-16-30-500"], "qty": 12, "price": 3600}], "freight": 2500})
    B.send_quote(con, SYS, q1["id"])
    o1 = B.accept_quote(con, SYS, q1["id"])
    q2 = B.create_quote(con, SYS, {"party_id": parties["CUS-00002"], "lines": [{"product_id": prods["FLT-16-30-500"], "qty": 6, "price": 3620},
                                                                              {"product_id": prods["FLT-16-40-500"], "qty": 4, "price": 3350}]})
    con.execute("UPDATE quotes SET status='SENT' WHERE id=?", (q2["id"],))
    o2 = B.accept_quote(con, SYS, q2["id"])
    q3 = B.create_quote(con, SYS, {"party_id": parties["CUS-00004"], "lines": [{"product_id": prods["LAT-16-200"], "qty": 10, "price": 2400}]})
    con.execute("UPDATE quotes SET status='SENT' WHERE id=?", (q3["id"],))
    o3 = B.accept_quote(con, SYS, q3["id"])
    con.execute("UPDATE orders SET site_id=? WHERE id=?", (vrk, o3["id"]))
    B.reserve(con, o3["id"])
    q4 = B.create_quote(con, SYS, {"party_id": parties["CUS-00003"], "lines": [{"product_id": prods["HYD-16-40-400"], "qty": 20, "price": 4350}]})
    B.send_quote(con, SYS, q4["id"])   # Sahyadri has opted out of marketing → automation follow-up will be blocked
    # shipment 1: partial dispatch of SO1 (8 of 12), one later returned
    sh = S.create_shipment(con, SYS, {"order_id": o1["id"], "vehicle": "MH19-CX-4471", "challan": "CH-2612-001"})
    for r in rows(con, "SELECT uid FROM bundles WHERE product_id=? AND status='AVAILABLE' AND site_id=? ORDER BY id LIMIT 8", (prods["FLT-16-30-500"], jlg)):
        S.scan(con, SYS, sh["id"], r["uid"])
    sd = S.confirm_shipment(con, SYS, sh["id"])
    S.create_return(con, SYS, sd["lines"][7]["uid"], "Transit damage reported by customer")
    sh3 = S.create_shipment(con, SYS, {"order_id": o3["id"], "vehicle": "MH18-AB-2290", "challan": "CH-2612-002"})
    for r in rows(con, "SELECT uid FROM bundles WHERE product_id=? AND status='AVAILABLE' AND site_id=? ORDER BY id LIMIT 4", (prods["LAT-16-200"], vrk)):
        S.scan(con, SYS, sh3["id"], r["uid"])
    S.confirm_shipment(con, SYS, sh3["id"])
    S.dispatch_outbox(con)
    # conversion example (VRK): two LAT-20-200 → one LAT-16-400 equivalent re-pack
    src = [r["uid"] for r in rows(con, "SELECT uid FROM bundles WHERE product_id=? AND status='AVAILABLE' ORDER BY id LIMIT 1", (prods["LAT-20-200"],))]
    sw = one(con, "SELECT weight FROM bundles WHERE uid=?", (src[0],))["weight"]
    B.convert(con, SYS, {"source_uids": src, "target_product_id": prods["LAT-12-400"], "target_weights": [kg(sw - 0.4)], "loss_kg": 0.4})
    # transfer + stocktake history
    S.transfer(con, SYS, {"from_wh": wh[("JLG", "FG")], "to_wh": wh[("JLG", "FG2")], "item_type": "PROD", "item_id": prods["DRP-FLAT-2L"], "qty": 50000})
    st = S.stocktake_count(con, SYS, {"warehouse_id": wh[("JLG", "RM")], "item_type": "MAT", "item_id": mats["PACK-FILM"], "physical": 0, "cutoff": d(-2)})
    con.execute("UPDATE stocktakes SET physical=book-3.5, diff=-3.5 WHERE id=?", (st["id"],))
    S.stocktake_approve(con, SYS, st["id"], "Moisture loss / roll core weight")
    # scrap sent
    B.scrap_action(con, SYS, {"kind": "SENT", "site_id": jlg, "kg": 4, "slip": "WS-7781", "recipient": "Jalgaon Plastic Recyclers (demo)", "vehicle": "MH19-T-1102"})
    # exception (open) for shift close demo
    ins(con, "exceptions", site_id=jlg, kind="WEIGHT_TOLERANCE", ref=jl[2], detail="Seeded: 22.9 kg vs standard 21.0 kg (9%) — review", biz_date=d(-1), shift="DAY")
    # ---------------- CRM & comms
    stages = [("Kisan Agro Services (demo)", "+91-90000-30001", "WEBCHAT", "Flat drip 16mm for 5 acres", "NEW", 85000),
              ("Patil Farms (demo)", "+91-90000-30002", "WHATSAPP", "Hydrogol 16mm", "CONTACTED", 140000),
              ("Green Valley FPO (demo)", "+91-90000-30003", "EMAIL", "Laterals for FPO members", "QUALIFIED", 360000),
              ("Om Sai Traders (demo)", "+91-90000-30004", "SMS", "Dealer enquiry", "LOST", 50000)]
    for i, (n_, ph, src_, intr, stg, val) in enumerate(stages, 1):
        lid = ins(con, "leads", no=f"LD-{i:05d}", name=n_, phone=ph, source=src_, interest=intr, owner="sales", stage=stg, next_follow=d(i), est_value=val)
        ins(con, "activities", ref_type="lead", ref_id=lid, kind="CALL" if i % 2 else "TASK", note=f"Follow up on {intr}", due=d(i), actor="sales", ts=f"{d(-1)}T11:00:00Z")
    con.execute("INSERT INTO meta(k,v) VALUES('seq_LD','4')")
    c = B.inject_inbound(con, SYS, {"channel": "WHATSAPP", "contact": "+91-90000-30002", "name": "Patil Farms (demo)", "body": "Need rate for Hydrogol 16mm 40cm, 30 bundles"})
    con.execute("UPDATE conversations SET lead_id=2, assignee='comms' WHERE id=?", (c["id"],))
    con.execute("UPDATE leads SET conversation_id=? WHERE id=2", (c["id"],))
    B.reply(con, {"username": "comms", "name": "Chetan"}, c["id"], "Namaste! Sharing the rate shortly. Is delivery to Jalgaon district?", idem="seed-r1")
    B.inject_inbound(con, SYS, {"channel": "EMAIL", "contact": "orders@krishi-kendra.example", "body": "Please share dispatch schedule for remaining 4 bundles."})
    for contact, ch, mk in (("+91-90000-10001", "WHATSAPP", 1), ("+91-90000-10002", "WHATSAPP", 1), ("+91-90000-10003", "WHATSAPP", 0), ("+91-90000-10004", "WHATSAPP", 1),
                            ("+91-90000-30002", "WHATSAPP", 1), ("+91-90000-30001", "WEBCHAT", 1)):
        B.set_consent(con, contact, ch, mk, "seed: recorded opt-in form" if mk else "seed: replied STOP")
    for ch, prov in (("WHATSAPP", "Any BSP (simulated)"), ("EMAIL", "SMTP (simulated)"), ("SMS", "Any SMS gateway (simulated)"), ("WEBCHAT", "Website widget (simulated)")):
        ins(con, "channel_connections", channel=ch, provider=prov, status="CONNECTED (SIMULATED)", simulated=1, webhook_secret_ref=f"secret-store://{ch.lower()}-webhook")
    t1 = ins(con, "templates", name="Rabi season offer", channel="WHATSAPP", version=2, status="APPROVED", category="MARKETING", body="Hi {{name}}, Rabi season rates on flat drip are live. Reply YES for a quote.")
    t2 = ins(con, "templates", name="Quote follow-up", channel="WHATSAPP", version=1, status="APPROVED", category="MARKETING", body="Hi {{name}}, checking if you had a chance to review our quotation.")
    ins(con, "templates", name="Dispatch notice", channel="WHATSAPP", version=1, status="APPROVED", category="TRANSACTIONAL", body="Order {{order}} dispatched on vehicle {{vehicle}}.")
    ins(con, "templates", name="New year greetings", channel="EMAIL", version=1, status="DRAFT", category="MARKETING", body="Season's greetings from Sanghavi (demo).")
    ins(con, "campaigns", name="Rabi season offer — customers", template_id=t1, channel="WHATSAPP", audience="All customers with WhatsApp consent", test_mode=0, status="DRAFT", scheduled_at=f"{d(1)}T10:00:00")
    ins(con, "automations", name="Quote follow-up after 48h", trigger="quote.sent", condition="quote not accepted", delay_hours=48, template_id=t2)
    integ = ins(con, "integrations", name="Accounting export (simulated, Tally-ready contract)", kind="ACCOUNTING", status="ACTIVE (SIMULATED)", mapping=json.dumps({"tax_exempt_parties": []}))
    B.accounting_sync(con, SYS)   # creates one ERROR (party without GSTIN) with a clear fix
    # ---------------- maintenance, electricity, attendance, payroll
    w1 = B.wo_create(con, SYS, {"machine_id": mach["M02"], "kind": "BREAKDOWN", "description": "Haul-off belt slipping", "technician": "Vijay Deshmukh", "due_date": d(-5)})
    con.execute("UPDATE meta SET v=? WHERE k='biz_date'", (d(-5),))
    B.wo_complete(con, SYS, w1["id"], {"parts_cost": 3800, "labour_cost": 900, "downtime_min": 210})
    con.execute("UPDATE meta SET v=? WHERE k='biz_date'", (DEMO_DATE,))
    B.wo_create(con, SYS, {"machine_id": mach["M06"], "kind": "BREAKDOWN", "description": "Extruder heater zone 3 not reaching setpoint", "technician": "Vijay Deshmukh"})
    for mc, task, every, last in (("M01", "Screw & barrel inspection", 30, d(-40)), ("M03", "Gearbox oil change", 90, d(-20)), ("M05", "Vacuum tank cleaning", 15, d(-10))):
        ins(con, "pm_schedule", machine_id=mach[mc], task=task, every_days=every, last_done=last, next_due=(dt.date.fromisoformat(last) + dt.timedelta(days=every)).isoformat())
    met = {"JLG-MAIN": ins(con, "meters", site_id=jlg, code="JLG-MAIN", name="Jalgaon HT main", multiplier=1),
           "JLG-UTIL": ins(con, "meters", site_id=jlg, code="JLG-UTIL", name="Jalgaon utilities (chiller/compressor)", multiplier=1),
           "VRK-MAIN": ins(con, "meters", site_id=vrk, code="VRK-MAIN", name="Varkhedi HT main", multiplier=1)}
    start = dt.date(2026, 10, 31)
    vals = {"JLG-MAIN": 182000.0, "JLG-UTIL": 41000.0, "VRK-MAIN": 96000.0}
    i = 0
    while start <= dt.date.fromisoformat(DEMO_DATE):
        for code, mid in met.items():
            if code == "VRK-MAIN" and start.isoformat() == DEMO_DATE: continue   # missing reading warning
            for shift in ("DAY", "NIGHT"):
                if start.isoformat() == DEMO_DATE and shift == "NIGHT": continue
                i += 1
                inc = {"JLG-MAIN": 150, "JLG-UTIL": 30, "VRK-MAIN": 95}[code] * (1 + ((i * 13) % 7 - 3) / 50) * (0.4 if start.weekday() == 6 else 1)
                vals[code] = round(vals[code] + inc, 1)
                ins(con, "meter_readings", meter_id=mid, ts=f"{start.isoformat()}T{'20:00' if shift == 'DAY' else '23:59'}:00", biz_date=start.isoformat(), shift=shift,
                    kind="NORMAL", kwh=vals[code], kvah=round(vals[code] * 1.04, 1), pf=0.96, actor="seed")
        start += dt.timedelta(days=1)
    for s, code, f in ((jlg, ("JLG-MAIN", "JLG-UTIL"), 1.06), (vrk, ("VRK-MAIN",), 1.01)):
        e = B.energy_between(con, s, "2026-11-01", "2026-11-30")["kwh"]
        t = one(con, "SELECT * FROM tariffs WHERE site_id=?", (s,))
        ins(con, "bills", site_id=s, month="2026-11", billed_kwh=round(e * f), amount=round(t["fixed_monthly"] + e * f * t["energy_rate"]), status="ENTERED",
            note="JLG variance 6%: check unmetered colony/common-area feeder" if f > 1.05 else "")
    for kind, s_, e_, pd_, st_ in (("WEEKLY", "2026-12-06", "2026-12-11", "2026-12-12", "LOCKED"), ("WEEKLY", "2026-12-13", "2026-12-18", "2026-12-19", "OPEN"),
                                   ("MONTHLY", "2026-11-01", "2026-11-30", "2026-12-01", "LOCKED"), ("MONTHLY", "2026-12-01", "2026-12-31", "2027-01-01", "OPEN")):
        ins(con, "pay_periods", kind=kind, start=s_, end=e_, payday=pd_, status=st_, locked_by="hr" if st_ == "LOCKED" else None)
    day = dt.date(2026, 11, 1)
    k = 0
    while day <= dt.date.fromisoformat(DEMO_DATE):
        for idx, eid in enumerate(emps):
            if day.weekday() == 5: continue                       # Saturday weekly off / payday
            if day.isoformat() == DEMO_DATE and idx in (4, 13): continue   # missing attendance warning
            k += 1
            st_ = "A" if k % 17 == 0 else "H" if k % 23 == 0 else "L" if k % 29 == 0 else "P"
            sh = one(con, "SELECT shift FROM employees WHERE id=?", (eid,))["shift"]
            ins(con, "attendance", employee_id=eid, biz_date=day.isoformat(), shift=sh, status=st_, ot_hours=2 if (k % 9 == 0 and st_ == "P") else 0, actor="seed")
        day += dt.timedelta(days=1)
    wk = one(con, "SELECT id FROM pay_periods WHERE kind='WEEKLY' AND status='OPEN'")["id"]
    ins(con, "pay_adjustments", period_id=wk, employee_id=emps[2], kind="ADVANCE", amount=-500, reason="Salary advance 10 Dec", actor="hr")
    # locked costing run (preserved rate snapshot)
    B.create_cost_run(con, {"username": "accounts"}, {"product_id": prods["FLT-16-30-500"], "site_id": jlg, "from": d(-6), "to": d(-1)})
    con.execute("UPDATE outbox SET status='FAILED', error='Simulated provider timeout' WHERE idem_key='seed-r1'")
    con.execute("UPDATE messages SET status='FAILED' WHERE outbox_id=(SELECT id FROM outbox WHERE idem_key='seed-r1')")


if __name__ == "__main__":
    print("Seeded", reset())

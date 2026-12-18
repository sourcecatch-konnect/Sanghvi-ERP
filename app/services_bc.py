"""Project B (manufacturing, costing, utilities, maintenance, workforce) and Project C (sales, comms, integrations)."""
import json, datetime as dt
from .db import AppError, rows, one, money, kg, audit
from .services import (now, biz_date, next_no, check_site, need, pos, post_move, wh_of, balance, enqueue, dispatch_outbox,
                       transition, get_bundle, _new_print_job, _attempt_print)

D = dt.date.fromisoformat


def days(a, b):
    d, out = D(a), []
    while d <= D(b):
        out.append(d.isoformat()); d += dt.timedelta(days=1)
    return out


# ---------------------------------------------------------------- procurement
def create_po(con, user, p):
    sup = one(con, "SELECT * FROM parties WHERE id=? AND is_supplier=1", (need(p.get("supplier_id"), "supplier_id"),))
    if not sup: raise AppError(422, "Choose a supplier", "supplier_id")
    site = int(need(p.get("site_id"), "site_id")); check_site(user, site)
    lines = need(p.get("lines"), "lines", "Add at least one line")
    no = next_no(con, "PO")
    con.execute("INSERT INTO purchase_orders(no,supplier_id,site_id,po_date,status) VALUES(?,?,?,?,'OPEN')", (no, sup["id"], site, biz_date(con)))
    po = one(con, "SELECT * FROM purchase_orders WHERE no=?", (no,))
    for l in lines:
        con.execute("INSERT INTO po_lines(po_id,material_id,qty,rate) VALUES(?,?,?,?)", (po["id"], int(l["material_id"]), pos(l["qty"], "qty"), pos(l["rate"], "rate")))
    audit(con, user["username"], "po.create", no)
    return po_detail(con, po["id"])


def po_detail(con, po_id):
    po = one(con, "SELECT po.*, p.name supplier FROM purchase_orders po JOIN parties p ON p.id=po.supplier_id WHERE po.id=?", (po_id,))
    if not po: raise AppError(404, "PO not found")
    po["lines"] = rows(con, """SELECT l.*, m.code, m.name, m.unit, ROUND(l.qty-l.received-l.rejected,3) pending FROM po_lines l
        JOIN materials m ON m.id=l.material_id WHERE l.po_id=?""", (po_id,))
    po["grns"] = rows(con, "SELECT * FROM grns WHERE po_id=?", (po_id,))
    return po


def receive_grn(con, user, p):
    po = po_detail(con, int(need(p.get("po_id"), "po_id")))
    check_site(user, po["site_id"])
    if po["status"] == "CLOSED": raise AppError(409, "PO is closed")
    no, bd = next_no(con, "GRN"), biz_date(con)
    con.execute("INSERT INTO grns(no,po_id,supplier_id,site_id,challan,grn_date,status,actor) VALUES(?,?,?,?,?,?,'POSTED',?)",
                (no, po["id"], po["supplier_id"], po["site_id"], need(p.get("challan"), "challan"), bd, user["username"]))
    gid = one(con, "SELECT id FROM grns WHERE no=?", (no,))["id"]
    wh = int(p.get("warehouse_id") or wh_of(con, po["site_id"], "RM"))
    got = 0
    for l in p.get("lines", []):
        pl = next((x for x in po["lines"] if x["id"] == int(l["po_line_id"])), None)
        if not pl: raise AppError(422, "Line not on this PO")
        acc, rej = float(l.get("accepted") or 0), float(l.get("rejected") or 0)
        if acc < 0 or rej < 0: raise AppError(422, "Quantities cannot be negative")
        if acc + rej == 0: continue
        if acc + rej > pl["pending"] + 0.0005:
            raise AppError(422, f"{pl['code']}: receiving {acc + rej} exceeds pending {pl['pending']}", "accepted")
        con.execute("INSERT INTO grn_lines(grn_id,po_line_id,material_id,lot,accepted,rejected,rate,warehouse_id,posted) VALUES(?,?,?,?,?,?,?,?,1)",
                    (gid, pl["id"], pl["material_id"], l.get("lot") or no, acc, rej, pl["rate"], wh))
        con.execute("UPDATE po_lines SET received=received+?, rejected=rejected+? WHERE id=?", (acc, rej, pl["id"]))
        post_move(con, user["username"], po["site_id"], wh, "MAT", pl["material_id"], acc, pl["unit"], "GRN", no, bd, note=f"lot {l.get('lot') or no}")
        got += 1
    if not got: raise AppError(422, "Enter a received quantity on at least one line")
    left = con.execute("SELECT COALESCE(SUM(qty-received-rejected),0) FROM po_lines WHERE po_id=?", (po["id"],)).fetchone()[0]
    con.execute("UPDATE purchase_orders SET status=? WHERE id=?", ("CLOSED" if left <= 0.0005 else "PARTIAL", po["id"]))
    audit(con, user["username"], "grn.post", no)
    return po_detail(con, po["id"])


# ---------------------------------------------------------------- material issue / consumption / batches
def material_txn(con, user, p):
    kind = need(p.get("kind"), "kind")
    b = one(con, "SELECT * FROM batches WHERE id=?", (int(need(p.get("batch_id"), "batch_id")),))
    if not b: raise AppError(404, "Batch not found")
    check_site(user, b["site_id"])
    if b["status"] == "COMPLETED" and kind != "RETURN": raise AppError(409, "Batch is completed")
    m = one(con, "SELECT * FROM materials WHERE id=?", (int(need(p.get("material_id"), "material_id")),))
    q = pos(p.get("qty"), "qty")
    if m["unit"] == "PCS" and q != int(q): raise AppError(422, "PCS quantities must be whole numbers", "qty")
    store, wip, bd, no = wh_of(con, b["site_id"], "RM"), wh_of(con, b["site_id"], "WIP"), biz_date(con), next_no(con, "MTX")
    if kind == "ISSUE":      # transfer store -> WIP
        post_move(con, user["username"], b["site_id"], store, "MAT", m["id"], -q, m["unit"], "ISSUE", no, bd)
        post_move(con, user["username"], b["site_id"], wip, "MAT", m["id"], q, m["unit"], "ISSUE", no, bd)
    elif kind == "CONSUME":  # distinct consumption event out of WIP
        post_move(con, user["username"], b["site_id"], wip, "MAT", m["id"], -q, m["unit"], "CONSUME", no, bd)
    elif kind == "RETURN":
        post_move(con, user["username"], b["site_id"], wip, "MAT", m["id"], -q, m["unit"], "RETURN", no, bd)
        post_move(con, user["username"], b["site_id"], store, "MAT", m["id"], q, m["unit"], "RETURN", no, bd)
    else:
        raise AppError(422, "kind must be ISSUE, CONSUME or RETURN", "kind")
    con.execute("INSERT INTO material_txns(no,kind,site_id,batch_id,machine_id,material_id,qty,unit,biz_date,actor) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (no, kind, b["site_id"], b["id"], b["machine_id"], m["id"], q, m["unit"], bd, user["username"]))
    return batch_detail(con, b["id"])


def coating(con, user, p):
    b = one(con, "SELECT * FROM batches WHERE id=?", (int(need(p.get("batch_id"), "batch_id")),))
    check_site(user, b["site_id"])
    h, l, o = (float(p.get(k) or 0) for k in ("hdpe", "lldpe", "other"))
    if min(h, l, o) < 0 or h + l + o <= 0: raise AppError(422, "Enter coating quantities in kg", "hdpe")
    con.execute("INSERT INTO coating_mix(batch_id,hdpe,lldpe,other,total,biz_date) VALUES(?,?,?,?,?,?)", (b["id"], h, l, o, kg(h + l + o), biz_date(con)))
    return batch_detail(con, b["id"])


def create_batch(con, user, p):
    m = one(con, "SELECT * FROM machines WHERE id=?", (int(need(p.get("machine_id"), "machine_id")),))
    pr = one(con, "SELECT * FROM products WHERE id=?", (int(need(p.get("product_id"), "product_id")),))
    check_site(user, m["site_id"])
    bd = biz_date(con)
    rec = one(con, "SELECT * FROM recipes WHERE family_id=? AND status='APPROVED' AND effective<=? ORDER BY effective DESC, version DESC LIMIT 1",
              (pr["family_id"], bd))
    if not rec: raise AppError(409, "No approved recipe for this product family")
    no = next_no(con, "BAT")
    con.execute("""INSERT INTO batches(no,site_id,machine_id,product_id,shift,biz_date,target_kg,recipe_id,status,operator,helper,started_at)
        VALUES(?,?,?,?,?,?,?,?,'RUNNING',?,?,?)""", (no, m["site_id"], m["id"], pr["id"], need(p.get("shift"), "shift"), bd,
                                                    pos(p.get("target_kg"), "target_kg"), rec["id"], p.get("operator") or "", p.get("helper") or "", now()))
    return batch_detail(con, one(con, "SELECT id FROM batches WHERE no=?", (no,))["id"])


def record_output(con, user, p):
    b = one(con, "SELECT * FROM batches WHERE id=?", (int(need(p.get("batch_id"), "batch_id")),))
    check_site(user, b["site_id"])
    if b["status"] != "RUNNING": raise AppError(409, "Batch is not running")
    pr = one(con, "SELECT * FROM products WHERE id=?", (b["product_id"],))
    good, rej, bd = float(p.get("good_qty") or 0), float(p.get("reject_kg") or 0), biz_date(con)
    if good < 0 or rej < 0: raise AppError(422, "Quantities cannot be negative")
    if good and pr["tracking"] == "SERIAL":
        raise AppError(422, "Serialized pipe output comes only from weighed bundles; good output is counted from linked bundles", "good_qty")
    if good:
        if pr["unit"] == "PCS" and good != int(good): raise AppError(422, "PCS must be whole numbers", "good_qty")
        post_move(con, user["username"], b["site_id"], wh_of(con, b["site_id"], "FG"), "PROD", pr["id"], good, pr["unit"], "PRODUCTION", b["no"], bd)
        con.execute("UPDATE batches SET good_qty=good_qty+? WHERE id=?", (good, b["id"]))
    if rej:   # rejection is recorded once, as scrap generated; it is not deducted from good output again
        con.execute("UPDATE batches SET reject_kg=reject_kg+? WHERE id=?", (rej, b["id"]))
        sn = next_no(con, "SCR")
        con.execute("INSERT INTO scrap(no,site_id,kind,batch_id,machine_id,shift,reason,kg,disposition,biz_date) VALUES(?,?,'GENERATED',?,?,?,?,?,'IN_SCRAP_STORE',?)",
                    (sn, b["site_id"], b["id"], b["machine_id"], b["shift"], p.get("reason") or "Process rejection", rej, bd))
        post_move(con, user["username"], b["site_id"], wh_of(con, b["site_id"], "SCRAP"), "MAT", _scrap_mat(con), rej, "KG", "SCRAP", sn, bd)
    return batch_detail(con, b["id"])


def _scrap_mat(con):
    return one(con, "SELECT id FROM materials WHERE code='SCRAP-MIX'")["id"]


def complete_batch(con, user, batch_id):
    b = batch_detail(con, batch_id)
    check_site(user, b["site_id"])
    if b["status"] != "RUNNING": raise AppError(409, "Batch is not running")
    con.execute("UPDATE batches SET status='COMPLETED', ended_at=? WHERE id=?", (now(), batch_id))
    return batch_detail(con, batch_id)


def batch_detail(con, batch_id):
    b = one(con, """SELECT b.*, m.code machine, p.sku, p.name product, p.tracking, p.family_id, p.std_wt, r.version recipe_version FROM batches b
        JOIN machines m ON m.id=b.machine_id JOIN products p ON p.id=b.product_id LEFT JOIN recipes r ON r.id=b.recipe_id WHERE b.id=?""", (batch_id,))
    if not b: raise AppError(404, "Batch not found")
    bun = one(con, "SELECT COUNT(*) n, COALESCE(SUM(weight),0) kg FROM bundles WHERE batch_id=? AND status NOT IN ('REJECTED','DAMAGED')", (batch_id,))
    b["bundles"], b["bundle_kg"] = bun["n"], kg(bun["kg"])
    b["output_kg"] = b["bundle_kg"] if b["tracking"] == "SERIAL" else kg(b["good_qty"] / (one(con, "SELECT drippers_per_kg d FROM families WHERE id=?", (b["family_id"],))["d"] or 1))
    b["materials"] = reconcile_batch(con, b)
    b["coating"] = rows(con, "SELECT * FROM coating_mix WHERE batch_id=?", (batch_id,))
    b["txns"] = rows(con, "SELECT t.*, m.code FROM material_txns t JOIN materials m ON m.id=t.material_id WHERE batch_id=? ORDER BY t.id", (batch_id,))
    return b


def standard_usage(con, recipe_id, output_kg, bundles):
    """Standard quantity per material for an output. Parts are normalised to output kg; PCS rounded up to whole pieces."""
    lines = rows(con, "SELECT rl.*, m.code FROM recipe_lines rl JOIN materials m ON m.id=rl.material_id WHERE recipe_id=?", (recipe_id,))
    parts = sum(l["qty"] for l in lines if l["basis"] == "PARTS") or 1
    out = {}
    for l in lines:
        if l["basis"] == "PARTS": q = kg(output_kg * l["qty"] / parts)
        elif l["basis"] == "PCS_PER_KG": q = float(-(-int(output_kg * l["qty"] * 1000) // 1000))
        else: q = kg(bundles * l["qty"])   # PER_BUNDLE (packaging)
        out[l["material_id"]] = {"code": l["code"], "component": l["component"], "unit": l["unit"], "standard": q}
    return out


def reconcile_batch(con, b):
    std = standard_usage(con, b["recipe_id"], b["output_kg"], b["bundles"]) if b["recipe_id"] else {}
    agg = {r["material_id"]: r for r in rows(con, """SELECT t.material_id, m.code, m.unit,
        SUM(CASE WHEN kind='ISSUE' THEN qty ELSE 0 END) issued, SUM(CASE WHEN kind='RETURN' THEN qty ELSE 0 END) returned,
        SUM(CASE WHEN kind='CONSUME' THEN qty ELSE 0 END) consumed FROM material_txns t JOIN materials m ON m.id=t.material_id WHERE batch_id=? GROUP BY t.material_id""", (b["id"],))}
    out = []
    for mid in sorted(set(std) | set(agg)):
        a = agg.get(mid) or {"issued": 0, "returned": 0, "consumed": 0, "code": std[mid]["code"], "unit": std[mid]["unit"]}
        s = std.get(mid, {}).get("standard")
        wip = kg(a["issued"] - a["returned"] - a["consumed"])
        flag = "MISSING_CONSUMPTION" if a["issued"] and not a["consumed"] else ("NOT_ISSUED" if s and not a["issued"] else "")
        out.append({"material": a["code"], "unit": a["unit"], "issued": kg(a["issued"]), "returned": kg(a["returned"]), "consumed": kg(a["consumed"]),
                    "wip": wip, "standard": s, "variance": kg(a["consumed"] - s) if s is not None and a["consumed"] else None, "flag": flag})
    return out


def scrap_action(con, user, p):
    kind = need(p.get("kind"), "kind")
    site = int(need(p.get("site_id"), "site_id")); check_site(user, site)
    q, bd, no = pos(p.get("kg"), "kg"), biz_date(con), next_no(con, "SCR")
    sw, sm = wh_of(con, site, "SCRAP"), _scrap_mat(con)
    if kind == "SENT":
        post_move(con, user["username"], site, sw, "MAT", sm, -q, "KG", "SCRAP_SENT", no, bd)
        con.execute("INSERT INTO scrap(no,site_id,kind,kg,slip,recipient,vehicle,disposition,biz_date) VALUES(?,?,'SENT',?,?,?,?,'SOLD',?)",
                    (no, site, q, need(p.get("slip"), "slip"), need(p.get("recipient"), "recipient"), p.get("vehicle") or "", bd))
    elif kind == "REPROCESSED":
        y = float(need(p.get("yield_kg"), "yield_kg"))
        if y < 0 or y > q: raise AppError(422, "Yield must be between 0 and the input kg", "yield_kg")
        post_move(con, user["username"], site, sw, "MAT", sm, -q, "KG", "REPROCESS", no, bd)
        rg = one(con, "SELECT id FROM materials WHERE code='REGRIND'")["id"]
        post_move(con, user["username"], site, wh_of(con, site, "RM"), "MAT", rg, y, "KG", "REPROCESS", no, bd)
        con.execute("INSERT INTO scrap(no,site_id,kind,kg,yield_kg,loss_kg,disposition,biz_date) VALUES(?,?,'REPROCESSED',?,?,?,'REGRIND',?)",
                    (no, site, q, y, kg(q - y), bd))
    else:
        raise AppError(422, "kind must be SENT or REPROCESSED", "kind")
    return scrap_summary(con, site)


def scrap_summary(con, site_id):
    r = one(con, """SELECT SUM(CASE WHEN kind='GENERATED' THEN kg ELSE 0 END) generated, SUM(CASE WHEN kind='SENT' THEN kg ELSE 0 END) sent,
        SUM(CASE WHEN kind='REPROCESSED' THEN kg ELSE 0 END) reprocessed, SUM(COALESCE(loss_kg,0)) loss FROM scrap WHERE site_id=?""", (site_id,))
    r = {k: kg(v or 0) for k, v in r.items()}
    r["remaining_by_events"] = kg(r["generated"] - r["sent"] - r["reprocessed"])
    r["remaining_by_ledger"] = balance(con, "MAT", _scrap_mat(con), site_id=site_id)
    r["balanced"] = abs(r["remaining_by_events"] - r["remaining_by_ledger"]) < 0.01
    return r


def convert(con, user, p):
    uids = [u.strip().upper() for u in need(p.get("source_uids"), "source_uids") if u.strip()]
    tgt = one(con, "SELECT * FROM products WHERE id=?", (int(need(p.get("target_product_id"), "target_product_id")),))
    weights = [pos(w, "target_weights") for w in need(p.get("target_weights"), "target_weights")]
    loss = float(p.get("loss_kg") or 0)
    if len(set(uids)) != len(uids): raise AppError(422, "A source bundle is listed twice")
    src = [get_bundle(con, u, user) for u in uids]
    if any(b["status"] != "AVAILABLE" for b in src): raise AppError(409, "All source bundles must be AVAILABLE")
    site = src[0]["site_id"]
    sk, tk = kg(sum(b["weight"] for b in src)), kg(sum(weights))
    if abs(sk - tk - loss) > 0.01:
        raise AppError(422, f"Unbalanced: source {sk} kg ≠ target {tk} kg + loss {loss} kg", "loss_kg")
    no, bd = next_no(con, "CNV"), biz_date(con)
    for b in src:
        transition(con, b, "CONVERTED", user["username"], f"Converted in {no}", no)
    mach = src[0]["machine_id"]; site_code = one(con, "SELECT code FROM sites WHERE id=?", (site,))["code"]
    new = []
    for i, w in enumerate(weights, 1):
        uid = f"{site_code}-CNV-{no[-5:]}-{i:02d}"
        cur = con.execute("""INSERT INTO bundles(uid,product_id,machine_id,site_id,shift,prod_date,serial,weight,operator,helper,status,warehouse_id,parent_uid,source,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,'PENDING_LABEL',?,?,'CONVERSION',?)""", (uid, tgt["id"], mach, site, "DAY", bd, i, w, user["name"], user["name"],
                                                                         wh_of(con, site, "FG"), ",".join(uids), now()))
        con.execute("INSERT INTO bundle_events(bundle_id,from_status,to_status,actor,reason,ref,ts) VALUES(?,?,?,?,?,?,?)",
                    (cur.lastrowid, None, "PENDING_LABEL", user["username"], f"Created from {','.join(uids)}", no, now()))
        _attempt_print(con, user, _new_print_job(con, cur.lastrowid, "PRINT", "conversion"))
        new.append(uid)
    if loss > 0:
        post_move(con, user["username"], site, wh_of(con, site, "SCRAP"), "MAT", _scrap_mat(con), loss, "KG", "CONVERSION_LOSS", no, bd)
        con.execute("INSERT INTO scrap(no,site_id,kind,reason,kg,disposition,biz_date) VALUES(?,?,'GENERATED','Conversion loss',?,'IN_SCRAP_STORE',?)",
                    (no, site, loss, bd))
    con.execute("INSERT INTO conversions(no,site_id,source_uids,target_product_id,target_uids,source_kg,target_kg,loss_kg,status,actor,ts) VALUES(?,?,?,?,?,?,?,?,'POSTED',?,?)",
                (no, site, ",".join(uids), tgt["id"], ",".join(new), sk, tk, loss, user["username"], now()))
    return one(con, "SELECT * FROM conversions WHERE no=?", (no,))


# ---------------------------------------------------------------- costing
def rate(con, kind, ref, d, ov=None):
    key = f"{kind}:{ref}"
    if ov and key in ov: return float(ov[key])
    r = one(con, "SELECT rate FROM rates WHERE kind=? AND ref=? AND from_date<=? AND (to_date IS NULL OR to_date>=?) ORDER BY from_date DESC LIMIT 1",
            (kind, ref, d, d))
    return r["rate"] if r else None


def energy_rate(con, site_id, d, ov=None):
    if ov and "ELECTRICITY:RATE" in ov: return float(ov["ELECTRICITY:RATE"])
    t = one(con, "SELECT * FROM tariffs WHERE site_id=? AND from_date<=? ORDER BY from_date DESC LIMIT 1", (site_id, d))
    return t["energy_rate"] if t else None


def std_cost(con, product_id, d, ov=None, site_id=1, recipe_id=None):
    p = one(con, "SELECT p.*, f.drippers_per_kg FROM products p JOIN families f ON f.id=p.family_id WHERE p.id=?", (product_id,))
    rec = one(con, "SELECT * FROM recipes WHERE id=?", (recipe_id,)) if recipe_id else one(con,
        "SELECT * FROM recipes WHERE family_id=? AND status='APPROVED' AND effective<=? ORDER BY effective DESC, version DESC LIMIT 1", (p["family_id"], d))
    lines = rows(con, "SELECT rl.*, m.code FROM recipe_lines rl JOIN materials m ON m.id=rl.material_id WHERE recipe_id=?", (rec["id"],)) if rec else []
    parts = sum(l["qty"] for l in lines if l["basis"] == "PARTS") or 1
    bw, missing = p["std_wt"], []
    comp = {"material": 0.0, "dripper": 0.0, "packaging": 0.0}
    detail = []
    for l in lines:
        r = rate(con, "MATERIAL", l["code"], d, ov)
        if r is None: missing.append(l["code"]); r = 0
        if l["basis"] == "PARTS": v, c = l["qty"] / parts * r, "material"
        elif l["basis"] == "PCS_PER_KG": v, c = l["qty"] * r, "dripper"
        else: v, c = l["qty"] * r / bw, "packaging"
        comp[c] += v
        detail.append({"component": l["component"], "material": l["code"], "basis": l["basis"], "qty": l["qty"], "rate": r, "per_kg": money(v)})
    rej = rate(con, "ALLOWANCE", "REJECTION_PCT", d, ov) or 0
    kwh = rate(con, "STANDARD", "KWH_PER_KG", d, ov) or 0
    er = energy_rate(con, site_id, d, ov) or 0
    comp["rejection_allowance"] = comp["material"] * rej / 100
    comp["electricity"] = kwh * er
    for k, ref in (("labour", "LABOUR_PER_KG"), ("maintenance", "MAINT_PER_KG"), ("rent_overhead", "RENT_PER_KG")):
        v = rate(con, "STANDARD", ref, d, ov)
        if v is None: missing.append(ref)
        comp[k] = v or 0
    comp = {k: money(v) for k, v in comp.items()}
    per_kg = money(sum(comp.values()))
    return {"product": p["sku"], "recipe_version": rec["version"] if rec else None, "date": d, "per_kg": per_kg, "per_bundle": money(per_kg * bw),
            "bundle_kg": bw, "components": comp, "material_lines": detail, "incomplete": missing, "overrides": ov or {},
            "formula": "per_kg = Σ(parts share × material rate) + drippers/kg × dripper rate + packaging/bundle ÷ bundle kg + rejection% × material + kWh/kg × tariff + labour + maintenance + rent; per_bundle = per_kg × standard bundle kg; 2-dp half-up"}


def actual_cost(con, product_id, site_id, d_from, d_to):
    p = one(con, "SELECT * FROM products WHERE id=?", (product_id,))
    good = con.execute("""SELECT COALESCE(SUM(weight),0) FROM bundles WHERE product_id=? AND site_id=? AND prod_date BETWEEN ? AND ?
        AND status NOT IN ('REJECTED','DAMAGED') AND source='WEIGHMENT'""", (product_id, site_id, d_from, d_to)).fetchone()[0]
    site_kg = con.execute("""SELECT COALESCE(SUM(weight),0) FROM bundles WHERE site_id=? AND prod_date BETWEEN ? AND ? AND status NOT IN ('REJECTED','DAMAGED')
        AND source='WEIGHMENT'""", (site_id, d_from, d_to)).fetchone()[0]
    out, flags = {}, []
    if not good:
        return {"product": p["sku"], "good_kg": 0, "incomplete": ["No production in period"], "per_kg": None, "components": {}}
    share = good / site_kg if site_kg else 0
    cons = rows(con, """SELECT t.material_id, m.code, t.biz_date, t.qty FROM material_txns t JOIN materials m ON m.id=t.material_id JOIN batches b ON b.id=t.batch_id
        WHERE t.kind='CONSUME' AND b.product_id=? AND b.site_id=? AND t.biz_date BETWEEN ? AND ?""", (product_id, site_id, d_from, d_to))
    mat = sum(c["qty"] * (rate(con, "MATERIAL", c["code"], c["biz_date"]) or 0) for c in cons)
    if not cons: flags.append("No consumption entries")
    out["material_and_packaging"] = mat / good
    e = energy_between(con, site_id, d_from, d_to)
    if not e["kwh"]: flags.append("No meter readings")
    out["electricity"] = e["kwh"] * (energy_rate(con, site_id, d_to) or 0) * share / good
    lab = labour_cost(con, site_id, d_from, d_to)
    if not lab: flags.append("No attendance")
    out["labour"] = lab * share / good
    mc = con.execute("""SELECT COALESCE(SUM(parts_cost+labour_cost),0) FROM work_orders w JOIN machines m ON m.id=w.machine_id
        WHERE m.site_id=? AND w.status='DONE' AND w.done_date BETWEEN ? AND ?""", (site_id, d_from, d_to)).fetchone()[0]
    out["maintenance"] = mc * share / good
    out["rent_overhead"] = rate(con, "STANDARD", "RENT_PER_KG", d_to) or 0
    rejkg = con.execute("""SELECT COALESCE(SUM(s.kg),0) FROM scrap s JOIN batches b ON b.id=s.batch_id WHERE b.product_id=? AND s.site_id=? AND s.biz_date BETWEEN ? AND ?""",
                        (product_id, site_id, d_from, d_to)).fetchone()[0]
    out = {k: money(v) for k, v in out.items()}
    per = money(sum(out.values()))
    return {"product": p["sku"], "period": [d_from, d_to], "good_kg": kg(good), "site_kg": kg(site_kg), "allocation_share": money(share, "0.0001"),
            "rejection_kg": kg(rejkg), "rejection_pct": money(rejkg / (good + rejkg) * 100) if good else None, "components": out, "per_kg": per,
            "per_bundle": money(per * p["std_wt"]), "incomplete": flags,
            "rules": "Material = consumption × dated rate; electricity, labour and maintenance allocated by the product's share of site good kg; rent at standard rate."}


def cost_compare(con, product_id, site_id, d_from, d_to):
    s = std_cost(con, product_id, d_to, site_id=site_id)
    a = actual_cost(con, product_id, site_id, d_from, d_to)
    var = None if a["per_kg"] is None else money(a["per_kg"] - s["per_kg"])
    return {"standard": s, "actual": a, "variance_per_kg": var, "variance_pct": money(var / s["per_kg"] * 100) if var is not None and s["per_kg"] else None}


def create_cost_run(con, user, p):
    pid, site = int(need(p.get("product_id"), "product_id")), int(p.get("site_id") or 1)
    d_from, d_to = need(p.get("from"), "from"), need(p.get("to"), "to")
    snap = cost_compare(con, pid, site, d_from, d_to)
    no = next_no(con, "CR")
    con.execute("INSERT INTO cost_runs(no,kind,period,site_id,status,snapshot,created_at,approved_by) VALUES(?,?,?,?,'LOCKED',?,?,?)",
                (no, "STD_VS_ACTUAL", f"{d_from}..{d_to}", site, json.dumps(snap), now(), user["username"]))
    audit(con, user["username"], "costrun.lock", no)
    return one(con, "SELECT * FROM cost_runs WHERE no=?", (no,))


def quote_calc(con, p):
    fam = one(con, "SELECT * FROM families WHERE id=?", (int(need(p.get("family_id"), "family_id")),))
    prod = one(con, "SELECT * FROM products WHERE family_id=? AND tracking='SERIAL' ORDER BY id LIMIT 1", (fam["id"],))
    d = p.get("date") or biz_date(con)
    ov = p.get("overrides") or {}
    s = std_cost(con, prod["id"], d, ov)
    tw, pw = pos(p.get("target_weight"), "target_weight"), float(p.get("packaging_weight") or 0)
    length, spacing = float(p.get("length_m") or prod["length_m"]), float(p.get("spacing_cm") or prod["spacing_cm"])
    drippers = int(length * 100 / spacing) if spacing else 0
    pipe_kg = tw - pw
    if pipe_kg <= 0: raise AppError(422, "Target weight must exceed packaging weight", "target_weight")
    c = s["components"]
    cost = (c["material"] + c["rejection_allowance"] + c["electricity"] + c["labour"] + c["maintenance"] + c["rent_overhead"]) * pipe_kg \
        + drippers * (rate(con, "MATERIAL", "DRIP-INLINE", d, ov) or 0) + (fam["pack_cost"] or 0)
    mk, tax = float(p.get("margin_pct") or 0), float(p.get("tax_pct") or 0)
    if mk >= 100: raise AppError(422, "Margin must be below 100%", "margin_pct")
    price = cost / (1 - mk / 100)
    return {"family": fam["code"], "drippers_per_bundle": drippers, "pipe_kg": kg(pipe_kg), "cost_per_bundle": money(cost),
            "price_ex_tax": money(price), "tax": money(price * tax / 100), "price_inc_tax": money(price * (1 + tax / 100)),
            "price_per_kg": money(price / tw), "standard": s,
            "formula": "cost = per-kg conversion & material × pipe kg + drippers × dripper rate + family packaging cost; price = cost ÷ (1 − margin%); tax illustrative"}


# ---------------------------------------------------------------- machines / maintenance
def working_days(m, a, b):
    return [x for x in days(a, b) if D(x).weekday() < min(m["days_week"], 7) or (m["days_week"] >= 7)]


def machine_perf(con, site_id, a, b):
    out = []
    for m in rows(con, "SELECT * FROM machines WHERE site_id=? AND active=1 ORDER BY code", (site_id,)):
        wd = working_days(m, a, b)
        bk = rows(con, "SELECT prod_date d, COUNT(*) n, SUM(weight) kg FROM bundles WHERE machine_id=? AND prod_date BETWEEN ? AND ? AND source='WEIGHMENT' GROUP BY prod_date", (m["id"], a, b))
        bq = rows(con, """SELECT b.biz_date d, SUM(b.good_qty / f.drippers_per_kg) kg FROM batches b JOIN products p ON p.id=b.product_id JOIN families f ON f.id=p.family_id
            WHERE b.machine_id=? AND p.tracking='QTY' AND b.biz_date BETWEEN ? AND ? GROUP BY b.biz_date""", (m["id"], a, b))
        dt_ = rows(con, "SELECT biz_date d, SUM(minutes) mins FROM downtime WHERE machine_id=? AND biz_date BETWEEN ? AND ? GROUP BY biz_date", (m["id"], a, b))
        rej = con.execute("SELECT COALESCE(SUM(kg),0) FROM scrap WHERE machine_id=? AND kind='GENERATED' AND biz_date BETWEEN ? AND ?", (m["id"], a, b)).fetchone()[0]
        akg = sum(x["kg"] or 0 for x in bk) + sum(x["kg"] or 0 for x in bq)
        entered = {x["d"] for x in bk} | {x["d"] for x in bq} | {x["d"] for x in dt_}
        missing = [d for d in wd if d not in entered]
        cap = m["capacity_kg_day"] * len(wd)
        util = akg / cap * 100 if cap else 0
        out.append({"machine": m["code"], "name": m["name"], "working_days": len(wd), "capacity_kg": kg(cap), "actual_kg": kg(akg),
                    "bundles": sum(x["n"] for x in bk), "avg_kg_per_day": kg(akg / max(len(wd) - len(missing), 1)), "utilisation_pct": money(util),
                    "rejection_kg": kg(rej), "rejection_pct": money(rej / (akg + rej) * 100) if akg + rej else 0,
                    "downtime_min": sum(x["mins"] for x in dt_), "missing_entry_days": missing,
                    "status": "MISSING DATA" if missing else ("GOOD" if util >= 75 else "WATCH" if util >= 50 else "LOW")})
    return {"machines": out, "denominator": "capacity kg/day × working days (days_week from machine master); days with no output, batch or downtime entry are 'missing', not zero"}


def wo_create(con, user, p):
    m = one(con, "SELECT * FROM machines WHERE id=?", (int(need(p.get("machine_id"), "machine_id")),))
    check_site(user, m["site_id"])
    no = next_no(con, "WO")
    con.execute("INSERT INTO work_orders(no,machine_id,kind,description,technician,status,due_date,request_by) VALUES(?,?,?,?,?,'OPEN',?,?)",
                (no, m["id"], p.get("kind") or "BREAKDOWN", need(p.get("description"), "description"), p.get("technician") or "", p.get("due_date") or biz_date(con), user["username"]))
    return one(con, "SELECT * FROM work_orders WHERE no=?", (no,))


def wo_complete(con, user, wo_id, p):
    w = one(con, "SELECT * FROM work_orders WHERE id=?", (wo_id,))
    if not w or w["status"] == "DONE": raise AppError(409, "Work order is not open")
    m = one(con, "SELECT * FROM machines WHERE id=?", (w["machine_id"],)); check_site(user, m["site_id"])
    parts, lab, mins = float(p.get("parts_cost") or 0), float(p.get("labour_cost") or 0), float(p.get("downtime_min") or 0)
    bd = biz_date(con)
    con.execute("UPDATE work_orders SET status='DONE', parts_cost=?, labour_cost=?, downtime_min=?, done_date=?, technician=COALESCE(NULLIF(?,''),technician) WHERE id=?",
                (parts, lab, mins, bd, p.get("technician") or "", wo_id))
    if mins:
        con.execute("INSERT INTO downtime(machine_id,biz_date,shift,minutes,reason,wo_id) VALUES(?,?,?,?,?,?)", (m["id"], bd, p.get("shift") or "DAY", mins, w["description"], wo_id))
    if w["kind"] == "PREVENTIVE":
        con.execute("UPDATE pm_schedule SET last_done=?, next_due=date(?, '+'||every_days||' days') WHERE machine_id=?", (bd, bd, m["id"]))
    audit(con, user["username"], "wo.complete", w["no"])
    return one(con, "SELECT * FROM work_orders WHERE id=?", (wo_id,))


# ---------------------------------------------------------------- electricity
def add_reading(con, user, p):
    m = one(con, "SELECT * FROM meters WHERE id=?", (int(need(p.get("meter_id"), "meter_id")),))
    check_site(user, m["site_id"])
    k, kind = float(need(p.get("kwh"), "kwh")), p.get("kind") or "NORMAL"
    last = one(con, "SELECT * FROM meter_readings WHERE meter_id=? ORDER BY ts DESC, id DESC LIMIT 1", (m["id"],))
    if last and kind == "NORMAL" and k < last["kwh"]:
        raise AppError(422, f"Reading {k} is below the previous {last['kwh']} kWh. Record a meter replacement if the meter changed.", "kwh")
    bd = p.get("biz_date") or biz_date(con)
    ts = p.get("ts") or f"{bd}T{'08:00' if (p.get('shift') or 'DAY') == 'DAY' else '20:00'}:00"
    con.execute("INSERT INTO meter_readings(meter_id,ts,biz_date,shift,kind,kwh,kvah,pf,actor,note) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (m["id"], ts, bd, p.get("shift") or "DAY", kind, k, p.get("kvah"), p.get("pf"), user["username"], p.get("note")))
    return meter_log(con, m["id"])[-5:]


def meter_log(con, meter_id):
    rs = rows(con, "SELECT * FROM meter_readings WHERE meter_id=? ORDER BY ts, id", (meter_id,))
    mult = one(con, "SELECT multiplier FROM meters WHERE id=?", (meter_id,))["multiplier"]
    prev = None
    for r in rs:
        r["delta_kwh"] = 0 if prev is None or r["kind"] == "REPLACEMENT" else kg((r["kwh"] - prev["kwh"]) * mult)
        prev = r
    return rs


def energy_between(con, site_id, a, b):
    tot, by_shift = 0, {}
    for m in rows(con, "SELECT id FROM meters WHERE site_id=?", (site_id,)):
        for r in meter_log(con, m["id"]):
            if a <= r["biz_date"] <= b:
                tot += r["delta_kwh"]; by_shift[r["shift"]] = by_shift.get(r["shift"], 0) + r["delta_kwh"]
    return {"kwh": kg(tot), "by_shift": by_shift}


def reconcile_bill(con, site_id, month):
    bill = one(con, "SELECT * FROM bills WHERE site_id=? AND month=?", (site_id, month))
    if not bill: raise AppError(404, "No bill entered for this month")
    a = month + "-01"
    b = (D(a).replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    e = energy_between(con, site_id, a, b.isoformat())
    t = one(con, "SELECT * FROM tariffs WHERE site_id=? AND from_date<=? ORDER BY from_date DESC LIMIT 1", (site_id, b.isoformat()))
    prod = con.execute("SELECT COALESCE(SUM(weight),0) FROM bundles WHERE site_id=? AND prod_date BETWEEN ? AND ? AND source='WEIGHMENT'", (site_id, a, b.isoformat())).fetchone()[0]
    expected = t["fixed_monthly"] + e["kwh"] * t["energy_rate"]
    var_u = kg(bill["billed_kwh"] - e["kwh"])
    var_pct = money(var_u / e["kwh"] * 100) if e["kwh"] else None
    return {"bill": bill, "metered_kwh": e["kwh"], "by_shift": e["by_shift"], "variance_kwh": var_u, "variance_pct": var_pct,
            "expected_amount": money(expected), "amount_variance": money(bill["amount"] - expected), "production_kg": kg(prod),
            "energy_cost_per_kg": money(bill["amount"] / prod) if prod else None, "kwh_per_kg": money(e["kwh"] / prod, "0.001") if prod else None,
            "tariff": t, "status": "OK" if var_pct is not None and abs(var_pct) <= 3 else "EXCEPTION — investigate (tolerance ±3%)"}


# ---------------------------------------------------------------- attendance & payroll
def period_for(con, d, kind):
    return one(con, "SELECT * FROM pay_periods WHERE kind=? AND start<=? AND end>=?", (kind, d, d))


def mark_attendance(con, user, p):
    e = one(con, "SELECT * FROM employees WHERE id=?", (int(need(p.get("employee_id"), "employee_id")),))
    check_site(user, e["site_id"])
    d, st = p.get("biz_date") or biz_date(con), need(p.get("status"), "status")
    if st not in ("P", "A", "H", "L"): raise AppError(422, "Status must be P, A, H or L", "status")
    kind = "MONTHLY" if e["pay_basis"] == "MONTHLY" else "WEEKLY"
    per = period_for(con, d, kind)
    if per and per["status"] == "LOCKED":
        raise AppError(409, f"Payroll period {per['start']}..{per['end']} is locked; record an adjustment instead")
    ot = float(p.get("ot_hours") or 0)
    if ot < 0 or ot > 8: raise AppError(422, "Overtime must be 0–8 hours", "ot_hours")
    con.execute("""INSERT INTO attendance(employee_id,biz_date,shift,status,ot_hours,actor) VALUES(?,?,?,?,?,?)
        ON CONFLICT(employee_id,biz_date) DO UPDATE SET shift=excluded.shift, status=excluded.status, ot_hours=excluded.ot_hours, actor=excluded.actor""",
                (e["id"], d, p.get("shift") or e["shift"], st, ot, user["username"]))
    return one(con, "SELECT * FROM attendance WHERE employee_id=? AND biz_date=?", (e["id"], d))


ILLUSTRATIVE = {"night_allowance": 60, "ot_multiplier": 1.5, "pf_pct": 12, "esi_pct": 0.75, "esi_ceiling": 21000, "monthly_days": 26}


def payroll(con, period_id, show_wages=True, site_ids=None):
    per = one(con, "SELECT * FROM pay_periods WHERE id=?", (period_id,))
    if not per: raise AppError(404, "Period not found")
    bases = ("MONTHLY",) if per["kind"] == "MONTHLY" else ("DAILY", "WEEKLY")
    out = []
    for e in rows(con, f"SELECT * FROM employees WHERE active=1 AND pay_basis IN ({','.join('?' * len(bases))}) ORDER BY code", bases):
        if site_ids is not None and e["site_id"] not in site_ids: continue
        att = rows(con, "SELECT * FROM attendance WHERE employee_id=? AND biz_date BETWEEN ? AND ?", (e["id"], per["start"], per["end"]))
        paid = sum({"P": 1, "H": 0.5, "L": 1 if e["pay_basis"] == "MONTHLY" else 0}.get(a["status"], 0) for a in att)
        day_rate = e["wage"] / ILLUSTRATIVE["monthly_days"] if e["pay_basis"] == "MONTHLY" else e["wage"]
        basic = paid * day_rate
        ot_h = sum(a["ot_hours"] for a in att)
        ot = ot_h * day_rate / 8 * ILLUSTRATIVE["ot_multiplier"]
        night = sum(1 for a in att if a["shift"] == "NIGHT" and a["status"] in ("P", "H")) * ILLUSTRATIVE["night_allowance"]
        adj = rows(con, "SELECT * FROM pay_adjustments WHERE period_id=? AND employee_id=?", (period_id, e["id"]))
        add = sum(a["amount"] for a in adj if a["amount"] > 0)
        gross = basic + ot + night + add
        ded = {"advances_and_deductions": -sum(a["amount"] for a in adj if a["amount"] < 0)}
        if e["pay_basis"] == "MONTHLY":
            ded["pf_illustrative"] = basic * ILLUSTRATIVE["pf_pct"] / 100
            if gross <= ILLUSTRATIVE["esi_ceiling"]: ded["esi_illustrative"] = gross * ILLUSTRATIVE["esi_pct"] / 100
        ded = {k: money(v) for k, v in ded.items()}
        row = {"employee": e["code"], "name": e["name"], "basis": e["pay_basis"], "days_present": paid, "ot_hours": ot_h, "absent": sum(1 for a in att if a["status"] == "A")}
        if show_wages:
            row.update({"rate": money(day_rate), "basic": money(basic), "overtime": money(ot), "night_allowance": money(night), "additions": money(add),
                        "gross": money(gross), "deductions": ded, "net": money(gross - sum(ded.values())),
                        "calc": f"{paid} days × {money(day_rate)} + {ot_h}h OT × {money(day_rate / 8)} × 1.5 + night {night} + adds {add} − deductions"})
        out.append(row)
    tot = {"employees": len(out)}
    if show_wages:
        tot.update({"gross": money(sum(r["gross"] for r in out)), "net": money(sum(r["net"] for r in out))})
    return {"period": per, "rows": out, "totals": tot, "note": "PF/ESI and allowances are ILLUSTRATIVE demo rates pending client and payroll-expert confirmation. No payments are initiated."}


def labour_cost(con, site_id, a, b):
    cost = 0
    for e in rows(con, "SELECT * FROM employees WHERE site_id=?", (site_id,)):
        n = con.execute("SELECT COALESCE(SUM(CASE status WHEN 'P' THEN 1 WHEN 'H' THEN 0.5 ELSE 0 END),0) FROM attendance WHERE employee_id=? AND biz_date BETWEEN ? AND ?",
                        (e["id"], a, b)).fetchone()[0]
        cost += n * (e["wage"] / 26 if e["pay_basis"] == "MONTHLY" else e["wage"])
    return cost


def lock_period(con, user, period_id):
    per = one(con, "SELECT * FROM pay_periods WHERE id=?", (period_id,))
    if per["status"] == "LOCKED": raise AppError(409, "Period already locked")
    con.execute("UPDATE pay_periods SET status='LOCKED', locked_by=? WHERE id=?", (user["username"], period_id))
    audit(con, user["username"], "payroll.lock", f"period:{period_id}", payroll(con, period_id)["totals"])
    return one(con, "SELECT * FROM pay_periods WHERE id=?", (period_id,))


def pay_adjust(con, user, p):
    per = one(con, "SELECT * FROM pay_periods WHERE id=?", (int(need(p.get("period_id"), "period_id")),))
    if per["status"] == "LOCKED": raise AppError(409, "Period is locked; add the correction to the next open period")
    amt = float(need(p.get("amount"), "amount"))
    con.execute("INSERT INTO pay_adjustments(period_id,employee_id,kind,amount,reason,actor) VALUES(?,?,?,?,?,?)",
                (per["id"], int(need(p.get("employee_id"), "employee_id")), p.get("kind") or "CORRECTION", amt, need(p.get("reason"), "reason"), user["username"]))
    return {"ok": True}


# ---------------------------------------------------------------- data health
def data_health(con, site_id, bd):
    issues = []
    a = (D(bd) - dt.timedelta(days=6)).isoformat()
    for m in machine_perf(con, site_id, a, bd)["machines"]:
        for d in m["missing_entry_days"]:
            issues.append({"check": "Missing production entry", "ref": m["machine"], "date": d, "severity": "WARN", "fix": "Enter production, batch or downtime for the day"})
    for e in rows(con, "SELECT e.code,e.name FROM employees e WHERE e.site_id=? AND e.active=1 AND NOT EXISTS (SELECT 1 FROM attendance a WHERE a.employee_id=e.id AND a.biz_date=?)", (site_id, bd)):
        issues.append({"check": "Missing attendance", "ref": e["code"], "date": bd, "severity": "WARN", "fix": "People & Payroll → Shift attendance"})
    for m in rows(con, "SELECT * FROM meters WHERE site_id=? AND NOT EXISTS (SELECT 1 FROM meter_readings r WHERE r.meter_id=meters.id AND r.biz_date=?)", (site_id, bd)):
        issues.append({"check": "Missing meter reading", "ref": m["code"], "date": bd, "severity": "WARN", "fix": "Electricity → Reading entry"})
    for r in rows(con, "SELECT item_type,item_id,warehouse_id,SUM(qty) q FROM stock_moves WHERE site_id=? GROUP BY 1,2,3 HAVING SUM(qty)<-0.0005", (site_id,)):
        issues.append({"check": "Negative stock", "ref": f"{r['item_type']}#{r['item_id']}", "date": bd, "severity": "ERROR", "fix": "Stocktake"})
    for r in rows(con, "SELECT m.code,m.name,m.reorder_pt FROM materials m WHERE m.active=1 AND m.reorder_pt>0"):
        mid = one(con, "SELECT id FROM materials WHERE code=?", (r["code"],))["id"]
        bal = balance(con, "MAT", mid, site_id=site_id)
        if bal < r["reorder_pt"]:
            issues.append({"check": "Low stock", "ref": r["code"], "date": bd, "severity": "WARN", "fix": f"Balance {bal} below reorder {r['reorder_pt']} → Purchase request"})
    for j in rows(con, "SELECT j.job_no FROM print_jobs j JOIN bundles b ON b.id=j.bundle_id WHERE b.site_id=? AND j.status='FAILED'", (site_id,)):
        issues.append({"check": "Failed print job", "ref": j["job_no"], "date": bd, "severity": "ERROR", "fix": "Weighment → Print queue → Retry"})
    for o in rows(con, "SELECT idem_key FROM outbox WHERE status='FAILED'"):
        issues.append({"check": "Failed message", "ref": o["idem_key"], "date": bd, "severity": "WARN", "fix": "Communications → Delivery logs → Retry"})
    for s in rows(con, "SELECT ref, error FROM sync_jobs WHERE status='ERROR'"):
        issues.append({"check": "Integration error", "ref": s["ref"], "date": bd, "severity": "WARN", "fix": s["error"]})
    for d in rows(con, "SELECT phone, GROUP_CONCAT(code) codes FROM parties WHERE phone!='' GROUP BY phone HAVING COUNT(*)>1"):
        issues.append({"check": "Possible duplicate party", "ref": d["codes"], "date": bd, "severity": "INFO", "fix": "Review duplicates; merge via alias, history kept"})
    sc = scrap_summary(con, site_id)
    if not sc["balanced"]:
        issues.append({"check": "Scrap not reconciled", "ref": "SCRAP", "date": bd, "severity": "ERROR", "fix": "Scrap reconciliation"})
    return issues


# ---------------------------------------------------------------- sales
def create_quote(con, user, p, revise_of=None):
    lines = need(p.get("lines"), "lines", "Add at least one line")
    party, lead = p.get("party_id"), p.get("lead_id")
    if not party and not lead: raise AppError(422, "Choose a customer or lead", "party_id")
    if revise_of:
        old = one(con, "SELECT * FROM quotes WHERE id=?", (revise_of,))
        if old["status"] == "ACCEPTED": raise AppError(409, "Accepted quotes cannot be revised")
        no, ver = old["no"], old["version"] + 1
        con.execute("UPDATE quotes SET status='SUPERSEDED' WHERE id=?", (old["id"],))
        party, lead = party or old["party_id"], lead or old["lead_id"]
    else:
        no, ver = next_no(con, "QT"), 1
    bd = biz_date(con)
    con.execute("INSERT INTO quotes(no,version,party_id,lead_id,status,validity,freight,tax_pct,terms,created_by,created_at) VALUES(?,?,?,?,'DRAFT',?,?,?,?,?,?)",
                (no, ver, party, lead, p.get("validity") or (D(bd) + dt.timedelta(days=15)).isoformat(), float(p.get("freight") or 0),
                 float(p.get("tax_pct") if p.get("tax_pct") is not None else 18), p.get("terms") or "Ex-works Jalgaon. 50% advance. Tax rates illustrative.",
                 user["username"], now()))
    q = one(con, "SELECT * FROM quotes WHERE no=? AND version=?", (no, ver))
    for l in lines:
        pr = one(con, "SELECT * FROM products WHERE id=?", (int(l["product_id"]),))
        cost = std_cost(con, pr["id"], bd)["per_bundle"] if pr["tracking"] == "SERIAL" else None
        con.execute("INSERT INTO quote_lines(quote_id,product_id,qty,unit,price,discount_pct,cost_per_unit) VALUES(?,?,?,?,?,?,?)",
                    (q["id"], pr["id"], pos(l["qty"], "qty"), "BUNDLE" if pr["tracking"] == "SERIAL" else pr["unit"], pos(l["price"], "price"),
                     float(l.get("discount_pct") or 0), cost))
    audit(con, user["username"], "quote.create", f"{no} v{ver}")
    return quote_detail(con, q["id"], True)


def quote_detail(con, qid, show_margin):
    q = one(con, """SELECT q.*, p.name party, l.name lead FROM quotes q LEFT JOIN parties p ON p.id=q.party_id LEFT JOIN leads l ON l.id=q.lead_id WHERE q.id=?""", (qid,))
    if not q: raise AppError(404, "Quote not found")
    q["lines"] = rows(con, "SELECT ql.*, p.sku, p.name FROM quote_lines ql JOIN products p ON p.id=ql.product_id WHERE quote_id=?", (qid,))
    sub = cost = 0
    for l in q["lines"]:
        l["amount"] = money(l["qty"] * l["price"] * (1 - l["discount_pct"] / 100)); sub += l["amount"]
        cost += (l["cost_per_unit"] or 0) * l["qty"]
        if not show_margin: l.pop("cost_per_unit", None)
    q["subtotal"] = money(sub); q["tax"] = money((sub + q["freight"]) * q["tax_pct"] / 100); q["total"] = money(sub + q["freight"] + q["tax"])
    if show_margin: q["margin"] = money(sub - cost); q["margin_pct"] = money((sub - cost) / sub * 100) if sub else 0
    q["versions"] = rows(con, "SELECT id, version, status FROM quotes WHERE no=? ORDER BY version", (q["no"],))
    return q


def send_quote(con, user, qid, channel="WHATSAPP"):
    q = quote_detail(con, qid, False)
    if q["status"] not in ("DRAFT", "SENT"): raise AppError(409, f"Quote is {q['status']}")
    conv = None
    if q["lead_id"]:
        conv = one(con, "SELECT * FROM conversations WHERE lead_id=? ORDER BY id DESC LIMIT 1", (q["lead_id"],))
    if not conv and q["party_id"]:
        conv = one(con, "SELECT * FROM conversations WHERE party_id=? ORDER BY id DESC LIMIT 1", (q["party_id"],))
    if not conv:
        party = one(con, "SELECT * FROM parties WHERE id=?", (q["party_id"],))
        conv = _conversation(con, channel, party["phone"], party["name"], party["id"])
    reply(con, user, conv["id"], f"Please find quotation {q['no']} v{q['version']} — total ₹{q['total']:,.2f}, valid till {q['validity']}.",
          f"{q['no']}-v{q['version']}.pdf", f"quote-{q['no']}-v{q['version']}")
    con.execute("UPDATE quotes SET status='SENT' WHERE id=?", (qid,))
    return quote_detail(con, qid, True)


def accept_quote(con, user, qid):
    q = quote_detail(con, qid, True)
    if q["status"] == "ACCEPTED" or one(con, "SELECT id FROM orders WHERE quote_id=?", (qid,)):
        raise AppError(409, "Quote already accepted into an order")
    if q["status"] not in ("SENT", "DRAFT"): raise AppError(409, f"Quote is {q['status']}")
    party = q["party_id"]
    if not party:   # convert lead to customer
        party = convert_lead(con, user, q["lead_id"])["party_id"]
    con.execute("UPDATE quotes SET status='ACCEPTED', party_id=? WHERE id=?", (party, qid))
    no = next_no(con, "SO")
    con.execute("INSERT INTO orders(no,party_id,site_id,quote_id,status,order_date,created_by) VALUES(?,?,1,?,'OPEN',?,?)", (no, party, qid, biz_date(con), user["username"]))
    oid = one(con, "SELECT id FROM orders WHERE no=?", (no,))["id"]
    for l in q["lines"]:
        con.execute("INSERT INTO order_lines(order_id,product_id,qty,unit,price) VALUES(?,?,?,?,?)", (oid, l["product_id"], l["qty"], l["unit"], l["price"]))
    reserve(con, oid)
    if q["lead_id"]: con.execute("UPDATE leads SET stage='WON' WHERE id=?", (q["lead_id"],))
    audit(con, user["username"], "quote.accept", q["no"], {"order": no})
    return order_detail(con, oid)


def reserve(con, order_id):
    o = one(con, "SELECT * FROM orders WHERE id=?", (order_id,))
    for l in rows(con, "SELECT ol.*, p.tracking FROM order_lines ol JOIN products p ON p.id=ol.product_id WHERE order_id=?", (order_id,)):
        if l["tracking"] != "SERIAL": continue
        avail = con.execute("SELECT COUNT(*) FROM bundles WHERE product_id=? AND site_id=? AND status='AVAILABLE'", (l["product_id"], o["site_id"])).fetchone()[0]
        others = con.execute("""SELECT COALESCE(SUM(ol.reserved),0) FROM order_lines ol JOIN orders o ON o.id=ol.order_id
            WHERE ol.product_id=? AND o.site_id=? AND ol.id!=? AND o.status IN ('OPEN','PARTIAL')""", (l["product_id"], o["site_id"], l["id"])).fetchone()[0]
        openq = l["qty"] - l["dispatched"] - l["cancelled"]
        con.execute("UPDATE order_lines SET reserved=? WHERE id=?", (max(0, min(openq, avail - others)), l["id"]))


def order_detail(con, oid):
    o = one(con, "SELECT o.*, p.name customer FROM orders o JOIN parties p ON p.id=o.party_id WHERE o.id=?", (oid,))
    if not o: raise AppError(404, "Order not found")
    o["lines"] = rows(con, "SELECT ol.*, p.sku, p.name, ol.qty-ol.dispatched-ol.cancelled open_qty FROM order_lines ol JOIN products p ON p.id=ol.product_id WHERE order_id=?", (oid,))
    o["shipments"] = rows(con, "SELECT id, no, status, vehicle, challan FROM shipments WHERE order_id=?", (oid,))
    return o


def cancel_order_qty(con, user, oid, reason):
    o = order_detail(con, oid)
    need(reason, "reason")
    if one(con, "SELECT id FROM shipments WHERE order_id=? AND status='DRAFT'", (oid,)): raise AppError(409, "Cancel or confirm the draft shipment first")
    con.execute("UPDATE order_lines SET cancelled=qty-dispatched, reserved=0 WHERE order_id=?", (oid,))
    con.execute("UPDATE orders SET status=? WHERE id=?", ("COMPLETED" if any(l["dispatched"] for l in o["lines"]) else "CANCELLED", oid))
    audit(con, user["username"], "order.cancel_open", o["no"], {"reason": reason})
    return order_detail(con, oid)


def convert_lead(con, user, lead_id):
    l = one(con, "SELECT * FROM leads WHERE id=?", (lead_id,))
    if l["party_id"]: return {"party_id": l["party_id"]}
    dup = one(con, "SELECT id FROM parties WHERE phone=? AND phone!=''", (l["phone"],))
    if dup:
        pid = dup["id"]
    else:
        code = next_no(con, "CUS")
        con.execute("INSERT INTO parties(code,name,is_customer,is_supplier,contact,phone,city,terms) VALUES(?,?,1,0,?,?,?,'Advance')", (code, l["name"], l["name"], l["phone"], ""))
        pid = one(con, "SELECT id FROM parties WHERE code=?", (code,))["id"]
    con.execute("UPDATE leads SET party_id=?, stage=CASE WHEN stage IN ('NEW','CONTACTED') THEN 'QUALIFIED' ELSE stage END WHERE id=?", (pid, lead_id))
    con.execute("UPDATE conversations SET party_id=? WHERE lead_id=?", (pid, lead_id))
    return {"party_id": pid, "matched_existing": bool(dup)}


# ---------------------------------------------------------------- communications
def _conversation(con, channel, contact, name, party_id=None):
    c = one(con, "SELECT * FROM conversations WHERE channel=? AND contact=? AND status='OPEN'", (channel, contact))
    if c: return c
    con.execute("INSERT INTO conversations(channel,contact,contact_name,party_id,status,unread,updated_at) VALUES(?,?,?,?,'OPEN',0,?)", (channel, contact, name, party_id, now()))
    return one(con, "SELECT * FROM conversations WHERE id=last_insert_rowid()")


def inject_inbound(con, user, p):
    ch = need(p.get("channel"), "channel")
    if ch not in ("WHATSAPP", "EMAIL", "SMS", "WEBCHAT"): raise AppError(422, "Unknown channel", "channel")
    contact, body = need(p.get("contact"), "contact"), need(p.get("body"), "body")
    party = one(con, "SELECT id,name FROM parties WHERE phone=? OR email=?", (contact, contact))
    c = _conversation(con, ch, contact, p.get("name") or (party["name"] if party else contact), party["id"] if party else None)
    con.execute("INSERT INTO messages(conversation_id,direction,body,status,provider_id,actor,ts) VALUES(?,'IN',?,'RECEIVED',?,'simulator',?)",
                (c["id"], body, f"SIM-IN-{c['id']}-{now()}", now()))
    con.execute("UPDATE conversations SET unread=unread+1, updated_at=? WHERE id=?", (now(), c["id"]))
    if body.strip().upper() in ("STOP", "UNSUBSCRIBE"):
        set_consent(con, contact, ch, 0, "inbound STOP")
    elif body.strip().upper() in ("START", "SUBSCRIBE"):
        set_consent(con, contact, ch, 1, "inbound START")
    return conversation(con, c["id"])


def set_consent(con, contact, ch, val, src):
    con.execute("""INSERT INTO consents(contact,channel,marketing,updated_at,source) VALUES(?,?,?,?,?)
        ON CONFLICT(contact,channel) DO UPDATE SET marketing=excluded.marketing, updated_at=excluded.updated_at, source=excluded.source""", (contact, ch, val, now(), src))


def conversation(con, cid):
    c = one(con, "SELECT c.*, p.name party, l.no lead_no FROM conversations c LEFT JOIN parties p ON p.id=c.party_id LEFT JOIN leads l ON l.id=c.lead_id WHERE c.id=?", (cid,))
    if not c: raise AppError(404, "Conversation not found")
    c["messages"] = rows(con, "SELECT * FROM messages WHERE conversation_id=? ORDER BY id", (cid,))
    c["consent"] = one(con, "SELECT * FROM consents WHERE contact=? AND channel=?", (c["contact"], c["channel"]))
    c["quotes"] = rows(con, "SELECT id,no,version,status FROM quotes WHERE (lead_id=? AND ? IS NOT NULL) OR (party_id=? AND ? IS NOT NULL) ORDER BY id",
                       (c["lead_id"], c["lead_id"], c["party_id"], c["party_id"]))
    return c


def reply(con, user, cid, body, attachment=None, idem=None):
    c = conversation(con, cid)
    need(body, "body")
    key = idem or f"reply-{cid}-{len(c['messages'])}"
    ob = enqueue(con, key, c["channel"], c["contact"], body, "TRANSACTIONAL", f"conv:{cid}")
    if not one(con, "SELECT id FROM messages WHERE outbox_id=?", (ob["id"],)):
        con.execute("INSERT INTO messages(conversation_id,direction,body,attachment,status,outbox_id,actor,ts) VALUES(?,'OUT',?,?,'QUEUED',?,?,?)",
                    (cid, body, attachment, ob["id"], user["username"], now()))
    con.execute("UPDATE conversations SET unread=0, updated_at=? WHERE id=?", (now(), cid))
    dispatch_outbox(con)
    return conversation(con, cid)


def conv_action(con, user, cid, p):
    c = conversation(con, cid)
    a = p.get("action")
    if a == "assign": con.execute("UPDATE conversations SET assignee=? WHERE id=?", (need(p.get("assignee"), "assignee"), cid))
    elif a == "note": con.execute("INSERT INTO messages(conversation_id,direction,body,status,actor,ts) VALUES(?,'NOTE',?,'INTERNAL',?,?)", (cid, need(p.get("body"), "body"), user["username"], now()))
    elif a in ("close", "reopen"): con.execute("UPDATE conversations SET status=? WHERE id=?", ("CLOSED" if a == "close" else "OPEN", cid))
    elif a == "read": con.execute("UPDATE conversations SET unread=0 WHERE id=?", (cid,))
    elif a == "lead":
        if c["lead_id"]: raise AppError(409, "Conversation already has a lead")
        no = next_no(con, "LD")
        con.execute("INSERT INTO leads(no,name,phone,source,interest,owner,stage,next_follow,est_value,party_id,conversation_id) VALUES(?,?,?,?,?,?,'NEW',?,?,?,?)",
                    (no, c["contact_name"], c["contact"], c["channel"], p.get("interest") or (c["messages"][0]["body"][:80] if c["messages"] else ""),
                     c["assignee"] or user["username"], (D(biz_date(con)) + dt.timedelta(days=2)).isoformat(), float(p.get("est_value") or 0), c["party_id"], cid))
        con.execute("UPDATE conversations SET lead_id=(SELECT id FROM leads WHERE no=?) WHERE id=?", (no, cid))
    elif a == "optout": set_consent(con, c["contact"], c["channel"], 0, f"agent {user['username']}")
    elif a == "optin": set_consent(con, c["contact"], c["channel"], 1, f"agent {user['username']} (customer confirmed)")
    else: raise AppError(422, "Unknown action")
    return conversation(con, cid)


def run_campaign(con, user, camp_id):
    c = one(con, "SELECT * FROM campaigns WHERE id=?", (camp_id,))
    if c["status"] == "PAUSED": raise AppError(409, "Campaign is paused")
    t = one(con, "SELECT * FROM templates WHERE id=?", (c["template_id"],))
    if t["status"] != "APPROVED": raise AppError(409, "Template is not approved")
    aud = audience(con, c)
    sent = skipped = 0
    for a in aud:
        if not a["consent"]: skipped += 1; continue
        ob = enqueue(con, f"camp-{camp_id}-{a['recipient']}", c["channel"], a["recipient"], t["body"].replace("{{name}}", a["name"]), "MARKETING", f"campaign:{camp_id}")
        sent += ob["status"] != "BLOCKED"
    dispatch_outbox(con)
    con.execute("UPDATE campaigns SET status='SENT', sent=?, skipped=? WHERE id=?", (sent, skipped, camp_id))
    return one(con, "SELECT * FROM campaigns WHERE id=?", (camp_id,))


def audience(con, c):
    if c["test_mode"]:
        return [{"name": "Internal tester", "recipient": "+91-90000-00000", "consent": True}]
    field = "email" if c["channel"] == "EMAIL" else "phone"
    out = []
    for p in rows(con, f"SELECT name, {field} r FROM parties WHERE is_customer=1 AND active=1 AND {field}!=''"):
        out.append({"name": p["name"], "recipient": p["r"], "consent": bool(one(con, "SELECT marketing FROM consents WHERE contact=? AND channel=? AND marketing=1", (p["r"], c["channel"])))})
    return out


def run_automations(con, user):
    """Event-driven follow-ups. Delays are compressed in the demo; dedup by (automation, ref)."""
    out = []
    for a in rows(con, "SELECT * FROM automations WHERE active=1"):
        t = one(con, "SELECT * FROM templates WHERE id=?", (a["template_id"],))
        if a["trigger"] == "quote.sent":
            for q in rows(con, """SELECT q.*, COALESCE(c.contact, p.phone) contact, COALESCE(c.channel,'WHATSAPP') channel, COALESCE(l.name,p.name) name FROM quotes q
                LEFT JOIN leads l ON l.id=q.lead_id LEFT JOIN parties p ON p.id=q.party_id
                LEFT JOIN conversations c ON c.id=(SELECT MAX(id) FROM conversations WHERE (lead_id=q.lead_id AND q.lead_id IS NOT NULL) OR (party_id=q.party_id AND q.party_id IS NOT NULL))
                WHERE q.status='SENT'"""):
                ref = f"{q['no']}-v{q['version']}"
                if one(con, "SELECT id FROM automation_runs WHERE automation_id=? AND ref=?", (a["id"], ref)):
                    continue
                ob = enqueue(con, f"auto-{a['id']}-{ref}", q["channel"], q["contact"], t["body"].replace("{{name}}", q["name"] or ""), "MARKETING", ref)
                con.execute("INSERT INTO automation_runs(automation_id,ref,status,detail,ts) VALUES(?,?,?,?,?)",
                            (a["id"], ref, ob["status"], ob["error"] or "queued", now()))
                out.append({"automation": a["name"], "ref": ref, "status": ob["status"], "detail": ob["error"]})
    dispatch_outbox(con)
    return out


def retry_outbox(con, user, ob_id):
    m = one(con, "SELECT * FROM outbox WHERE id=?", (ob_id,))
    if m["status"] != "FAILED": raise AppError(409, "Only failed messages can be retried")
    con.execute("UPDATE outbox SET status='RETRY' WHERE id=?", (ob_id,))
    dispatch_outbox(con)
    return one(con, "SELECT * FROM outbox WHERE id=?", (ob_id,))


def accounting_sync(con, user):
    integ = one(con, "SELECT * FROM integrations WHERE kind='ACCOUNTING'")
    mapping = json.loads(integ["mapping"] or "{}")
    res = []
    for s in rows(con, """SELECT s.no, p.gstin, p.code FROM shipments s JOIN orders o ON o.id=s.order_id JOIN parties p ON p.id=o.party_id WHERE s.status='CONFIRMED'"""):
        key = f"acct-{s['no']}"
        j = one(con, "SELECT * FROM sync_jobs WHERE idem_key=?", (key,))
        if j and j["status"] == "SYNCED": continue
        ok = bool(s["gstin"]) or s["code"] in mapping.get("tax_exempt_parties", [])
        if not j:
            con.execute("INSERT INTO sync_jobs(integration_id,ref,idem_key,status,ts) VALUES(?,?,?,'PENDING',?)", (integ["id"], s["no"], key, now()))
            j = one(con, "SELECT * FROM sync_jobs WHERE idem_key=?", (key,))
        ext = j["external_id"] or f"ACC-SIM-{j['id']:05d}"
        if ok:
            con.execute("UPDATE sync_jobs SET status='SYNCED', external_id=?, attempts=attempts+1, error=NULL, ts=? WHERE id=?", (ext, now(), j["id"]))
        else:
            con.execute("UPDATE sync_jobs SET status='ERROR', attempts=attempts+1, error=?, ts=? WHERE id=?",
                        (f"Party {s['code']} has no tax ID mapping; add GSTIN or mark tax-exempt in mapping", now(), j["id"]))
        res.append(one(con, "SELECT * FROM sync_jobs WHERE id=?", (j["id"],)))
    return res

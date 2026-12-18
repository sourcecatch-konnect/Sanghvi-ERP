"""HTTP API: authentication, server-side permissions, site isolation, generic lists and actions."""
import json, os, csv, io, re, datetime as dt
from .db import AppError, connect, tx, rows, one, kg, money, audit
from . import services as S, services_bc as B

DEMO_MODE = os.environ.get("SANGHAVI_DEMO_MODE", "1") == "1"

ALL = {"view.ops", "view.station", "view.sales", "view.comms", "view.hr", "view.cost", "wages", "weigh", "simulator", "supervise", "stores", "procure",
       "produce", "dispatch", "costing", "margin", "quotecalc", "maint", "power", "attend", "hr", "sales", "comms", "integ", "masters", "admin"}
ROLES = {
    "admin": ALL,
    "supervisor": {"view.ops", "view.station", "view.sales", "view.hr", "view.cost", "weigh", "supervise", "stores", "produce", "dispatch", "maint", "power", "attend"},
    "helper": {"view.station", "weigh"},
    "stores": {"view.ops", "view.station", "stores", "procure", "produce"},
    "dispatch": {"view.ops", "view.station", "dispatch"},
    "management": {"view.ops", "view.station", "view.sales", "view.comms", "view.hr", "view.cost"},
    "accounts": {"view.ops", "view.station", "view.sales", "view.cost", "costing", "margin", "quotecalc", "integ"},
    "hr": {"view.hr", "wages", "attend", "hr"},
    "sales": {"view.sales", "view.station", "sales", "margin", "quotecalc"},
    "comms": {"view.comms", "view.sales", "comms"},
}


def auth(con, headers):
    h = headers.get("Authorization", "")
    tok = h[7:] if h.startswith("Bearer ") else ""
    u = one(con, "SELECT * FROM users WHERE token=?", (tok,)) if tok else None
    if not u: raise AppError(401, "Sign in required")
    if not DEMO_MODE and tok.startswith("demo-"): raise AppError(401, "Demo credentials are disabled outside demo mode")
    u["perms"] = ROLES[u["role"]]
    u["sites"] = [int(x) for x in u["sites"].split(",")] if u["sites"] else None
    return u


def need_perm(user, *perms):
    if not any(p in user["perms"] for p in perms):
        raise AppError(403, f"Your role ({user['role']}) is not allowed to do this")


# ------------------------------------------------------------ generic list resources
# name: (permission(s), SQL, site column or None, search columns, filter columns)
R = {
    "sites": ("view.ops", "SELECT id,code,name,tz,address,active FROM sites", "id", ["code", "name"], ["active"]),
    "warehouses": ("view.ops", "SELECT w.id,w.code,w.name,w.bin,w.kind,w.restriction,s.code site,w.site_id,w.active FROM warehouses w JOIN sites s ON s.id=w.site_id", "w.site_id", ["w.code", "w.name"], ["w.kind"]),
    "units": ("view.ops", "SELECT code id, code, name, precision, whole FROM units", None, ["code"], []),
    "unit_conversions": ("view.ops", "SELECT * FROM unit_conversions", None, [], []),
    "shifts": ("view.ops", "SELECT code id, * FROM shifts", None, [], []),
    "families": ("view.ops", "SELECT * FROM families", None, ["code", "name"], ["active"]),
    "products": ("view.station", "SELECT p.id,p.sku,p.name,f.code family,p.diameter_mm,p.spacing_cm,p.length_m,p.std_wt,p.pack_wt,p.tracking,p.unit,p.permitted_machines,p.active FROM products p JOIN families f ON f.id=p.family_id", None, ["p.sku", "p.name"], ["p.tracking", "f.code", "p.active"]),
    "materials": ("view.ops", "SELECT id,code,name,category,unit,reorder_pt,active FROM materials", None, ["code", "name"], ["category", "active"]),
    "recipes": ("view.ops", "SELECT r.id,f.code family,r.version,r.effective,r.status,r.approved_by,(SELECT COUNT(*) FROM recipe_lines WHERE recipe_id=r.id) lines FROM recipes r JOIN families f ON f.id=r.family_id", None, ["f.code"], ["r.status", "f.code"]),
    "recipe_lines": ("view.ops", "SELECT rl.id,f.code family,r.version,rl.component,m.code material,rl.basis,rl.qty,rl.unit FROM recipe_lines rl JOIN recipes r ON r.id=rl.recipe_id JOIN families f ON f.id=r.family_id JOIN materials m ON m.id=rl.material_id", None, ["m.code"], ["f.code", "r.version", "rl.component"]),
    "machines": ("view.station", "SELECT m.id,m.code,m.name,s.code site,m.site_id,m.line,m.capacity_kg_day,m.speed_mpm,m.hours_day,m.days_week,m.active FROM machines m JOIN sites s ON s.id=m.site_id", "m.site_id", ["m.code", "m.name"], ["m.active"]),
    "employees": ("view.hr", "SELECT e.id,e.code,e.name,e.designation,s.code site,e.site_id,e.shift,e.pay_basis,e.wage,e.weekly_off,e.active FROM employees e JOIN sites s ON s.id=e.site_id", "e.site_id", ["e.code", "e.name"], ["e.pay_basis", "e.shift", "e.active"]),
    "parties": (("view.sales", "view.ops"), "SELECT id,code,name,is_customer,is_supplier,contact,phone,email,city,terms,gstin,active FROM parties", None, ["code", "name", "phone", "email"], ["is_customer", "is_supplier", "active"]),
    "rates": (("view.cost", "view.ops"), "SELECT id,kind,ref,rate,unit,from_date,to_date,note FROM rates", None, ["ref"], ["kind"]),
    "tariffs": ("view.ops", "SELECT t.*, s.code site FROM tariffs t JOIN sites s ON s.id=t.site_id", "t.site_id", [], []),
    "reasons": ("view.station", "SELECT * FROM reasons", None, ["label"], ["kind", "active"]),
    "aliases": ("view.ops", "SELECT * FROM aliases", None, ["alias"], ["entity"]),
    "users": ("admin", "SELECT id,username,name,role,COALESCE(sites,'ALL') sites FROM users", None, ["username", "name"], ["role"]),
    "devices": ("view.station", "SELECT d.id,d.code,d.name,d.kind,d.protocol,d.status,d.last_seen,m.code machine,d.site_id,CASE d.simulated WHEN 1 THEN 'SIMULATED' ELSE 'LIVE' END mode FROM devices d LEFT JOIN machines m ON m.id=d.machine_id", "d.site_id", ["d.code", "d.name"], ["d.kind", "d.status"]),
    "readings": ("view.station", "SELECT r.capture_id id, r.capture_id, d.code device, r.weight, r.unit, r.stable, r.ts, b.uid used_by, d.site_id FROM readings r JOIN devices d ON d.id=r.device_id LEFT JOIN bundles b ON b.id=r.used_bundle_id", "d.site_id", ["r.capture_id"], ["r.stable"]),
    "bundles": ("view.station", "SELECT b.id,b.uid,p.sku,m.code machine,s.code site,b.site_id,b.prod_date,b.shift,b.serial,b.weight,b.status,w.code location,b.operator,b.source,b.parent_uid FROM bundles b JOIN products p ON p.id=b.product_id JOIN machines m ON m.id=b.machine_id JOIN sites s ON s.id=b.site_id LEFT JOIN warehouses w ON w.id=b.warehouse_id", "b.site_id", ["b.uid", "p.sku"], ["b.status", "p.sku", "m.code", "b.prod_date", "b.shift"]),
    "print_jobs": ("view.station", "SELECT j.id,j.job_no,b.uid,j.kind,j.status,j.attempts,j.reason,j.created_at,b.site_id FROM print_jobs j JOIN bundles b ON b.id=j.bundle_id", "b.site_id", ["j.job_no", "b.uid"], ["j.status", "j.kind"]),
    "exceptions": ("view.station", "SELECT * FROM exceptions", "site_id", ["ref"], ["status", "kind", "biz_date"]),
    "stock_moves": ("view.ops", "SELECT m.id,m.biz_date,s.code site,m.site_id,w.code warehouse,m.item_type,CASE WHEN m.item_type='MAT' THEN (SELECT code FROM materials WHERE id=m.item_id) ELSE (SELECT sku FROM products WHERE id=m.item_id) END item,m.qty,m.unit,m.doc_type,m.doc_no,m.reversal_of,CASE m.estimated WHEN 1 THEN 'ESTIMATED' ELSE '' END estimated,m.note,m.actor FROM stock_moves m JOIN sites s ON s.id=m.site_id JOIN warehouses w ON w.id=m.warehouse_id", "m.site_id", ["m.doc_no", "item"], ["m.doc_type", "m.item_type", "w.code", "m.biz_date"]),
    "transfers": ("view.ops", "SELECT t.id,t.no,(SELECT code FROM warehouses WHERE id=t.from_wh) from_wh,(SELECT code FROM warehouses WHERE id=t.to_wh) to_wh,t.item_type,t.qty,t.status,t.issued_at,t.received_at,t.actor,t.site_id FROM transfers t", "t.site_id", ["t.no"], ["t.status"]),
    "stocktakes": ("view.ops", "SELECT st.id,st.no,w.code warehouse,st.item_type,CASE WHEN st.item_type='MAT' THEN (SELECT code FROM materials WHERE id=st.item_id) ELSE (SELECT sku FROM products WHERE id=st.item_id) END item,st.cutoff,st.book,st.physical,st.diff,st.status,st.reason,st.approved_by,st.site_id FROM stocktakes st JOIN warehouses w ON w.id=st.warehouse_id", "st.site_id", ["st.no"], ["st.status"]),
    "orders": (("view.sales", "view.ops"), "SELECT o.id,o.no,p.name customer,s.code site,o.site_id,o.status,o.order_date,(SELECT SUM(qty) FROM order_lines WHERE order_id=o.id) qty,(SELECT SUM(dispatched) FROM order_lines WHERE order_id=o.id) dispatched,(SELECT SUM(reserved) FROM order_lines WHERE order_id=o.id) reserved FROM orders o JOIN parties p ON p.id=o.party_id JOIN sites s ON s.id=o.site_id", "o.site_id", ["o.no", "p.name"], ["o.status"]),
    "shipments": (("view.ops", "view.sales"), "SELECT sh.id,sh.no,o.no order_no,p.name customer,sh.vehicle,sh.challan,sh.status,sh.created_at,sh.confirmed_at,(SELECT COUNT(*) FROM shipment_lines WHERE shipment_id=sh.id AND removed=0) bundles,sh.site_id FROM shipments sh JOIN orders o ON o.id=sh.order_id JOIN parties p ON p.id=o.party_id", "sh.site_id", ["sh.no", "o.no", "sh.vehicle"], ["sh.status"]),
    "returns": ("view.ops", "SELECT r.id,r.no,b.uid,r.reason,r.status,r.outcome,r.inspected_by,r.ts,b.site_id FROM returns r JOIN bundles b ON b.id=r.bundle_id", "b.site_id", ["r.no", "b.uid"], ["r.status"]),
    "purchase_requests": ("view.ops", "SELECT pr.id,pr.no,m.code material,pr.qty,pr.needed_by,pr.status,pr.requested_by,pr.site_id FROM purchase_requests pr JOIN materials m ON m.id=pr.material_id", "pr.site_id", ["pr.no"], ["pr.status"]),
    "purchase_orders": ("view.ops", "SELECT po.id,po.no,p.name supplier,po.po_date,po.status,(SELECT ROUND(SUM(qty*rate),2) FROM po_lines WHERE po_id=po.id) value,(SELECT ROUND(SUM(qty-received-rejected),3) FROM po_lines WHERE po_id=po.id) pending_qty,po.site_id FROM purchase_orders po JOIN parties p ON p.id=po.supplier_id", "po.site_id", ["po.no", "p.name"], ["po.status"]),
    "grns": ("view.ops", "SELECT gl.id,g.no,po.no po,p.name supplier,g.challan,g.grn_date,gl.lot,m.code material,gl.accepted,gl.rejected,gl.rate,g.site_id FROM grn_lines gl JOIN grns g ON g.id=gl.grn_id JOIN purchase_orders po ON po.id=g.po_id JOIN parties p ON p.id=g.supplier_id JOIN materials m ON m.id=gl.material_id", "g.site_id", ["g.no", "gl.lot", "g.challan"], ["m.code"]),
    "supplier_returns": ("view.ops", "SELECT * FROM supplier_returns", None, ["no"], ["status"]),
    "batches": ("view.ops", "SELECT b.id,b.no,b.biz_date,b.shift,m.code machine,p.sku,b.target_kg,b.status,(SELECT COUNT(*) FROM bundles WHERE batch_id=b.id) bundles,(SELECT ROUND(SUM(weight),3) FROM bundles WHERE batch_id=b.id) bundle_kg,b.good_qty,b.reject_kg,b.operator,b.site_id FROM batches b JOIN machines m ON m.id=b.machine_id JOIN products p ON p.id=b.product_id", "b.site_id", ["b.no", "p.sku"], ["b.status", "m.code", "b.biz_date"]),
    "material_txns": ("view.ops", "SELECT t.id,t.no,t.kind,t.biz_date,b.no batch,mc.code machine,m.code material,t.qty,t.unit,t.actor,t.site_id FROM material_txns t JOIN materials m ON m.id=t.material_id LEFT JOIN batches b ON b.id=t.batch_id LEFT JOIN machines mc ON mc.id=t.machine_id", "t.site_id", ["t.no", "b.no"], ["t.kind", "m.code", "t.biz_date"]),
    "coating_mix": ("view.ops", "SELECT c.id,b.no batch,c.biz_date,c.hdpe,c.lldpe,c.other,c.total,b.site_id FROM coating_mix c JOIN batches b ON b.id=c.batch_id", "b.site_id", ["b.no"], []),
    "scrap": ("view.ops", "SELECT sc.id,sc.no,sc.biz_date,sc.kind,b.no batch,m.code machine,sc.shift,sc.reason,sc.kg,sc.disposition,sc.slip,sc.recipient,sc.vehicle,sc.yield_kg,sc.loss_kg,sc.site_id FROM scrap sc LEFT JOIN batches b ON b.id=sc.batch_id LEFT JOIN machines m ON m.id=sc.machine_id", "sc.site_id", ["sc.no", "sc.slip"], ["sc.kind"]),
    "conversions": ("view.ops", "SELECT c.*, p.sku target FROM conversions c JOIN products p ON p.id=c.target_product_id", "c.site_id", ["c.no", "c.source_uids"], []),
    "cost_runs": ("view.cost", "SELECT id,no,kind,period,status,created_at,approved_by,site_id FROM cost_runs", "site_id", ["no"], ["status"]),
    "downtime": ("view.ops", "SELECT d.id,m.code machine,d.biz_date,d.shift,d.minutes,d.reason,w.no wo,m.site_id FROM downtime d JOIN machines m ON m.id=d.machine_id LEFT JOIN work_orders w ON w.id=d.wo_id", "m.site_id", ["d.reason"], ["m.code"]),
    "work_orders": ("view.ops", "SELECT w.id,w.no,m.code machine,w.kind,w.description,w.technician,w.status,w.due_date,w.done_date,w.parts_cost,w.labour_cost,w.downtime_min,CASE WHEN w.status!='DONE' AND w.due_date<(SELECT v FROM meta WHERE k='biz_date') THEN 'OVERDUE' ELSE '' END overdue,m.site_id FROM work_orders w JOIN machines m ON m.id=w.machine_id", "m.site_id", ["w.no", "w.description"], ["w.status", "w.kind"]),
    "pm_schedule": ("view.ops", "SELECT p.id,m.code machine,p.task,p.every_days,p.last_done,p.next_due,CASE WHEN p.next_due<(SELECT v FROM meta WHERE k='biz_date') THEN 'OVERDUE' ELSE 'OK' END state,m.site_id FROM pm_schedule p JOIN machines m ON m.id=p.machine_id", "m.site_id", ["p.task"], []),
    "meters": ("view.ops", "SELECT m.id,m.code,m.name,s.code site,m.multiplier,m.site_id FROM meters m JOIN sites s ON s.id=m.site_id", "m.site_id", ["m.code"], []),
    "meter_readings": ("view.ops", "SELECT r.id,mt.code meter,r.biz_date,r.shift,r.kind,r.kwh,r.kvah,r.pf,r.actor,mt.site_id FROM meter_readings r JOIN meters mt ON mt.id=r.meter_id", "mt.site_id", ["mt.code"], ["mt.code", "r.biz_date", "r.kind"]),
    "bills": ("view.ops", "SELECT b.*, s.code site FROM bills b JOIN sites s ON s.id=b.site_id", "b.site_id", ["b.month"], []),
    "attendance": ("view.hr", "SELECT a.id,e.code,e.name,a.biz_date,a.shift,a.status,a.ot_hours,a.actor,e.site_id FROM attendance a JOIN employees e ON e.id=a.employee_id", "e.site_id", ["e.code", "e.name"], ["a.biz_date", "a.status", "a.shift"]),
    "pay_periods": ("view.hr", "SELECT * FROM pay_periods", None, [], ["kind", "status"]),
    "pay_adjustments": ("wages", "SELECT a.id,e.code,e.name,a.kind,a.amount,a.reason,a.actor,p.start||'..'||p.end period FROM pay_adjustments a JOIN employees e ON e.id=a.employee_id JOIN pay_periods p ON p.id=a.period_id", None, ["e.name"], ["a.kind"]),
    "leads": ("view.sales", "SELECT id,no,name,phone,source,interest,owner,stage,next_follow,est_value,party_id FROM leads", None, ["no", "name", "phone"], ["stage", "source", "owner"]),
    "activities": ("view.sales", "SELECT * FROM activities", None, ["note"], ["kind", "done"]),
    "quotes": ("view.sales", "SELECT q.id,q.no,q.version,COALESCE(p.name,l.name) customer,q.status,q.validity,q.created_at,(SELECT ROUND(SUM(qty*price*(1-discount_pct/100)),2) FROM quote_lines WHERE quote_id=q.id) subtotal FROM quotes q LEFT JOIN parties p ON p.id=q.party_id LEFT JOIN leads l ON l.id=q.lead_id", None, ["q.no", "customer"], ["q.status"]),
    "conversations": ("view.comms", "SELECT c.id,c.channel,c.contact,c.contact_name,p.name party,c.assignee,c.status,c.unread,c.updated_at FROM conversations c LEFT JOIN parties p ON p.id=c.party_id", None, ["c.contact", "c.contact_name"], ["c.channel", "c.status", "c.assignee"]),
    "consents": ("view.comms", "SELECT * FROM consents", None, ["contact"], ["channel", "marketing"]),
    "templates": ("view.comms", "SELECT * FROM templates", None, ["name"], ["status", "channel"]),
    "campaigns": ("view.comms", "SELECT * FROM campaigns", None, ["name"], ["status"]),
    "automations": ("view.comms", "SELECT a.*, t.name template FROM automations a LEFT JOIN templates t ON t.id=a.template_id", None, ["a.name"], []),
    "automation_runs": ("view.comms", "SELECT r.*, a.name automation FROM automation_runs r JOIN automations a ON a.id=r.automation_id", None, ["r.ref"], ["r.status"]),
    "outbox": (("view.comms", "view.sales"), "SELECT id,idem_key,channel,recipient,category,status,provider_id,attempts,error,ref,ts FROM outbox", None, ["recipient", "idem_key"], ["status", "channel", "category"]),
    "channel_connections": ("view.comms", "SELECT * FROM channel_connections", None, [], []),
    "integrations": (("integ", "view.cost"), "SELECT * FROM integrations", None, [], []),
    "sync_jobs": (("integ", "view.cost"), "SELECT * FROM sync_jobs", None, ["ref"], ["status"]),
    "audit": ("admin", "SELECT * FROM audit", None, ["username", "action", "ref"], ["action", "username"]),
}
HIDE = {"employees": {"wage": "wages"}}


def list_resource(con, user, name, q):
    if name not in R: raise AppError(404, "Unknown list")
    perm, sql, site_col, search, filters = R[name]
    need_perm(user, *(perm if isinstance(perm, tuple) else (perm,)))
    where, a = [], []
    if site_col and user["sites"] is not None:
        where.append(f"{site_col} IN ({','.join('?' * len(user['sites']))})"); a += user["sites"]
    if site_col and q.get("site"):
        where.append(f"{site_col}=?"); a.append(int(q["site"]))
    if q.get("q") and search:
        where.append("(" + " OR ".join(f"{c} LIKE ?" for c in search) + ")"); a += [f"%{q['q']}%"] * len(search)
    for f in filters:
        key = f.split(".")[-1]
        if q.get(key) not in (None, ""):
            where.append(f"{f}=?"); a.append(q[key])
    full = f"SELECT * FROM ({sql}{' WHERE ' + ' AND '.join(where) if where else ''})"
    total = con.execute(f"SELECT COUNT(*) FROM ({full})", a).fetchone()[0]
    size = min(int(q.get("size") or 25), 5000)
    page = max(int(q.get("page") or 1), 1)
    data = rows(con, f"{full} ORDER BY id DESC LIMIT ? OFFSET ?", a + [size, (page - 1) * size])
    for col, p in HIDE.get(name, {}).items():
        if p not in user["perms"]:
            for r in data: r[col] = "•••"
    return {"rows": data, "total": total, "page": page, "size": size, "filters": [f.split(".")[-1] for f in filters]}


# ------------------------------------------------------------ master create/edit/import
MASTER_FIELDS = {
    "products": {"sku": True, "name": True, "family_id": True, "diameter_mm": False, "spacing_cm": False, "length_m": False, "std_wt": True, "pack_wt": False, "tracking": True, "unit": True, "permitted_machines": False},
    "materials": {"code": True, "name": True, "category": True, "unit": True, "reorder_pt": False},
    "machines": {"site_id": True, "code": True, "name": True, "line": False, "capacity_kg_day": True, "speed_mpm": False, "hours_day": False, "days_week": True},
    "employees": {"code": True, "name": True, "designation": True, "site_id": True, "shift": True, "pay_basis": True, "wage": True, "weekly_off": False},
    "parties": {"code": True, "name": True, "is_customer": False, "is_supplier": False, "contact": False, "phone": False, "email": False, "city": False, "terms": False, "gstin": False},
    "warehouses": {"site_id": True, "code": True, "name": True, "bin": False, "kind": True, "restriction": False},
    "sites": {"code": True, "name": True, "tz": True, "address": False},
    "families": {"code": True, "name": True, "dripper_type": False, "drippers_per_kg": False, "pack_cost": False},
    "rates": {"kind": True, "ref": True, "rate": True, "unit": False, "from_date": True, "to_date": False, "note": False},
    "reasons": {"kind": True, "code": True, "label": True},
    "tariffs": {"site_id": True, "from_date": True, "energy_rate": True, "fixed_monthly": True, "pf_incentive_pct": False, "note": False},
    "meters": {"site_id": True, "code": True, "name": True, "multiplier": False},
    "pm_schedule": {"machine_id": True, "task": True, "every_days": True, "last_done": True, "next_due": True},
}
MASTER_PERM = {"employees": ("hr", "masters"), "parties": ("sales", "masters"), "rates": ("costing", "masters"), "tariffs": ("power", "masters"),
               "meters": ("power", "masters"), "pm_schedule": ("maint", "masters")}


def save_master(con, user, table, body):
    if table not in MASTER_FIELDS: raise AppError(404, "Not an editable master")
    need_perm(user, *MASTER_PERM.get(table, ("masters",)))
    f = MASTER_FIELDS[table]
    rid = body.get("id")
    data = {}
    for k, req in f.items():
        v = body.get(k)
        if req and v in (None, "") and not rid: raise AppError(422, f"{k} is required", k)
        if v not in (None, ""): data[k] = v
    if table == "products" and data.get("tracking") not in (None, "SERIAL", "QTY"): raise AppError(422, "tracking must be SERIAL or QTY", "tracking")
    if table == "parties" and data.get("phone"):
        dup = one(con, "SELECT code FROM parties WHERE phone=? AND id!=?", (data["phone"], rid or 0))
        if dup and not body.get("confirm_duplicate"): raise AppError(409, f"Possible duplicate of {dup['code']} (same phone). Tick 'create anyway' to continue.", "phone")
    if "employees" == table and "wages" not in user["perms"]: data.pop("wage", None)
    try:
        if rid:
            old = one(con, f"SELECT * FROM {table} WHERE id=?", (rid,))
            if not old: raise AppError(404, "Record not found")
            if data: con.execute(f"UPDATE {table} SET {','.join(k + '=?' for k in data)} WHERE id=?", (*data.values(), rid))
            if "name" in data and old.get("name") and old["name"] != data["name"]:
                con.execute("INSERT INTO aliases(entity,entity_id,alias,note) VALUES(?,?,?,?)", (table, rid, old["name"], "Previous name (rename keeps ID)"))
        else:
            rid = con.execute(f"INSERT INTO {table}({','.join(data)}) VALUES({','.join('?' * len(data))})", tuple(data.values())).lastrowid
    except Exception as e:
        if isinstance(e, AppError): raise
        raise AppError(409, f"Could not save: {e}")
    audit(con, user["username"], f"{table}.save", f"{table}:{rid}", data)
    return one(con, f"SELECT * FROM {table} WHERE id=?", (rid,))


def set_active(con, user, table, rid, active):
    if table not in MASTER_FIELDS and table != "sites": raise AppError(404, "Not a master")
    need_perm(user, *MASTER_PERM.get(table, ("masters",)))
    con.execute(f"UPDATE {table} SET active=? WHERE id=?", (1 if active else 0, rid))
    audit(con, user["username"], f"{table}.{'activate' if active else 'deactivate'}", f"{table}:{rid}")
    return {"ok": True}


def import_master(con, user, table, text, commit):
    if table not in MASTER_FIELDS: raise AppError(404, "Not importable")
    need_perm(user, *MASTER_PERM.get(table, ("masters",)))
    rdr = list(csv.DictReader(io.StringIO(text.strip())))
    key = next(iter(MASTER_FIELDS[table]))
    out = []
    for i, r in enumerate(rdr, 1):
        errs = [k for k, req in MASTER_FIELDS[table].items() if req and not r.get(k)]
        dup = one(con, f"SELECT id FROM {table} WHERE {key}=?", (r.get(key),)) if r.get(key) else None
        seen = sum(1 for x in rdr[:i - 1] if x.get(key) == r.get(key))
        out.append({"row": i, key: r.get(key), "status": "ERROR: missing " + ",".join(errs) if errs else ("DUPLICATE" if dup or seen else "OK")})
    if commit:
        if any(o["status"] != "OK" for o in out): raise AppError(422, "Fix errors and duplicates before importing")
        for r in rdr: save_master(con, user, table, r)
    return {"preview": out, "committed": bool(commit)}


# ------------------------------------------------------------ dashboard
def dashboard(con, user, site_id, bd, shift=None):
    S.check_site(user, site_id)
    rep = S.shift_report(con, site_id, bd, shift)
    month0 = bd[:8] + "01"
    a7 = (dt.date.fromisoformat(bd) - dt.timedelta(days=6)).isoformat()
    perf = B.machine_perf(con, site_id, a7, bd)["machines"]
    disp = one(con, "SELECT COUNT(*) n, COALESCE(SUM((SELECT COUNT(*) FROM shipment_lines WHERE shipment_id=s.id AND removed=0)),0) b FROM shipments s WHERE site_id=? AND status='CONFIRMED' AND substr(confirmed_at,1,10)<=? AND substr(confirmed_at,1,10)>=?",
              (site_id, bd, a7))
    stock = rows(con, "SELECT w.code location, COUNT(b.id) bundles, ROUND(SUM(b.weight),1) kg FROM bundles b JOIN warehouses w ON w.id=b.warehouse_id WHERE b.site_id=? AND b.status IN ('AVAILABLE','HOLD','LOADED','RETURNED_PENDING') GROUP BY w.code", (site_id,))
    legacy = S.balance(con, "LEGACY", 0, site_id=site_id) if False else con.execute("SELECT COALESCE(SUM(qty),0) FROM stock_moves WHERE site_id=? AND item_type='LEGACY'", (site_id,)).fetchone()[0]
    health = B.data_health(con, site_id, bd)
    energy = B.energy_between(con, site_id, bd, bd)
    present = con.execute("SELECT COUNT(*) FROM attendance a JOIN employees e ON e.id=a.employee_id WHERE e.site_id=? AND a.biz_date=? AND a.status IN ('P','H')", (site_id, bd)).fetchone()[0]
    prod_kg_mtd = con.execute("SELECT COALESCE(SUM(weight),0) FROM bundles WHERE site_id=? AND prod_date BETWEEN ? AND ? AND source='WEIGHMENT'", (site_id, month0, bd)).fetchone()[0]
    main = one(con, "SELECT p.id FROM bundles b JOIN products p ON p.id=b.product_id WHERE b.site_id=? AND b.source='WEIGHMENT' GROUP BY p.id ORDER BY COUNT(*) DESC LIMIT 1", (site_id,))
    cost = B.cost_compare(con, main["id"], site_id, a7, bd) if main and "view.cost" in user["perms"] else None
    out = {"site_id": site_id, "biz_date": bd, "shift": shift, "refreshed_at": S.now(), "production": rep["totals"], "by_machine": rep["machines"],
           "dispatch_7d": disp, "stock_by_location": stock, "legacy_estimated_kg": kg(legacy),
           "raw_material_alerts": [h for h in health if h["check"] == "Low stock"], "machine_utilisation_7d": perf,
           "electricity_today_kwh": energy["kwh"], "people_present": present, "data_health": {"count": len(health), "errors": sum(1 for h in health if h["severity"] == "ERROR")},
           "production_kg_mtd": kg(prod_kg_mtd), "open_exceptions": len(rep["open_exceptions"])}
    if cost:
        out["cost"] = {"product": cost["standard"]["product"], "standard_per_kg": cost["standard"]["per_kg"], "actual_per_kg": cost["actual"]["per_kg"],
                       "variance_pct": cost["variance_pct"], "incomplete": cost["actual"]["incomplete"]}
    if "view.hr" in user["perms"]:
        wk = one(con, "SELECT id FROM pay_periods WHERE kind='WEEKLY' AND start<=? AND end>=?", (bd, bd))
        if wk: out["labour_week"] = B.payroll(con, wk["id"], "wages" in user["perms"], [site_id])["totals"]
    return out


# ------------------------------------------------------------ action registry
def _site_q(user, q):
    s = int(q.get("site") or (user["sites"][0] if user["sites"] else 1))
    S.check_site(user, s)
    return s


def biz(con, q):
    return q.get("date") or S.biz_date(con)


GET = {
    "me": (None, lambda c, u, q: {k: u[k] for k in ("username", "name", "role", "sites")} | {"perms": sorted(u["perms"]), "biz_date": S.biz_date(c), "demo_mode": DEMO_MODE}),
    "boot": (None, lambda c, u, q: boot(c, u)),
    "dashboard": (("view.ops", "view.station", "view.hr", "view.sales"), lambda c, u, q: dashboard(c, u, _site_q(u, q), biz(c, q), q.get("shift"))),
    "bundle": ("view.station", lambda c, u, q: bundle_detail(c, u, q["uid"])),
    "shift_report": ("view.station", lambda c, u, q: S.shift_report(c, _site_q(u, q), biz(c, q), q.get("shift"))),
    "inventory": ("view.ops", lambda c, u, q: S.inventory_summary(c, _site_q(u, q))),
    "shipment": (("dispatch", "view.ops"), lambda c, u, q: S.shipment_detail(c, u, int(q["id"]))),
    "order": (("view.sales", "view.ops"), lambda c, u, q: B.order_detail(c, int(q["id"]))),
    "pick_list": (("dispatch", "view.ops"), lambda c, u, q: pick_list(c, u, int(q["id"]))),
    "po": ("view.ops", lambda c, u, q: B.po_detail(c, int(q["id"]))),
    "batch": ("view.ops", lambda c, u, q: B.batch_detail(c, int(q["id"]))),
    "std_cost": ("view.cost", lambda c, u, q: B.std_cost(c, int(q["product_id"]), biz(c, q), None, _site_q(u, q), int(q["recipe_id"]) if q.get("recipe_id") else None)),
    "cost_compare": ("view.cost", lambda c, u, q: B.cost_compare(c, int(q["product_id"]), _site_q(u, q), q["from"], q["to"])),
    "cost_ytd": ("view.cost", lambda c, u, q: cost_ytd(c, u, q)),
    "cost_run": ("view.cost", lambda c, u, q: json.loads(one(c, "SELECT snapshot FROM cost_runs WHERE id=?", (int(q["id"]),))["snapshot"])),
    "machine_perf": ("view.ops", lambda c, u, q: B.machine_perf(c, _site_q(u, q), q.get("from") or biz(c, q), q.get("to") or biz(c, q))),
    "meter_log": ("view.ops", lambda c, u, q: B.meter_log(c, int(q["id"]))),
    "energy": ("view.ops", lambda c, u, q: B.energy_between(c, _site_q(u, q), q.get("from") or biz(c, q), q.get("to") or biz(c, q))),
    "reconcile": ("view.ops", lambda c, u, q: B.reconcile_bill(c, _site_q(u, q), q["month"])),
    "payroll": ("view.hr", lambda c, u, q: B.payroll(c, int(q["id"]), "wages" in u["perms"], u["sites"])),
    "health": (("view.ops", "view.hr"), lambda c, u, q: B.data_health(c, _site_q(u, q), biz(c, q))),
    "scrap_summary": ("view.ops", lambda c, u, q: B.scrap_summary(c, _site_q(u, q))),
    "quote": ("view.sales", lambda c, u, q: B.quote_detail(c, int(q["id"]), "margin" in u["perms"])),
    "conversation": ("view.comms", lambda c, u, q: B.conversation(c, int(q["id"]))),
    "audience": ("view.comms", lambda c, u, q: B.audience(c, one(c, "SELECT * FROM campaigns WHERE id=?", (int(q["id"]),)))),
    "ledger": ("view.ops", lambda c, u, q: {"balance": S.balance(c, q.get("item_type", "MAT"), int(q["item_id"]), int(q["warehouse_id"]) if q.get("warehouse_id") else None, _site_q(u, q))}),
    "recipe": ("view.ops", lambda c, u, q: {"recipe": one(c, "SELECT * FROM recipes WHERE id=?", (int(q["id"]),)), "lines": rows(c, "SELECT rl.*, m.code FROM recipe_lines rl JOIN materials m ON m.id=rl.material_id WHERE recipe_id=?", (int(q["id"]),))}),
    "bom_simulate": ("view.ops", lambda c, u, q: B.standard_usage(c, int(q["recipe_id"]), float(q["kg"]), int(q.get("bundles") or 0))),
    "activity": ("view.ops", lambda c, u, q: rows(c, "SELECT * FROM audit WHERE ref=? OR ref LIKE ? ORDER BY id DESC LIMIT 50", (q["ref"], q["ref"] + ":%"))),
    "station": ("view.station", lambda c, u, q: station(c, u, q)),
}


def boot(con, u):
    sites = rows(con, "SELECT id,code,name FROM sites WHERE active=1")
    if u["sites"] is not None: sites = [s for s in sites if s["id"] in u["sites"]]
    out = {"sites": sites, "shifts": rows(con, "SELECT code,name FROM shifts"),
           "products": rows(con, "SELECT id,sku,name,tracking,family_id,std_wt,permitted_machines FROM products WHERE active=1"),
           "machines": [m for m in rows(con, "SELECT id,code,name,site_id FROM machines WHERE active=1") if u["sites"] is None or m["site_id"] in u["sites"]],
           "reasons": rows(con, "SELECT kind,label FROM reasons WHERE active=1"), "families": rows(con, "SELECT id,code,name FROM families")}
    if u["perms"] & {"view.ops", "view.sales", "view.comms", "view.hr", "view.cost"}:
        out.update({"materials": rows(con, "SELECT id,code,name,unit FROM materials WHERE active=1"),
                    "warehouses": rows(con, "SELECT id,code,site_id,kind FROM warehouses WHERE active=1"),
                    "parties": rows(con, "SELECT id,code,name,is_customer,is_supplier FROM parties WHERE active=1"),
                    "employees": rows(con, "SELECT id,code,name,site_id,pay_basis FROM employees WHERE active=1"),
                    "meters": rows(con, "SELECT id,code,site_id FROM meters"), "users": rows(con, "SELECT username,name,role FROM users")})
    return out


def station(con, u, q):
    m = int(q["machine_id"])
    mach = one(con, "SELECT * FROM machines WHERE id=?", (m,))
    S.check_site(u, mach["site_id"])
    sc = one(con, "SELECT d.*, s.mode, s.weight, s.printer_fail FROM devices d JOIN sim_state s ON s.device_id=d.id WHERE d.machine_id=? AND d.kind='SCALE'", (m,))
    pr = one(con, "SELECT * FROM devices WHERE machine_id=? AND kind='PRINTER'", (m,))
    jobs = rows(con, "SELECT j.*, b.uid FROM print_jobs j JOIN bundles b ON b.id=j.bundle_id WHERE b.machine_id=? ORDER BY j.id DESC LIMIT 8", (m,))
    mine = rows(con, "SELECT uid, status, prod_date, shift FROM bundles WHERE machine_id=? ORDER BY id DESC LIMIT 8", (m,))
    if "simulator" not in u["perms"] and sc: sc.pop("weight", None)
    return {"scale": sc, "printer": pr, "jobs": jobs, "recent": mine}


def bundle_detail(con, u, uid):
    b = S.get_bundle(con, uid, u)
    out = one(con, """SELECT b.*, p.sku, p.name product, p.std_wt, p.diameter_mm, p.spacing_cm, p.length_m, m.code machine, w.code location, d.code device, sh.no shipment
        FROM bundles b JOIN products p ON p.id=b.product_id JOIN machines m ON m.id=b.machine_id LEFT JOIN warehouses w ON w.id=b.warehouse_id
        LEFT JOIN devices d ON d.id=b.device_id LEFT JOIN shipments sh ON sh.id=b.shipment_id WHERE b.id=?""", (b["id"],))
    out["events"] = rows(con, "SELECT * FROM bundle_events WHERE bundle_id=? ORDER BY id", (b["id"],))
    out["print_jobs"] = rows(con, "SELECT * FROM print_jobs WHERE bundle_id=? ORDER BY id", (b["id"],))
    out["label"] = S.label_payload(con, b)
    out["children"] = rows(con, "SELECT uid,status FROM bundles WHERE parent_uid LIKE ?", (f"%{b['uid']}%",))
    out["valid_next"] = sorted(S.VALID.get(b["status"], []) - {"LOADED", "DISPATCHED", "CONVERTED", "AVAILABLE" if b["status"] == "PENDING_LABEL" else ""})
    return out


def pick_list(con, u, sid):
    s = S.shipment_detail(con, u, sid)
    out = []
    for l in rows(con, "SELECT ol.product_id, p.sku, ol.qty-ol.dispatched-ol.cancelled open_qty FROM order_lines ol JOIN products p ON p.id=ol.product_id WHERE order_id=?", (s["order_id"],)):
        sug = rows(con, "SELECT uid, prod_date, weight FROM bundles WHERE product_id=? AND site_id=? AND status='AVAILABLE' ORDER BY prod_date, serial LIMIT ?", (l["product_id"], s["site_id"], max(int(l["open_qty"]), 0)))
        out.append({"sku": l["sku"], "open_qty": l["open_qty"], "oldest_first": sug, "available": con.execute("SELECT COUNT(*) FROM bundles WHERE product_id=? AND site_id=? AND status='AVAILABLE'", (l["product_id"], s["site_id"])).fetchone()[0]})
    return out


def cost_ytd(con, u, q):
    site = _site_q(u, q); bd = biz(con, q)
    out = []
    for p in rows(con, "SELECT DISTINCT p.id, p.sku FROM bundles b JOIN products p ON p.id=b.product_id WHERE b.site_id=? AND b.source='WEIGHMENT'", (site,)):
        c = B.cost_compare(con, p["id"], site, "2026-04-01", bd)
        out.append({"sku": p["sku"], "good_kg": c["actual"]["good_kg"], "standard_per_kg": c["standard"]["per_kg"], "actual_per_kg": c["actual"]["per_kg"],
                    "variance_pct": c["variance_pct"], "incomplete": ", ".join(c["actual"]["incomplete"])})
    return out


def P(*perms):
    return perms


POST = {
    "station/read": (P("weigh"), lambda c, u, b: _read(c, u, b)),
    "station/bundle": (P("weigh"), lambda c, u, b: S.create_bundle(c, u, b)),
    "sim/set": (P("simulator"), lambda c, u, b: S.sim_set(c, u, int(b["device_id"]), b.get("mode"), b.get("weight"), b.get("printer_fail"))),
    "print/retry": (P("weigh", "supervise"), lambda c, u, b: S.retry_print(c, u, int(b["job_id"]))),
    "bundle/reprint": (P("weigh", "supervise"), lambda c, u, b: S.reprint(c, u, b.get("uid"), b.get("reason"))),
    "bundle/status": (P("supervise"), lambda c, u, b: S.change_status(c, u, b.get("uid"), b.get("to"), b.get("reason"))),
    "exception/resolve": (P("supervise"), lambda c, u, b: S.resolve_exception(c, u, int(b["id"]), b.get("resolution"))),
    "shift/close": (P("supervise"), lambda c, u, b: S.close_shift(c, u, int(b["site_id"]), b.get("biz_date") or S.biz_date(c), b["shift"])),
    "shift/reopen": (P("supervise"), lambda c, u, b: S.reopen_shift(c, u, int(b["site_id"]), b.get("biz_date") or S.biz_date(c), b["shift"], b.get("reason"))),
    "inv/transfer": (P("stores"), lambda c, u, b: S.transfer(c, u, b)),
    "inv/stocktake": (P("stores", "supervise"), lambda c, u, b: S.stocktake_count(c, u, b)),
    "inv/stocktake-approve": (P("supervise"), lambda c, u, b: S.stocktake_approve(c, u, int(b["id"]), b.get("reason"))),
    "inv/adjust": (P("supervise"), lambda c, u, b: S.adjust(c, u, b)),
    "inv/reverse": (P("supervise"), lambda c, u, b: S.reverse_move(c, u, int(b["id"]), b.get("reason"))),
    "ship/create": (P("dispatch"), lambda c, u, b: S.create_shipment(c, u, b)),
    "ship/scan": (P("dispatch"), lambda c, u, b: S.scan(c, u, int(b["shipment_id"]), b.get("uid") or "")),
    "ship/remove": (P("dispatch"), lambda c, u, b: S.remove_scan(c, u, int(b["shipment_id"]), b["uid"])),
    "ship/confirm": (P("dispatch"), lambda c, u, b: S.confirm_shipment(c, u, int(b["shipment_id"]))),
    "ship/cancel": (P("dispatch"), lambda c, u, b: S.cancel_shipment(c, u, int(b["shipment_id"]), b.get("reason"))),
    "return/create": (P("dispatch", "supervise"), lambda c, u, b: S.create_return(c, u, b.get("uid"), b.get("reason"))),
    "return/inspect": (P("supervise", "stores"), lambda c, u, b: S.inspect_return(c, u, int(b["id"]), b.get("outcome"), b.get("note"))),
    "pr/create": (P("procure", "stores"), lambda c, u, b: _pr(c, u, b)),
    "pr/approve": (P("supervise", "admin"), lambda c, u, b: _simple(c, u, "UPDATE purchase_requests SET status='APPROVED' WHERE id=? AND status='PENDING_APPROVAL'", b["id"], "pr.approve")),
    "po/create": (P("procure"), lambda c, u, b: B.create_po(c, u, b)),
    "po/approve": (P("supervise", "admin"), lambda c, u, b: _simple(c, u, "UPDATE purchase_orders SET approved_by='" + u["username"] + "' WHERE id=?", b["id"], "po.approve")),
    "grn/post": (P("procure", "stores"), lambda c, u, b: B.receive_grn(c, u, b)),
    "supplier-return/create": (P("procure", "stores"), lambda c, u, b: _supplier_return(c, u, b)),
    "mat/txn": (P("produce", "stores"), lambda c, u, b: B.material_txn(c, u, b)),
    "coating/add": (P("produce"), lambda c, u, b: B.coating(c, u, b)),
    "batch/create": (P("produce", "supervise"), lambda c, u, b: B.create_batch(c, u, b)),
    "batch/output": (P("produce", "supervise"), lambda c, u, b: B.record_output(c, u, b)),
    "batch/complete": (P("produce", "supervise"), lambda c, u, b: B.complete_batch(c, u, int(b["batch_id"]))),
    "scrap/action": (P("stores", "produce"), lambda c, u, b: B.scrap_action(c, u, b)),
    "convert": (P("supervise"), lambda c, u, b: B.convert(c, u, b)),
    "recipe/new-version": (P("masters", "costing"), lambda c, u, b: _recipe_version(c, u, b)),
    "recipe/approve": (P("masters"), lambda c, u, b: _simple(c, u, "UPDATE recipes SET status='APPROVED', approved_by='" + u["username"] + "' WHERE id=? AND status='DRAFT'", b["id"], "recipe.approve")),
    "cost/run": (P("costing"), lambda c, u, b: B.create_cost_run(c, u, b)),
    "cost/whatif": (P("costing", "view.cost"), lambda c, u, b: B.std_cost(c, int(b["product_id"]), b.get("date") or S.biz_date(c), b.get("overrides") or {}, int(b.get("site_id") or 1))),
    "quote/calc": (P("quotecalc", "costing"), lambda c, u, b: B.quote_calc(c, b)),
    "wo/create": (P("maint", "supervise"), lambda c, u, b: B.wo_create(c, u, b)),
    "wo/complete": (P("maint"), lambda c, u, b: B.wo_complete(c, u, int(b["id"]), b)),
    "downtime/add": (P("maint", "supervise"), lambda c, u, b: _downtime(c, u, b)),
    "meter/reading": (P("power"), lambda c, u, b: B.add_reading(c, u, b)),
    "bill/save": (P("power", "costing"), lambda c, u, b: _bill(c, u, b)),
    "attend/mark": (P("attend"), lambda c, u, b: B.mark_attendance(c, u, b)),
    "payroll/lock": (P("hr"), lambda c, u, b: B.lock_period(c, u, int(b["id"]))),
    "payroll/adjust": (P("hr"), lambda c, u, b: B.pay_adjust(c, u, b)),
    "lead/create": (P("sales"), lambda c, u, b: _lead(c, u, b)),
    "lead/stage": (P("sales"), lambda c, u, b: _simple(c, u, "UPDATE leads SET stage=? WHERE id=?", (b["stage"], b["id"]), "lead.stage")),
    "lead/convert": (P("sales"), lambda c, u, b: B.convert_lead(c, u, int(b["id"]))),
    "activity/create": (P("sales", "comms"), lambda c, u, b: _activity(c, u, b)),
    "activity/done": (P("sales", "comms"), lambda c, u, b: _simple(c, u, "UPDATE activities SET done=1 WHERE id=?", b["id"], "activity.done")),
    "quote/create": (P("sales"), lambda c, u, b: B.create_quote(c, u, b)),
    "quote/revise": (P("sales"), lambda c, u, b: B.create_quote(c, u, b, int(b["id"]))),
    "quote/send": (P("sales"), lambda c, u, b: B.send_quote(c, u, int(b["id"]), b.get("channel") or "WHATSAPP")),
    "quote/accept": (P("sales"), lambda c, u, b: B.accept_quote(c, u, int(b["id"]))),
    "order/reserve": (P("sales", "dispatch"), lambda c, u, b: (B.reserve(c, int(b["id"])), B.order_detail(c, int(b["id"])))[1]),
    "order/cancel-open": (P("sales"), lambda c, u, b: B.cancel_order_qty(c, u, int(b["id"]), b.get("reason"))),
    "inbox/inject": (P("comms", "admin"), lambda c, u, b: B.inject_inbound(c, u, b)),
    "conv/reply": (P("comms", "sales"), lambda c, u, b: B.reply(c, u, int(b["id"]), b.get("body"), b.get("attachment"), b.get("request_id"))),
    "conv/action": (P("comms", "sales"), lambda c, u, b: B.conv_action(c, u, int(b["id"]), b)),
    "template/save": (P("comms"), lambda c, u, b: _template(c, u, b)),
    "template/approve": (P("admin", "comms"), lambda c, u, b: _simple(c, u, "UPDATE templates SET status='APPROVED' WHERE id=?", b["id"], "template.approve")),
    "campaign/create": (P("comms"), lambda c, u, b: _campaign(c, u, b)),
    "campaign/run": (P("comms"), lambda c, u, b: B.run_campaign(c, u, int(b["id"]))),
    "campaign/pause": (P("comms"), lambda c, u, b: _simple(c, u, "UPDATE campaigns SET status=CASE status WHEN 'PAUSED' THEN 'DRAFT' ELSE 'PAUSED' END WHERE id=?", b["id"], "campaign.pause")),
    "automation/run": (P("comms"), lambda c, u, b: B.run_automations(c, u)),
    "automation/toggle": (P("comms"), lambda c, u, b: _simple(c, u, "UPDATE automations SET active=1-active WHERE id=?", b["id"], "automation.toggle")),
    "outbox/retry": (P("comms"), lambda c, u, b: B.retry_outbox(c, u, int(b["id"]))),
    "outbox/simulate-failure": (P("comms"), lambda c, u, b: _simfail(c, u, b)),
    "integ/sync": (P("integ"), lambda c, u, b: B.accounting_sync(c, u)),
    "integ/map-exempt": (P("integ"), lambda c, u, b: _map_exempt(c, u, b)),
    "master/import": (P("masters", "hr", "sales", "costing", "power", "maint"), lambda c, u, b: import_master(c, u, b["table"], b.get("csv") or "", b.get("commit"))),
    "admin/bizdate": (P("admin", "supervise"), lambda c, u, b: _bizdate(c, u, b)),
}


def _read(c, u, b):
    d = one(c, "SELECT * FROM devices WHERE id=?", (int(b["device_id"]),))
    S.check_site(u, d["site_id"])
    return S.scale_read(c, d["id"])


def _simple(c, u, sql, args, action):
    args = args if isinstance(args, tuple) else (args,)
    if c.execute(sql, args).rowcount != 1: raise AppError(409, "Nothing changed (already done or not allowed in this state)")
    audit(c, u["username"], action, str(args[-1]))
    return {"ok": True}


def _pr(c, u, b):
    no = S.next_no(c, "PR"); site = int(b.get("site_id") or 1); S.check_site(u, site)
    c.execute("INSERT INTO purchase_requests(no,site_id,material_id,qty,needed_by,status,requested_by) VALUES(?,?,?,?,?,'PENDING_APPROVAL',?)",
              (no, site, int(S.need(b.get("material_id"), "material_id")), S.pos(b.get("qty"), "qty"), b.get("needed_by") or S.biz_date(c), u["username"]))
    return one(c, "SELECT * FROM purchase_requests WHERE no=?", (no,))


def _supplier_return(c, u, b):
    g = one(c, "SELECT * FROM grn_lines gl JOIN grns g ON g.id=gl.grn_id WHERE gl.id=?", (int(b["grn_line_id"]),))
    q = S.pos(b.get("qty"), "qty")
    if q > g["accepted"]: raise AppError(422, "Cannot return more than accepted", "qty")
    no = S.next_no(c, "SRN")
    unit = one(c, "SELECT unit FROM materials WHERE id=?", (g["material_id"],))["unit"]
    S.post_move(c, u["username"], g["site_id"], g["warehouse_id"], "MAT", g["material_id"], -q, unit, "SUPPLIER_RETURN", no, S.biz_date(c), note=b.get("reason"))
    c.execute("INSERT INTO supplier_returns(no,grn_id,material_id,qty,reason,status) VALUES(?,?,?,?,?,'SENT')", (no, g["grn_id"], g["material_id"], q, S.need(b.get("reason"), "reason")))
    return one(c, "SELECT * FROM supplier_returns WHERE no=?", (no,))


def _recipe_version(c, u, b):
    old = one(c, "SELECT * FROM recipes WHERE id=?", (int(b["id"]),))
    ver = c.execute("SELECT MAX(version)+1 FROM recipes WHERE family_id=?", (old["family_id"],)).fetchone()[0]
    rid = c.execute("INSERT INTO recipes(family_id,version,effective,status,note) VALUES(?,?,?,'DRAFT',?)", (old["family_id"], ver, S.need(b.get("effective"), "effective"), b.get("note"))).lastrowid
    for l in rows(c, "SELECT * FROM recipe_lines WHERE recipe_id=?", (old["id"],)):
        q = (b.get("qty") or {}).get(str(l["id"]), l["qty"])
        c.execute("INSERT INTO recipe_lines(recipe_id,component,material_id,basis,qty,unit) VALUES(?,?,?,?,?,?)", (rid, l["component"], l["material_id"], l["basis"], float(q), l["unit"]))
    audit(c, u["username"], "recipe.version", f"recipe:{rid}")
    return one(c, "SELECT * FROM recipes WHERE id=?", (rid,))


def _downtime(c, u, b):
    m = one(c, "SELECT * FROM machines WHERE id=?", (int(b["machine_id"]),)); S.check_site(u, m["site_id"])
    c.execute("INSERT INTO downtime(machine_id,biz_date,shift,minutes,reason) VALUES(?,?,?,?,?)", (m["id"], b.get("biz_date") or S.biz_date(c), b.get("shift") or "DAY", S.pos(b.get("minutes"), "minutes"), S.need(b.get("reason"), "reason")))
    return {"ok": True}


def _bill(c, u, b):
    site = int(b["site_id"]); S.check_site(u, site)
    c.execute("INSERT INTO bills(site_id,month,billed_kwh,amount,status,note) VALUES(?,?,?,?,'ENTERED',?) ON CONFLICT(site_id,month) DO UPDATE SET billed_kwh=excluded.billed_kwh, amount=excluded.amount, note=excluded.note",
              (site, S.need(b.get("month"), "month"), S.pos(b.get("billed_kwh"), "billed_kwh"), S.pos(b.get("amount"), "amount"), b.get("note")))
    return B.reconcile_bill(c, site, b["month"])


def _lead(c, u, b):
    name, phone = S.need(b.get("name"), "name"), b.get("phone") or ""
    dup = one(c, "SELECT no FROM leads WHERE phone=? AND phone!=''", (phone,)) or one(c, "SELECT code no FROM parties WHERE phone=? AND phone!=''", (phone,))
    if dup and not b.get("confirm_duplicate"): raise AppError(409, f"Possible duplicate: {dup['no']} has the same phone. Tick 'create anyway' to continue.", "phone")
    no = S.next_no(c, "LD")
    c.execute("INSERT INTO leads(no,name,phone,source,interest,owner,stage,next_follow,est_value) VALUES(?,?,?,?,?,?,'NEW',?,?)",
              (no, name, phone, b.get("source") or "WALK-IN", b.get("interest") or "", b.get("owner") or u["username"], b.get("next_follow") or S.biz_date(c), float(b.get("est_value") or 0)))
    return one(c, "SELECT * FROM leads WHERE no=?", (no,))


def _activity(c, u, b):
    c.execute("INSERT INTO activities(ref_type,ref_id,kind,note,due,actor,ts) VALUES(?,?,?,?,?,?,?)", (b.get("ref_type") or "lead", int(b["ref_id"]), b.get("kind") or "TASK", S.need(b.get("note"), "note"), b.get("due"), u["username"], S.now()))
    return {"ok": True}


def _template(c, u, b):
    if b.get("id"):
        old = one(c, "SELECT * FROM templates WHERE id=?", (int(b["id"]),))
        c.execute("INSERT INTO templates(name,channel,version,status,body,category) VALUES(?,?,?,'DRAFT',?,?)", (old["name"], old["channel"], old["version"] + 1, S.need(b.get("body"), "body"), old["category"]))
    else:
        c.execute("INSERT INTO templates(name,channel,version,status,body,category) VALUES(?,?,1,'DRAFT',?,?)", (S.need(b.get("name"), "name"), b.get("channel") or "WHATSAPP", S.need(b.get("body"), "body"), b.get("category") or "MARKETING"))
    return {"ok": True}


def _campaign(c, u, b):
    c.execute("INSERT INTO campaigns(name,template_id,channel,audience,test_mode,status,scheduled_at) VALUES(?,?,?,?,?,'DRAFT',?)",
              (S.need(b.get("name"), "name"), int(S.need(b.get("template_id"), "template_id")), b.get("channel") or "WHATSAPP", "All customers with consent", 1 if b.get("test_mode") else 0, b.get("scheduled_at")))
    return {"ok": True}


def _simfail(c, u, b):
    c.execute("UPDATE outbox SET status='FAILED', error='Simulated provider timeout' WHERE id=? AND status='DELIVERED'", (int(b["id"]),))
    return one(c, "SELECT * FROM outbox WHERE id=?", (int(b["id"]),))


def _map_exempt(c, u, b):
    i = one(c, "SELECT * FROM integrations WHERE kind='ACCOUNTING'")
    m = json.loads(i["mapping"] or "{}"); m.setdefault("tax_exempt_parties", []).append(S.need(b.get("party_code"), "party_code"))
    c.execute("UPDATE integrations SET mapping=? WHERE id=?", (json.dumps(m), i["id"]))
    audit(c, u["username"], "integration.mapping", b["party_code"])
    return B.accounting_sync(c, u)


def _bizdate(c, u, b):
    d = S.need(b.get("biz_date"), "biz_date")
    dt.date.fromisoformat(d)
    c.execute("UPDATE meta SET v=? WHERE k='biz_date'", (d,))
    return {"biz_date": d}


def offline_replay(con, user, items):
    """Queued offline drafts replay once (idempotency key = client UUID). Conflicts are returned, not hidden."""
    out = []
    for it in items:
        key = "offline-" + str(it.get("uuid"))
        prev = one(con, "SELECT result FROM idempotency WHERE key=?", (key,))
        if prev:
            r = json.loads(prev["result"]); r["replayed"] = True; out.append(r); continue
        try:
            with tx(con):
                if it.get("kind") != "scan": raise AppError(422, "Only dispatch scans can be queued offline in this design")
                need_perm(user, "dispatch")
                S.scan(con, user, int(it["shipment_id"]), it["uid"])
                r = {"uuid": it["uuid"], "status": "SYNCED", "uid": it["uid"]}
                con.execute("INSERT INTO idempotency(key,result,ts) VALUES(?,?,?)", (key, json.dumps(r), S.now()))
        except AppError as e:
            r = {"uuid": it["uuid"], "status": "CONFLICT", "uid": it.get("uid"), "error": e.msg}
            with tx(con):
                con.execute("INSERT OR IGNORE INTO idempotency(key,result,ts) VALUES(?,?,?)", (key, json.dumps(r), S.now()))
        out.append(r)
    return out

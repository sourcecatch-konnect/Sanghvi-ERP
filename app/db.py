"""Database connection, schema and small helpers (SQLite, stdlib only)."""
import sqlite3, json, os
from decimal import Decimal, ROUND_HALF_UP

DB_PATH = os.environ.get("SANGHAVI_DB", os.path.join(os.path.dirname(__file__), "..", "data", "demo.sqlite3"))


class AppError(Exception):
    def __init__(self, status, msg, field=None):
        super().__init__(msg)
        self.status, self.msg, self.field = status, msg, field


def connect(path=None):
    con = sqlite3.connect(path or DB_PATH, timeout=15, isolation_level=None, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=15000")
    return con


class tx:
    """BEGIN IMMEDIATE transaction: serialises writers so stock/bundle checks are atomic."""
    def __init__(self, con):
        self.con = con

    def __enter__(self):
        self.con.execute("BEGIN IMMEDIATE")
        return self.con

    def __exit__(self, et, ev, tb):
        self.con.execute("ROLLBACK" if et else "COMMIT")
        return False


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def one(con, sql, args=()):
    r = con.execute(sql, args).fetchone()
    return dict(r) if r else None


def money(x, places="0.01"):
    """Documented rounding: Decimal, half-up, 2 places (kg uses 3 places)."""
    return float(Decimal(str(x or 0)).quantize(Decimal(places), rounding=ROUND_HALF_UP))


def kg(x):
    return money(x, "0.001")


def audit(con, user, action, ref, detail=None):
    con.execute("INSERT INTO audit(ts,username,action,ref,detail) VALUES(datetime('now'),?,?,?,?)",
                (user, action, ref, json.dumps(detail) if detail is not None else None))


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE sites(id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT, tz TEXT, address TEXT, active INT DEFAULT 1);
CREATE TABLE warehouses(id INTEGER PRIMARY KEY, site_id INT REFERENCES sites, code TEXT, name TEXT, bin TEXT, kind TEXT, restriction TEXT, active INT DEFAULT 1);
CREATE TABLE units(code TEXT PRIMARY KEY, name TEXT, precision INT, whole INT);
CREATE TABLE unit_conversions(id INTEGER PRIMARY KEY, from_unit TEXT, to_unit TEXT, factor REAL, note TEXT);
CREATE TABLE shifts(code TEXT PRIMARY KEY, name TEXT, start TEXT, end TEXT, crosses_midnight INT);
CREATE TABLE families(id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT, dripper_type TEXT, drippers_per_kg REAL, pack_cost REAL, active INT DEFAULT 1);
CREATE TABLE products(id INTEGER PRIMARY KEY, sku TEXT UNIQUE, name TEXT, family_id INT REFERENCES families, diameter_mm REAL, spacing_cm REAL, length_m REAL,
  std_wt REAL, pack_wt REAL, tracking TEXT CHECK(tracking IN ('SERIAL','QTY')), unit TEXT, permitted_machines TEXT, active INT DEFAULT 1);
CREATE TABLE materials(id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT, category TEXT, unit TEXT, reorder_pt REAL, active INT DEFAULT 1);
CREATE TABLE recipes(id INTEGER PRIMARY KEY, family_id INT REFERENCES families, version INT, effective TEXT, status TEXT, approved_by TEXT, note TEXT, UNIQUE(family_id,version));
CREATE TABLE recipe_lines(id INTEGER PRIMARY KEY, recipe_id INT REFERENCES recipes, component TEXT, material_id INT REFERENCES materials, basis TEXT, qty REAL, unit TEXT);
CREATE TABLE machines(id INTEGER PRIMARY KEY, site_id INT REFERENCES sites, code TEXT UNIQUE, name TEXT, line TEXT, capacity_kg_day REAL, speed_mpm REAL, hours_day REAL, days_week INT, active INT DEFAULT 1);
CREATE TABLE employees(id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT, designation TEXT, site_id INT REFERENCES sites, shift TEXT, pay_basis TEXT, wage REAL, weekly_off TEXT, active INT DEFAULT 1);
CREATE TABLE parties(id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT, is_customer INT, is_supplier INT, contact TEXT, phone TEXT, email TEXT, city TEXT, terms TEXT, gstin TEXT, active INT DEFAULT 1);
CREATE TABLE rates(id INTEGER PRIMARY KEY, kind TEXT, ref TEXT, rate REAL, unit TEXT, from_date TEXT, to_date TEXT, note TEXT);
CREATE TABLE reasons(id INTEGER PRIMARY KEY, kind TEXT, code TEXT, label TEXT, active INT DEFAULT 1);
CREATE TABLE aliases(id INTEGER PRIMARY KEY, entity TEXT, entity_id INT, alias TEXT, note TEXT);
CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, name TEXT, role TEXT, sites TEXT, token TEXT UNIQUE);

-- Project A
CREATE TABLE devices(id INTEGER PRIMARY KEY, site_id INT REFERENCES sites, machine_id INT, kind TEXT, code TEXT UNIQUE, name TEXT, protocol TEXT, status TEXT, last_seen TEXT, simulated INT DEFAULT 1);
CREATE TABLE sim_state(device_id INT PRIMARY KEY, mode TEXT, weight REAL, printer_fail INT DEFAULT 0, seq INT DEFAULT 0);
CREATE TABLE readings(capture_id TEXT PRIMARY KEY, device_id INT, weight REAL, unit TEXT, stable INT, ts TEXT, used_bundle_id INT);
CREATE TABLE bundles(id INTEGER PRIMARY KEY, uid TEXT UNIQUE, product_id INT REFERENCES products, machine_id INT REFERENCES machines, site_id INT REFERENCES sites,
  batch_id INT, shift TEXT, prod_date TEXT, serial INT, weight REAL, device_id INT, capture_id TEXT UNIQUE, operator TEXT, helper TEXT,
  status TEXT, warehouse_id INT, shipment_id INT, parent_uid TEXT, source TEXT, created_at TEXT);
CREATE TABLE bundle_events(id INTEGER PRIMARY KEY, bundle_id INT REFERENCES bundles, from_status TEXT, to_status TEXT, actor TEXT, reason TEXT, ref TEXT, ts TEXT);
CREATE TABLE print_jobs(id INTEGER PRIMARY KEY, job_no TEXT UNIQUE, bundle_id INT REFERENCES bundles, kind TEXT, status TEXT, attempts INT DEFAULT 0, reason TEXT, payload TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE exceptions(id INTEGER PRIMARY KEY, site_id INT, kind TEXT, ref TEXT, detail TEXT, status TEXT DEFAULT 'OPEN', resolved_by TEXT, resolution TEXT, biz_date TEXT, shift TEXT);
CREATE TABLE shift_closes(id INTEGER PRIMARY KEY, site_id INT, biz_date TEXT, shift TEXT, status TEXT, closed_by TEXT, ts TEXT, reopen_reason TEXT, UNIQUE(site_id,biz_date,shift));

-- Quantity ledger (materials, drippers, packaging, scrap, legacy aggregate pipe stock). Serialized bundles are NOT posted here.
CREATE TABLE stock_moves(id INTEGER PRIMARY KEY, ts TEXT, biz_date TEXT, site_id INT, warehouse_id INT REFERENCES warehouses, item_type TEXT, item_id INT, qty REAL, unit TEXT,
  doc_type TEXT, doc_no TEXT, reversal_of INT, estimated INT DEFAULT 0, note TEXT, actor TEXT);
CREATE TABLE transfers(id INTEGER PRIMARY KEY, no TEXT UNIQUE, site_id INT, from_wh INT, to_wh INT, item_type TEXT, item_id INT, qty REAL, status TEXT, issued_at TEXT, received_at TEXT, actor TEXT);
CREATE TABLE stocktakes(id INTEGER PRIMARY KEY, no TEXT UNIQUE, site_id INT, warehouse_id INT, item_type TEXT, item_id INT, cutoff TEXT, book REAL, physical REAL, diff REAL, status TEXT, reason TEXT, approved_by TEXT, move_id INT);

-- Dispatch / sales orders
CREATE TABLE orders(id INTEGER PRIMARY KEY, no TEXT UNIQUE, party_id INT REFERENCES parties, site_id INT, quote_id INT UNIQUE, status TEXT, order_date TEXT, created_by TEXT);
CREATE TABLE order_lines(id INTEGER PRIMARY KEY, order_id INT REFERENCES orders, product_id INT, qty REAL, unit TEXT, price REAL, reserved REAL DEFAULT 0, dispatched REAL DEFAULT 0, cancelled REAL DEFAULT 0);
CREATE TABLE shipments(id INTEGER PRIMARY KEY, no TEXT UNIQUE, order_id INT REFERENCES orders, site_id INT, vehicle TEXT, challan TEXT, status TEXT, created_by TEXT, created_at TEXT, confirmed_at TEXT);
CREATE TABLE shipment_lines(id INTEGER PRIMARY KEY, shipment_id INT REFERENCES shipments, bundle_id INT REFERENCES bundles, removed INT DEFAULT 0, ts TEXT);
CREATE TABLE returns(id INTEGER PRIMARY KEY, no TEXT UNIQUE, shipment_id INT, bundle_id INT, reason TEXT, status TEXT, inspected_by TEXT, outcome TEXT, ts TEXT);

-- Project B
CREATE TABLE purchase_requests(id INTEGER PRIMARY KEY, no TEXT UNIQUE, site_id INT, material_id INT, qty REAL, needed_by TEXT, status TEXT, requested_by TEXT);
CREATE TABLE purchase_orders(id INTEGER PRIMARY KEY, no TEXT UNIQUE, supplier_id INT REFERENCES parties, site_id INT, po_date TEXT, status TEXT, approved_by TEXT);
CREATE TABLE po_lines(id INTEGER PRIMARY KEY, po_id INT REFERENCES purchase_orders, material_id INT REFERENCES materials, qty REAL, rate REAL, received REAL DEFAULT 0, rejected REAL DEFAULT 0);
CREATE TABLE grns(id INTEGER PRIMARY KEY, no TEXT UNIQUE, po_id INT, supplier_id INT, site_id INT, challan TEXT, grn_date TEXT, status TEXT, actor TEXT);
CREATE TABLE grn_lines(id INTEGER PRIMARY KEY, grn_id INT REFERENCES grns, po_line_id INT, material_id INT, lot TEXT, accepted REAL, rejected REAL, rate REAL, warehouse_id INT, posted INT DEFAULT 0);
CREATE TABLE supplier_returns(id INTEGER PRIMARY KEY, no TEXT UNIQUE, grn_id INT, material_id INT, qty REAL, reason TEXT, status TEXT);
CREATE TABLE batches(id INTEGER PRIMARY KEY, no TEXT UNIQUE, site_id INT, machine_id INT, product_id INT, shift TEXT, biz_date TEXT, target_kg REAL, recipe_id INT, status TEXT,
  operator TEXT, helper TEXT, good_qty REAL DEFAULT 0, reject_kg REAL DEFAULT 0, started_at TEXT, ended_at TEXT);
CREATE TABLE material_txns(id INTEGER PRIMARY KEY, no TEXT, kind TEXT, site_id INT, batch_id INT, machine_id INT, material_id INT, qty REAL, unit TEXT, biz_date TEXT, actor TEXT);
CREATE TABLE coating_mix(id INTEGER PRIMARY KEY, batch_id INT, hdpe REAL, lldpe REAL, other REAL, total REAL, biz_date TEXT);
CREATE TABLE scrap(id INTEGER PRIMARY KEY, no TEXT, site_id INT, kind TEXT, batch_id INT, machine_id INT, shift TEXT, reason TEXT, kg REAL, disposition TEXT, slip TEXT, recipient TEXT, vehicle TEXT, yield_kg REAL, loss_kg REAL, biz_date TEXT);
CREATE TABLE conversions(id INTEGER PRIMARY KEY, no TEXT UNIQUE, site_id INT, source_uids TEXT, target_product_id INT, target_uids TEXT, source_kg REAL, target_kg REAL, loss_kg REAL, status TEXT, actor TEXT, ts TEXT);
CREATE TABLE cost_runs(id INTEGER PRIMARY KEY, no TEXT UNIQUE, kind TEXT, period TEXT, site_id INT, status TEXT, snapshot TEXT, created_at TEXT, approved_by TEXT);
CREATE TABLE downtime(id INTEGER PRIMARY KEY, machine_id INT, biz_date TEXT, shift TEXT, minutes REAL, reason TEXT, wo_id INT);
CREATE TABLE work_orders(id INTEGER PRIMARY KEY, no TEXT UNIQUE, machine_id INT, kind TEXT, description TEXT, technician TEXT, parts_cost REAL DEFAULT 0, labour_cost REAL DEFAULT 0,
  downtime_min REAL DEFAULT 0, status TEXT, due_date TEXT, done_date TEXT, request_by TEXT);
CREATE TABLE pm_schedule(id INTEGER PRIMARY KEY, machine_id INT, task TEXT, every_days INT, last_done TEXT, next_due TEXT);
CREATE TABLE meters(id INTEGER PRIMARY KEY, site_id INT, code TEXT UNIQUE, name TEXT, machine_id INT, multiplier REAL DEFAULT 1, active INT DEFAULT 1);
CREATE TABLE meter_readings(id INTEGER PRIMARY KEY, meter_id INT, ts TEXT, biz_date TEXT, shift TEXT, kind TEXT, kwh REAL, kvah REAL, pf REAL, actor TEXT, note TEXT);
CREATE TABLE tariffs(id INTEGER PRIMARY KEY, site_id INT, from_date TEXT, energy_rate REAL, fixed_monthly REAL, pf_incentive_pct REAL, note TEXT);
CREATE TABLE bills(id INTEGER PRIMARY KEY, site_id INT, month TEXT, billed_kwh REAL, amount REAL, status TEXT, note TEXT, UNIQUE(site_id,month));
CREATE TABLE attendance(id INTEGER PRIMARY KEY, employee_id INT REFERENCES employees, biz_date TEXT, shift TEXT, status TEXT, ot_hours REAL DEFAULT 0, actor TEXT, UNIQUE(employee_id,biz_date));
CREATE TABLE pay_periods(id INTEGER PRIMARY KEY, kind TEXT, start TEXT, end TEXT, payday TEXT, status TEXT, locked_by TEXT, UNIQUE(kind,start));
CREATE TABLE pay_adjustments(id INTEGER PRIMARY KEY, period_id INT, employee_id INT, kind TEXT, amount REAL, reason TEXT, actor TEXT);

-- Project C
CREATE TABLE leads(id INTEGER PRIMARY KEY, no TEXT UNIQUE, name TEXT, phone TEXT, source TEXT, interest TEXT, owner TEXT, stage TEXT, next_follow TEXT, est_value REAL, party_id INT, conversation_id INT);
CREATE TABLE activities(id INTEGER PRIMARY KEY, ref_type TEXT, ref_id INT, kind TEXT, note TEXT, due TEXT, done INT DEFAULT 0, actor TEXT, ts TEXT);
CREATE TABLE quotes(id INTEGER PRIMARY KEY, no TEXT, version INT, party_id INT, lead_id INT, status TEXT, validity TEXT, freight REAL, tax_pct REAL, terms TEXT, created_by TEXT, created_at TEXT, UNIQUE(no,version));
CREATE TABLE quote_lines(id INTEGER PRIMARY KEY, quote_id INT REFERENCES quotes, product_id INT, qty REAL, unit TEXT, price REAL, discount_pct REAL DEFAULT 0, cost_per_unit REAL);
CREATE TABLE conversations(id INTEGER PRIMARY KEY, channel TEXT, contact TEXT, contact_name TEXT, party_id INT, lead_id INT, assignee TEXT, status TEXT, unread INT DEFAULT 0, updated_at TEXT);
CREATE TABLE messages(id INTEGER PRIMARY KEY, conversation_id INT, direction TEXT, body TEXT, attachment TEXT, status TEXT, provider_id TEXT, outbox_id INT, actor TEXT, ts TEXT);
CREATE TABLE consents(id INTEGER PRIMARY KEY, contact TEXT, channel TEXT, marketing INT, updated_at TEXT, source TEXT, UNIQUE(contact,channel));
CREATE TABLE templates(id INTEGER PRIMARY KEY, name TEXT, channel TEXT, version INT, status TEXT, body TEXT, category TEXT);
CREATE TABLE campaigns(id INTEGER PRIMARY KEY, name TEXT, template_id INT, channel TEXT, audience TEXT, test_mode INT, status TEXT, scheduled_at TEXT, sent INT DEFAULT 0, skipped INT DEFAULT 0);
CREATE TABLE automations(id INTEGER PRIMARY KEY, name TEXT, trigger TEXT, condition TEXT, delay_hours REAL, template_id INT, active INT DEFAULT 1);
CREATE TABLE automation_runs(id INTEGER PRIMARY KEY, automation_id INT, ref TEXT, status TEXT, detail TEXT, ts TEXT, UNIQUE(automation_id, ref));
CREATE TABLE outbox(id INTEGER PRIMARY KEY, idem_key TEXT UNIQUE, channel TEXT, recipient TEXT, body TEXT, category TEXT, status TEXT, provider_id TEXT, attempts INT DEFAULT 0, error TEXT, ref TEXT, ts TEXT);
CREATE TABLE channel_connections(id INTEGER PRIMARY KEY, channel TEXT UNIQUE, provider TEXT, status TEXT, simulated INT DEFAULT 1, webhook_secret_ref TEXT);
CREATE TABLE integrations(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, status TEXT, simulated INT DEFAULT 1, mapping TEXT);
CREATE TABLE sync_jobs(id INTEGER PRIMARY KEY, integration_id INT, ref TEXT, idem_key TEXT UNIQUE, external_id TEXT, status TEXT, attempts INT DEFAULT 0, error TEXT, ts TEXT);

-- Admin
CREATE TABLE audit(id INTEGER PRIMARY KEY, ts TEXT, username TEXT, action TEXT, ref TEXT, detail TEXT);
CREATE TABLE idempotency(key TEXT PRIMARY KEY, result TEXT, ts TEXT);
CREATE INDEX ix_moves ON stock_moves(item_type,item_id,warehouse_id);
CREATE INDEX ix_bundle_status ON bundles(status,product_id,site_id);
CREATE INDEX ix_events ON bundle_events(bundle_id);
"""

# Architecture

## Shape
- **Server**: Python 3 standard library only (`http.server.ThreadingHTTPServer` + `sqlite3` in WAL mode). ~3,500 lines across server, services, API and UI.
- **UI**: one static page (`static/index.html`, `app.js`, `pages.js`, `app.css`), no build step, hash routes (`#/station`, `#/shipments`…). Responsive down to phone width; print styles for shift report, challan, quote and payroll.
- **Every total is computed on the server.** The browser only displays results.

## Reuse of the reference repo (`sourcecatch-konnect/sanghvi-erp`, commit aad7f67)
Read-only review. It is FastAPI + SQLAlchemy + React. Two things rule it out as a base for this demo:
its bundle service takes `actual_weight_kg` from the request body (manual weight entry, which the brief forbids),
and it writes plastic kg to a second record on bundle creation (risk of double counting). Reused: the logo and favicon,
and the idea of a bundle ID + QR payload without weight. The reference repo was not modified.

## Request flow
1. `POST /api/login {username}` → demo token (demo mode only).
2. Every call carries `Authorization: Bearer demo-<user>`; `api.auth` loads the user, role permissions (`api.ROLES`) and allowed sites.
3. Each endpoint checks a permission and the site before touching data (`need_perm`, `check_site`).
4. Writes run inside `BEGIN IMMEDIATE` (`db.tx`), write an audit row, and are idempotent by `request_id` (stored in `idempotency`).
5. After writes that create messages, the simulated outbox dispatcher runs in the same transaction.

## Integrity rules (where they live)
| Rule | Code |
|---|---|
| Weight only from a fresh (≤120 s), stable, unused capture | `services.scale_read`, `services.create_bundle` |
| Label / QR payload without weight | `services.label_payload` |
| Reprint and print retry create no bundle and no stock move | `services.reprint`, `services.retry_print` |
| Bundle state machine with compare-and-set (`UPDATE … WHERE status=?`) | `services.transition` |
| Duplicate / wrong site / wrong status / over-order scans refused | `services.scan` |
| Confirmed shipment locked; changes only through returns | `services.confirm_shipment`, `create_return`, `inspect_return` |
| Serialized bundles never in the quantity ledger | `services.post_move` callers |
| No negative stock; posted moves corrected only by reversal with reason | `services.post_move`, `reverse_move` |
| Stock count variance posts only after approval | `stocktake_count`, `stocktake_approve` |
| Payroll period lock blocks attendance and adjustments | `services_bc.lock_period`, `mark_attendance` |
| Marketing only with consent; STOP opts out | `services.consent_ok`, `enqueue`, `services_bc.inject_inbound` |
| Outbox and accounting sync keyed by idempotency key; retries reuse provider IDs | `services.enqueue`, `dispatch_outbox`, `services_bc.retry_outbox`, integration sync |

## Data model (73 tables, grouped)
- **Organization**: sites, warehouses, shifts, users, rates (dated), tariffs, reasons, meta (business date, demo flags), audit, idempotency.
- **Masters**: products, families, materials, machines, devices, employees, parties (+ aliases), recipes / recipe lines (versioned).
- **Project A**: scale_captures, bundles, bundle_events, print_jobs, exceptions, shift_closes, orders / order_lines, shipments / shipment_lines, returns.
- **Inventory**: stock_moves (append-only quantity ledger), transfers, stocktakes, adjustments.
- **Project B**: prs, purchase orders and GRN lines with lots, supplier returns, batches, material_txns, coating, scrap, conversions, cost runs, work orders, PM schedule, downtime, meters, meter_readings, bills, attendance, pay_periods, pay_adjustments.
- **Project C**: leads, activities, quotes / quote_lines (versioned), conversations, messages, templates, campaigns, automations, consents, outbox, integration jobs and mappings.

## Adapter contracts (what production replaces)
| Adapter | Demo | Production contract |
|---|---|---|
| Scale | `sim_set` / `scale_read` per device: mode, weight, jitter | Local device agent pushes `{device_id, weight, stable, ts, raw}`; server issues a capture ID and enforces freshness / single use |
| Printer | Simulated job with failure toggle | Agent pulls jobs by ID, reports `PRINTED/FAILED` with attempts; retries reuse the job ID |
| Messaging channel | Outbox row → simulated provider ID → DELIVERED / FAILED | `send(idem_key, channel, to, template/body) → provider_id`; delivery webhooks update status; consent checked before enqueue |
| Accounting | Simulated sync with idempotency key and mapping errors | `push(doc_type, doc_no, payload, idem_key) → external_ref`; mapping table per customer / item / tax code |

## Demo-only switches
`SANGHAVI_DEMO_MODE` (default `1`) enables demo tokens, simulator endpoints, business-date change and reset. Set `0` to refuse all of them.
`SANGHAVI_DB` sets the database path. `HOST` / `PORT` set the listen address (default 127.0.0.1:8080).

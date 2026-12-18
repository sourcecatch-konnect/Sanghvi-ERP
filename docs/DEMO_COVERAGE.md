# Demo coverage matrix

Status: **implemented** = real server-side logic and data; **simulated** = works end to end against a stand-in for a device or outside service;
**deferred** = not in this demo; **blocked** = needs something only the client can provide.
Routes are `http://127.0.0.1:8080/#/<route>`. Evidence: **T** = `tests/test_core.py`, **U** = headless UI check (jsdom) in TEST_RESULTS.md, **A** = API smoke check.

## Screen groups (spec §3–§11)

| Area (spec §) | Status | Route | Evidence |
|---|---|---|---|
| Sites, settings, dated rates (§4.1) | implemented | masters (Sites, Dated rates, Tariffs) | U, A |
| Roles, server-side permissions, site isolation, audit (§4.2) | implemented | users, audit | T (403/401, wages hidden, site isolation), U |
| Masters with history, aliases, duplicate check, CSV import preview (§4.3) | implemented | masters | U (duplicate party blocked) |
| Hardware commissioning (§5.1) | simulated | devices, demo | U |
| Weighment station: fresh, stable, unused capture only (§5.2) | simulated device / implemented rules | station | T, U |
| Labels: no weight in label or QR, reprint, print retry same job (§5.3) | implemented (QR image illustrative) | station, bundles, printjobs | T |
| Bundle registry and state machine (§5.4) | implemented | bundles, exceptions | T, U |
| FG inventory: quantity ledger vs serialized, transfers, counts at cutoff with approval, adjustments, reversals (§5.5) | implemented | inventory, ledger, transfers, stocktakes | T, U |
| Orders, pick list oldest-first, scan validation, duplicate / wrong site / wrong status blocks, confirm lock, cancel, returns with inspection (§5.6) | implemented | orders, shipments, returns | T (incl. concurrent scan), U |
| Shift report, close / reopen with reason, print (§5.7) | implemented | shift | U |
| PR → PO → GRN with lots, supplier returns (§6.1) | implemented | prs, pos, grns, srn | U |
| Material issue, consumption, returns to store, coating mix, material in progress (§6.2) | implemented | mattxn, coating, batches | U |
| Batches and planning (§6.3) | implemented (no scheduling board) | batches | U |
| BOM / recipe versions, approval, BOM simulate, recipe variance (§6.4) | implemented | recipes | U |
| Scrap, rejection, regrind / reprocess (§6.5) | implemented | scrap | U |
| Conversion and repacking with lineage (§6.6) | implemented (target weights typed, see assumptions) | conversions | U |
| Standard vs actual costing, YTD, locked cost runs, what-if, quote calculator (§6.7) | implemented | costing, costruns, whatif | U |
| Machine performance, missing-entry days (§6.8) | implemented | perf | U |
| Meters, readings validation, bill reconciliation (§6.9) | implemented | meters, power | A (lower reading refused), U |
| Maintenance work orders, preventive schedule, downtime (§6.10) | implemented | wos, pm, downtime | U |
| Attendance, overtime, weekly/monthly payroll, adjustments, lock (§6.11) | implemented (illustrative rules) | attendance, payroll, employees | T (lock blocks edits), U |
| Payslip PDF per employee or per period (HR / admin only) | implemented | payroll | T |
| Data health checks with fixes (§6.12) | implemented | health | U |
| Parties and CRM: leads, stages, activities, conversion (§7.1) | implemented | leads, customers | U |
| Quotes with versions, availability, margin, send, accept → order + reservation (§7.2) | implemented | quotes, orders | A, U |
| Omnichannel inbox, templates with approval, campaigns, automations, consent / STOP, outbox retry idempotent (§7.3) | simulated channels / implemented rules | inbox, templates, campaigns, automations, outbox, consents | T, U |
| Accounting sync with idempotency and mapping errors (§7.4) | simulated | integrations | A |
| Management dashboard and reports, CSV export with filters (§8) | implemented | dashboard, reports | U |
| PDF quote, delivery challan, payslips | implemented (built-in PDF writer, no libraries) | quotes, shipments, payroll | T |
| Excel generation | deferred (CSV export opens in Excel) | reports | — |
| Offline queue and idempotent replay (§9) | simulated (browser) / implemented (server) | any page, "Simulate offline" | T, U |
| Data model integrity, idempotent POSTs, concurrency (§10) | implemented | — | T |
| Security ops: backups, monitoring, secrets, private storage (§11) | deferred | — | — |
| Mobile PWA (§2) | deferred (responsive web layout only, no installable PWA) | all | — |
| Local device agent for real scales and printers (§2, §5.1) | blocked (needs scale/printer models and site visit) | — | — |
| Real WhatsApp / email / SMS providers | blocked (needs client accounts and approvals) | — | — |
| Real accounting product | blocked (product not confirmed) | — | — |

## Workbook sheets (Appendix A)

| Sheet | Status | Route |
|---|---|---|
| 📊 Dashboard | implemented | dashboard |
| 📱 Mobile | deferred (responsive layout only) | — |
| 🔗 Form Links | implemented as in-app forms | each page's actions |
| ⚡ Actions | implemented (exports, health, admin actions) | reports, health, demo |
| Stock_RawMaterial | implemented | inventory, ledger |
| Stock_FinishedGoods | implemented | inventory, bundles, conversions |
| 📍 Stock by Location | implemented | inventory, transfers |
| 🧮 Costing Sheet | implemented | costing, whatif |
| 🧮 Quote Calculator | implemented | whatif |
| Production_Overview | implemented | dashboard, shift |
| Production_DB | implemented | bundles, batches |
| Attendance_Overview | implemented | attendance |
| Weekly_Payroll | implemented | payroll |
| 📦 Stock Take & Correction | implemented | stocktakes, ledger |
| ♻️ Scrap Reconciliation | implemented | scrap |
| Machine_Performance | implemented | perf |
| BOM_Control | implemented | recipes |
| Production_Costing | implemented | costing |
| 📈 YTD Costing | implemented | costing (YTD) |
| 💸 Cost Control | implemented | costing (variance), whatif |
| 📖 How Costing Works | implemented as the formula and component breakdown shown on the costing page | costing |
| Daily_Summary | implemented | dashboard, shift |
| ⚙️ Settings | implemented | masters (rates, tariffs) |
| 📋 Materials / Products / Employees / Machines / Product Families / Recipe | implemented | masters, employees, recipes |
| 📋 Locations | implemented | masters (Locations) |
| Log_Transfer | implemented | transfers |
| Log_Material | implemented | grns, mattxn |
| Log_Dispatch | implemented | shipments |
| Log_Attendance | implemented | attendance |
| Log_Scrap / Log_ScrapDispatch | implemented | scrap |
| Log_CoatingMix | implemented | coating |
| Log_Maintenance / 🔧 Maintenance Log | implemented | wos, downtime |
| Log_StockTake / Log_FGStockTake | implemented | stocktakes |
| Electricity_Log / Log_Electricity | implemented | meters |
| Log_ElectricityBill / ⚡ Electricity Bill Reconciliation | implemented | power |
| Log_Conversion | implemented | conversions |
| Low_Stock_Alert | implemented as a data-health check (no suggested reorder quantity) | health |
| 🩺 Data Health | implemented | health |
| 🏭 Material In Progress | implemented | batches |
| 🔍 Form Check | implemented as failed print / message / integration checks | health |
| 🛠️ Master Update Log | implemented | audit |
| 🧹 Duplicate Check | implemented (party duplicates by phone) | health, masters |
| 🔤 Rename Fix | implemented (rename keeps an alias row) | masters |

Page-level IDs F01–X05 in the spec map to the screen groups above. Not built: password/SSO login and sessions (F01, demo users only), shift and holiday settings screen (F03; shifts are seeded, no holiday calendar), label template versions (A04), suggested reorder quantities (I04), quote approval step (S02), channel credential setup (X02).

## Diagrams (spec §12)

| Diagram | Covered by |
|---|---|
| Bundle tracking | Scenario 1, station, bundles, shipments |
| Material to godown | Scenario 2, grns, mattxn, batches |
| Quotation to dispatch | Scenario 4, quotes → orders → shipments (invoice reference only) |
| Billing and inventory | inventory, quotes, integrations (accounting simulated) |
| Attendance and payroll | Scenario 3, attendance, payroll |
| Customer messaging | Scenario 4, inbox, automations, outbox |

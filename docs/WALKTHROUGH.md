# Walkthrough

Start the server (`python3 server.py`), open http://127.0.0.1:8080 and go to **Overview → Guided walkthrough**.
Each step shows which demo user to sign in as and has a one-click "Open" / "Sign in as" link.
Reset first (admin → Demo control) if someone has already clicked around.

Business date in the demo: **15 Dec 2026**. Sites: **JLG** Jalgaon (M01–M04), **VRK** Varkhedi (M05–M07).

## Sample IDs

| What | IDs |
|---|---|
| Orders | SO-00001 partly dispatched, SO-00002 open (use for new shipments), SO-00003 Varkhedi |
| Shipments | SHP-00001, SHP-00002 confirmed and locked |
| Bundles | JLG-M01-261210-N-002 available, JLG-M01-261209-D-001 dispatched; 3 on HOLD, 1 RETURNED_PENDING, 1 DAMAGED |
| Purchase orders | PO-00001 partly received, PO-00002 open |
| Batches | BAT-00067 running, BAT-00066 completed |
| Quotes | QT-00001..3 accepted, QT-00004 sent (customer has opted out of WhatsApp) |
| Opted-out contact | Sahyadri Irrigation (CUS-00003) |
| Accounting sync error | SHP-00002, customer CUS-00004 has no tax ID |
| Power | JLG November bill is about 6% off metered use (EXCEPTION); VRK reconciles |
| Work orders | WO-00001 done, WO-00002 open |

## 1 · Weigh and dispatch
1. **helper** → Weighment station → M01, a FLT product → *Read scale* → *Create bundle & print label*.
2. Open the bundle. The label and QR carry ID, machine, date, shift and serial only. No weight.
3. **dispatch** → Shipments → New shipment for SO-00002 → scan the new bundle ID → scan it again: *Duplicate scan* is refused.
4. *Confirm*. The shipment locks, the bundle becomes DISPATCHED, the shift report and dashboard change.
5. New shipment → scan the same ID: refused because it is already DISPATCHED.

## 2 · Manufacturing and costing
1. **stores** → Purchase orders → PO-00002 → *Receive (GRN)* with a lot number. Stock ledger shows the receipt.
2. Material issue → issue HDPE to BAT-00067, then record consumption.
3. **supervisor** → Batches → BAT-00067 → coating mix, output, scrap → *Complete*.
4. **accounts** → Costing → Standard vs actual (per-kg breakdown and variance) → What-if with a higher HDPE rate.
5. Locked cost runs and the approved recipe do not change after a what-if.

## 3 · Workforce and utilities
1. **hr** → Attendance → mark a day with overtime → Payroll → review the open week → *Lock*. Attendance for that week is then refused.
2. **supervisor** → Meter readings → add a reading (a lower value than the last one is refused) → Bill reconciliation.
3. Downtime → log a stoppage → Machine performance changes.
4. **management** → Payroll: totals visible, wages shown as `•••`. **hr** sees the amounts.

## 4 · Sales and communications
1. **comms** → Inbox → *Inject enquiry* (simulated WhatsApp) → assign → create a lead.
2. **sales** → Leads → *Quote* → send on simulated WhatsApp → Outbox shows the message DELIVERED with a simulated provider ID.
3. Accept the quote → an order is created and stock reserved → dispatch it as in scenario 1.
4. **comms** → Automations → run follow-up; for QT-00004 it is BLOCKED (opted out). Inject "STOP" from any contact to see consent flip.

## 5 · Exception handling
1. **admin** → Demo control → set M01 scale DISCONNECTED → the station refuses to read or print.
2. Turn printer failure on → create a bundle (print job FAILED, exception raised) → turn it off → *Retry same job* (same job ID, no new bundle).
3. Concurrent scan of one bundle on two shipments: covered by the automated test (only one wins).
4. **stores** → Stock counts → count below book → **supervisor** approves with a reason; the ledger moves only after approval.
5. **dispatch** → tick *Simulate offline* → scan on a draft shipment (queued) → untick → replay result shows SYNCED or CONFLICT per item.

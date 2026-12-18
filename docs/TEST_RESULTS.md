# Test results (18 Dec 2026)

## Automated core tests — 17 of 17 pass

Command: `python3 -m unittest discover tests -v` (Python 3.13, fresh temp database each run, ~2 s).

| Test | Checks |
|---|---|
| bundle_from_fresh_stable_reading_and_label_has_no_weight | Bundle gets the captured weight; label and QR payload hold only ID, machine, date, shift, serial |
| reading_cannot_be_reused | Same capture ID twice → 409 |
| unstable_and_disconnected_scale_block_printing | Unstable reading cannot make a bundle; disconnected scale → 503 |
| reprint_and_retry_keep_ids_and_stock | Reprint adds a print job only: same bundle count, same stock moves |
| duplicate_scan_confirm_lock_and_second_dispatch_rejected | Duplicate scan refused; confirmed shipment locked; second shipment refuses a dispatched bundle |
| concurrent_scans_only_one_wins | Two threads scan one bundle onto two shipments at the same moment → exactly one succeeds, one 409 |
| bundles_not_double_counted_in_stock | Serialized products never appear in the quantity ledger |
| return_requires_inspection | Return → RETURNED_PENDING → inspection outcome sets final state |
| negative_stock_blocked_and_reversal_needs_reason | Issue beyond balance refused; reversal without reason refused |
| stocktake_variance_posts_only_after_approval | Count posts nothing; approval posts the variance |
| payroll_lock_blocks_attendance | Attendance in a locked period → 409 |
| opt_out_blocks_marketing_and_outbox_retry_does_not_duplicate | STOP flips consent; marketing BLOCKED; same idempotency key → same outbox row; failed then retried → DELIVERED once |
| roles_enforced_server_side (HTTP) | helper → employees 403; supervisor → reset 403; sales → confirm shipment 403; bad token 401 |
| wages_hidden_from_management (HTTP) | management sees `•••`; hr sees amounts |
| site_isolation (HTTP) | Jalgaon helper sees only Jalgaon bundles; VRK station → 403 |
| pdf_documents_and_their_permissions (HTTP) | Quote, challan and payslip PDFs are valid PDF files; management cannot get payslips, sales cannot get challans, helper cannot get quotes |
| offline_replay_is_idempotent (HTTP) | Same queued scan replayed twice → one line on the shipment |

## Headless UI checks (jsdom against the running server)

No Chromium could be installed in the build environment, so the UI was driven with jsdom (a DOM in Node), not a real browser.

- **Every menu page per user**: admin 54, management 50, supervisor 46, accounts 42, stores 35, dispatch 35, sales 15, comms 13, helper 9, vrkhelper 9, hr 7 pages → 0 failed pages, 0 JavaScript errors.
- **Detail pages and flows**: bundle, shipment, order, quote, batch, recipe detail pages load; station read → create bundle → label without weight; shipment create → scan → duplicate refused → confirm; what-if; quote calculator; BOM simulate; cost run lock; demo control page.
- **26 form submissions** succeed: GRN, start batch, issue, consume, coating, output, attendance, meter reading, lead, quote, stock count, transfer, adjustment, work order, downtime, inbound message, template, campaign, PR, PO, cost run, scrap, master add, pay adjustment, employee, electricity bill. Expected refusals shown correctly: duplicate party phone, conversion of an unknown bundle.

## PDF and phone preview checks
- Quote, challan and payslip PDFs were rendered to images and checked by eye: layout, totals and right-aligned amounts are correct.
- The read-only phone preview (a snapshot of the admin view) was loaded headlessly: all 54 menu pages and sample detail pages show data with no script errors.

## API smoke checks
All ~60 list resources and all GET endpoints return 200 for admin. Spot checks: meter reading below the previous → 422; follow-up automation for the opted-out customer → BLOCKED; offline replay onto a confirmed shipment → CONFLICT; accounting sync for a customer without tax ID → mapping ERROR.

## Not verified
- Look and feel in a real browser (Chrome, Safari, phone). No screenshots were taken.
- Printing to an actual label printer or PDF; real QR scanning (QR image is illustrative).
- Performance with more than a few users or large data.

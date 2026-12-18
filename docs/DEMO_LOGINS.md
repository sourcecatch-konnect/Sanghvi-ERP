# Demo logins

Click a user on the login screen (no password; demo mode only). Use **Switch user** at the top right to change.
Every permission is enforced by the server, not just hidden in the menu.

| User | Role | Can do | Sites |
|---|---|---|---|
| admin | Admin | Everything, incl. simulator, business date, reset, masters, users, audit | Both |
| supervisor | Plant supervisor | Production, shift close/reopen, corrections, stock approval, maintenance, power, attendance | Both |
| helper | Machine helper | Weighment station only: read scale, create bundle, print/reprint label | Jalgaon (JLG) |
| vrkhelper | Machine helper | Same as helper, for the site-isolation check | Varkhedi (VRK) |
| stores | Stores | GRN, purchase requests/orders, issues, transfers, stock counts | Both |
| dispatch | Dispatch | Shipments, scanning, confirm/cancel, returns | Both |
| management | Management | Read-only across operations, sales, comms, costing; sees attendance but not wages | Both |
| accounts | Accounts | Costing, cost runs, what-if, quote calculator, accounting sync | Both |
| hr | HR / payroll | Attendance, payroll lock/adjust, employees incl. wages | Both |
| sales | Sales | Leads, quotes, orders, quote calculator, margin | Both |
| comms | Communications | Inbox, templates, campaigns, automations, outbox, consent | Both |

Quick checks: `helper` opening **Employees** gets "not allowed"; `management` sees wages as `•••`; `vrkhelper` sees only VRK bundles.

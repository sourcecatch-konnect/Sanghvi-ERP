# Production gaps

What this demo does not have, roughly in the order it would matter for going live.

1. **Real devices**: a local device agent for the actual scale and label printer models (protocol, stability rule, heartbeat). Needs the models and a site visit.
2. **Authentication**: real login (password or SSO), sessions, password reset, MFA for admins. Demo users have no passwords.
3. **Database and hosting**: PostgreSQL, migrations, backups with restore tests, monitoring, private file storage, secrets management. SQLite is fine for the demo only.
4. **Mobile PWA**: installable app with camera QR scanning and a real offline store. The demo simulates offline in the browser.
5. **Documents**: Excel exports, label template versions, e-invoice / e-way bill formats, company letterhead. The demo has plain PDF quotes, challans and payslips plus CSV export.
6. **Channels**: WhatsApp Business / email / SMS provider accounts, approved templates, webhooks, rate limits.
7. **Accounting**: the client's accounting product, mappings for customers, items and tax codes.
8. **Statutory rules**: PF, ESI, tax and overtime rules confirmed by the client's payroll adviser. Demo rates are illustrative.
9. **Planning tools**: production scheduling board, suggested reorder quantities, holiday calendar.
10. **Data migration**: import and validation of the client's workbook history and opening balances.
11. **Load and security testing**: real concurrency on PostgreSQL, penetration test, audit export controls.

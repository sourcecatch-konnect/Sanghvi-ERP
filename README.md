# Sanghavi ERP — interactive demo

A self-contained, clickable demo of the Sanghavi manufacturing ERP (Projects A, B and C) with fictional data,
simulated scales, printers and messaging channels. Nothing is sent outside your machine.

## Run it

Needs Python 3.10+ only. No pip installs, no accounts, no internet.

```
python3 -m app.seed          # build a fresh demo database (data/demo.sqlite3)
python3 server.py            # http://127.0.0.1:8080
```

Open http://127.0.0.1:8080, pick a demo user, then open **Overview → Guided walkthrough**.
Change the port with `PORT=8091 python3 server.py`. The server listens on 127.0.0.1 only.

```
python3 -m unittest discover tests -v   # 17 core-flow tests
```

Reset: log in as **admin → Administration → Demo control → Reset demo data** (type RESET), or rerun `python3 -m app.seed`.

## What's inside

| Path | What |
|---|---|
| `server.py` | HTTP server, auth, idempotent POSTs, CSV export, offline replay, reset |
| `app/db.py` | SQLite schema (WAL), transactions, audit |
| `app/services.py` | Project A: scale/printer simulator, bundles, labels, stock ledger, dispatch, returns, shift close, outbox |
| `app/services_bc.py` | Projects B and C: procurement, batches, BOM, scrap, costing, machines, power, payroll, CRM, quotes, comms |
| `app/api.py` | Roles, site isolation, list resources, endpoint registry |
| `app/pdf.py` | Quote, delivery challan and payslip PDFs (built-in writer, no libraries) |
| `app/seed.py` | Two sites, 7 machines, 14 products, ~230 bundles, 67 batches, payroll, quotes, conversations |
| `static/` | Single-page UI (no build step) |
| `tests/test_core.py` | Core-flow tests |

## PDFs
- **Quote**: Sales → Quotes → open a quote → *Quote PDF*
- **Delivery challan**: Dispatch → Shipments → open a shipment → *Challan PDF*
- **Payslips**: People & Payroll → Payroll → *All payslips PDF*, or *Payslip* on one row (HR and admin only)

## Docs

- [Walkthrough with sample IDs](docs/WALKTHROUGH.md)
- [Demo logins](docs/DEMO_LOGINS.md)
- [Coverage matrix](docs/DEMO_COVERAGE.md)
- [Assumptions](docs/DEMO_ASSUMPTIONS.md)
- [Architecture, data model and adapter contracts](docs/ARCHITECTURE.md)
- [Test results](docs/TEST_RESULTS.md)
- [Production gaps](docs/PRODUCTION_GAPS.md)
- [Planning dossier (SOP lite)](docs/PLANNING_DOSSIER.md)

## Safety

- Demo mode (`SANGHAVI_DEMO_MODE=1`, the default) enables the simulator and the `demo-*` tokens. With `SANGHAVI_DEMO_MODE=0` both are refused and reset is disabled.
- No secrets are stored. No real people, phone numbers or emails. No external calls of any kind.
- Not for public deployment.

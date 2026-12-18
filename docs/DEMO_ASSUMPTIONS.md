# Demo assumptions

- **Data is fictional.** Company names end in "(demo)"; phone numbers use the +91-90000-xxxxx range; no real people.
- **Two sites** (Jalgaon, Varkhedi), 7 machines, 14 products across flat, hydro, lateral and dripper families.
- **Business date** is a stored demo date (15 Dec 2026), changeable from Demo control, so reports look "live".
- **Scales and printers are simulated** per device (STABLE / UNSTABLE / DISCONNECTED, printer failure toggle). Every reading is labelled SIMULATED SCALE and has a capture ID; a capture must be fresh (≤120 s), stable and unused.
- **Labels**: the QR picture is an illustrative pattern, not a scannable QR; the exact payload text is printed under it. Neither contains weight.
- **Serialized vs quantity stock**: bundles are tracked one by one in the bundle registry; raw materials and loose items use the quantity ledger. Bundles never also appear in the quantity ledger.
- **Conversion / rework**: target bundle weights are typed by a supervisor as a re-weighment stand-in. Production would take them from the scale.
- **Costing**: material rates, electricity tariff, labour and overhead rates are illustrative dated rates. Standard cost uses the approved recipe; actual cost uses the period's issues, metered kWh, attendance and scrap.
- **Tax and payroll rules** are simplified and illustrative (weekly Sun–Fri for daily-wage staff, monthly for salaried; overtime at 1.5×, night allowance, illustrative PF/ESI for salaried staff, advances as deductions). Not statutory advice.
- **Messaging** (WhatsApp, email, SMS, web chat) is simulated: messages go to an outbox and get simulated provider IDs and delivery states. Nothing is sent.
- **Accounting sync** is simulated with idempotency keys and a mapping-error example; no accounting product is contacted.
- **Offline** is simulated in the browser: scans are queued in local storage with their own keys and replayed on reconnect.
- **Workbook values** in the brief are examples; the demo recalculates from transactions rather than copying cached figures.

/* Pages. Each page reads from and writes to the server; the browser never computes a total that is saved. */
const B = () => S.boot;
const prodOpts = (f = () => true, blank = true) => opts(B().products.filter(f), 'id', p => `${p.sku} · ${p.name}`, blank);
const matOpts = () => opts(B().materials || [], 'id', m => `${m.code} · ${m.name} (${m.unit})`);
const whOpts = (kind) => opts((B().warehouses || []).filter(w => w.site_id === S.site && (!kind || w.kind === kind)), 'id', 'code');
const custOpts = () => opts((B().parties || []).filter(p => p.is_customer), 'id', p => `${p.code} · ${p.name}`);
const suppOpts = () => opts((B().parties || []).filter(p => p.is_supplier), 'id', p => `${p.code} · ${p.name}`);
const empOpts = () => opts((B().employees || []).filter(e => e.site_id === S.site), 'id', e => `${e.code} · ${e.name}`);
const machOpts = () => opts(siteMachines(), 'id', m => `${m.code} · ${m.name}`);
const shiftOpts = () => opts(B().shifts, 'code', 'name', false);
const reasonOpts = kind => opts(B().reasons.filter(r => !kind || r.kind === kind), 'label', 'label');
const today = () => S.me.biz_date;
const back7 = () => { const d = new Date(today()); d.setDate(d.getDate() - 6); return d.toISOString().slice(0, 10); };
const link = (h, t) => `<a href="#/${h}">${esc(t)}</a>`;

/* ------------------------------------------------------------------ Overview */
PAGES.dashboard = async (el, p) => {
  const shift = p.shift || '';
  const d = await get('dashboard', { site: S.site, date: p.date || today(), shift });
  const pr = d.production;
  el.innerHTML = head('Dashboard', `Live from the database · refreshed ${esc(d.refreshed_at)} · business date ${esc(d.biz_date)}`,
    `<label class="mut">Shift <select id="dsh"><option value="">Both</option>${shiftOpts()}</select></label><button class="btn sec" onclick="route()">${ico('arrows-clockwise')} Refresh</button>`) +
    `<div class="grid">
      ${kpi('Bundles today', fmt(pr.bundles), link('bundles', 'Bundle registry'), 'qr-code')}
      ${kpi('Accepted kg', fmt(pr.accepted_kg), 'weighed on the simulated scale', 'scales')}
      ${kpi('Rejected kg', fmt(pr.rejected_bundle_kg + pr.process_rejection_kg), 'bundles + process scrap', 'warning')}
      ${kpi('Open exceptions', d.open_exceptions, link('exceptions', 'Review'), 'warning')}
      ${kpi('Dispatched (7 days)', `${d.dispatch_7d.b} bundles`, `${d.dispatch_7d.n} shipments`, 'truck')}
      ${kpi('Production MTD', fmt(d.production_kg_mtd, 0) + ' kg', 'month to date', 'factory')}
      ${kpi('Electricity today', fmt(d.electricity_today_kwh, 0) + ' kWh', link('power', 'Reconcile'), 'lightning')}
      ${kpi('People present', d.people_present, 'shift attendance', 'users')}
      ${kpi('Data health', `${d.data_health.count} issues`, `${d.data_health.errors} errors · ${link('health', 'open')}`, 'shield-check')}
      ${d.legacy_estimated_kg ? kpi('Legacy stock (est.)', fmt(d.legacy_estimated_kg) + ' kg', 'opening balance, not bundle-level', 'package') : ''}
      ${d.cost ? kpi(`Cost/kg ${d.cost.product}`, `${inr(d.cost.actual_per_kg)}`, `standard ${inr(d.cost.standard_per_kg)} · variance ${fmt(d.cost.variance_pct)}% · ${link('costing', 'details')}`, 'currency-inr') : ''}
      ${d.labour_week ? kpi('Labour this week', d.labour_week.gross != null ? inr(d.labour_week.gross) : 'restricted', `${d.labour_week.employees} employees`, 'users') : ''}
    </div>
    <div class="two">
      <div class="card dv-reveal">
        <div class="card-head"><h2>3D Plant Floor Telemetry</h2><span class="badge b-sim">Interactive 3D Twin</span></div>
        <div class="twin-wrap">
          <div class="twin-canvas" id="ftwin"></div>
          <div class="twin-overlay"><span class="twin-chip">${esc(B().sites.find(s => s.id === S.site)?.name || 'Plant')}</span><span class="twin-chip">Hover bay to inspect</span></div>
          <div class="twin-tooltip" id="ftip"><span>Loading machine telemetry…</span></div>
        </div>
      </div>
      <div class="card dv-reveal">
        <div class="card-head"><h2>7-Day Output &amp; Utilisation</h2><span class="badge">${esc(shift || 'All shifts')}</span></div>
        <div class="chart-box" id="dprodchart"></div>
      </div>
    </div>
    <div class="two">
      <div class="card dv-reveal"><div class="card-head"><h2>Production by machine (${esc(shift || 'both shifts')})</h2></div>${tbl(d.by_machine)}</div>
      <div class="card dv-reveal"><div class="card-head"><h2>Finished stock by location</h2></div><div class="chart-box" id="dstockchart" style="min-height:220px;margin-bottom:10px"></div>${tbl(d.stock_by_location)}<p class="mut" style="margin-top:8px">Raw material alerts: ${d.raw_material_alerts.length ? d.raw_material_alerts.map(a => esc(a.ref)).join(', ') : 'none'}</p></div>
    </div>
    <div class="card dv-reveal"><div class="card-head"><h2>Machine utilisation, last 7 days</h2></div>${tbl(d.machine_utilisation_7d, ['machine', 'working_days', 'capacity_kg', 'actual_kg', 'utilisation_pct', 'rejection_pct', 'downtime_min', ['missing_entry_days', 'missing entry days', v => esc((v || []).join(', '))], 'status'])}</div>`;

  $('#dsh').value = shift;
  $('#dsh').onchange = e => location.hash = '#/dashboard?shift=' + e.target.value;

  window.SGCharts?.renderDashboardCharts($('#dprodchart'), $('#dstockchart'), d);
  window.SG3D?.mountFactoryTwin($('#ftwin'), d.machine_utilisation_7d, m => {
    const tip = $('#ftip');
    if (!tip || !m) return;
    tip.innerHTML = `<b>${esc(m.machine)}</b><span>Actual: <b>${fmt(m.actual_kg)} kg</b></span><span>Util: <b>${fmt(m.utilisation_pct)}%</b></span><span>Reject: <b>${fmt(m.rejection_pct)}%</b></span><span>Downtime: <b>${fmt(m.downtime_min)}m</b></span>${badge(m.status)}`;
  });
};

PAGES.walkthrough = async el => {
  const sc = [
    ['1 · Weigh and dispatch', [['helper', 'Open Weighment station, pick M01 and a flat product, read the simulated scale and print a bundle.', 'station'],
      ['helper', 'Open the bundle from the result. The label preview has no weight; the QR holds only ID, machine, date, shift and serial.', 'bundles'],
      ['dispatch', 'Shipments: create a shipment for SO-00002, scan the new ID, then scan it again (blocked as a duplicate).', 'shipments'],
      ['dispatch', 'Confirm the shipment. It locks, stock changes and the shift report and dashboard update.', 'shipments'],
      ['dispatch', 'Try to scan the same bundle on another shipment: rejected because it is already dispatched.', 'shipments']]],
    ['2 · Manufacturing and costing', [['stores', 'Purchase orders: open PO-00002 and post a goods receipt with a lot number.', 'pos'],
      ['stores', 'Material issue: issue HDPE to the running batch, then record consumption.', 'mattxn'], ['supervisor', 'Batches: record coating mix, output and scrap, then complete the batch. See material in progress per material.', 'batches'],
      ['accounts', 'Standard vs actual: compare cost per kg, then run a what-if with a higher HDPE rate.', 'costing'], ['accounts', 'Locked cost runs and the approved recipe stay unchanged by the what-if.', 'costruns']]],
    ['3 · Workforce and utilities', [['hr', 'Attendance: mark today with overtime, then Payroll: review the open week and lock it.', 'attendance'],
      ['supervisor', 'Meter readings: add a reading for VRK-MAIN (missing today). Bill reconciliation: JLG November is 6% off.', 'meters'],
      ['supervisor', 'Downtime: log a stoppage, then Machine performance shows the change and the missing-entry days.', 'downtime'],
      ['management', 'Management sees payroll totals, but wages show as hidden. HR sees them.', 'payroll']]],
    ['4 · Sales and communications', [['comms', 'Inbox: inject a WhatsApp enquiry, assign it and create a lead from it.', 'inbox'],
      ['sales', 'Quotes: prepare a quote for the lead and send it on simulated WhatsApp; check delivery in Outbox.', 'quotes'],
      ['sales', 'Accept the quote: an order is created and stock reserved. Dispatch part of it as in scenario 1.', 'orders'],
      ['comms', 'Automations: run the follow-up. Then type STOP from the contact; the next marketing send is blocked.', 'automations']]],
    ['5 · Exception handling', [['admin', 'System control: set M01 scale to DISCONNECTED; the station refuses to read or print.', 'demo'],
      ['admin', 'Turn printer failure on, print a bundle, then retry the same job ID once the printer is back.', 'station'],
      ['dispatch', 'Concurrent scan: the automated test fires two scans at once and only one wins (see TEST_RESULTS.md).', 'shipments'],
      ['stores', 'Stock counts: count a material at a cutoff, then a supervisor approves the variance with a reason.', 'stocktakes'],
      ['dispatch', 'Tick "Simulate offline", queue scans on a draft shipment, untick to replay. Conflicts are listed.', 'shipments']]]];
  el.innerHTML = head('Guided walkthrough', 'Five scenarios from the brief. Each step names the role to sign in as. Reset environment data from System control (admin) to start clean.') +
    sc.map(([t, steps]) => `<div class="card dv-reveal"><div class="card-head"><h2>${t}</h2><span class="badge">${steps.length} steps</span></div><ol class="steps">${steps.map(([r, s, pg]) => `<li><span class="badge">${r}</span> ${esc(s)} ${S.me.role === r || r === 'admin' && S.me.role === 'admin' ? link(pg, 'Open') : `<a href="#" onclick="login('${r}');return false">Sign in as ${r}</a>`}</li>`).join('')}</ol></div>`).join('') +
    `<div class="card dv-reveal"><div class="card-head"><h2>Sample IDs</h2></div><p>Orders <span class="mono">SO-00001</span> (partly dispatched), <span class="mono">SO-00002</span> (open), <span class="mono">SO-00003</span> (Varkhedi). Shipments <span class="mono">SHP-00001/2</span> (confirmed, locked). POs <span class="mono">PO-00001</span> (partly received), <span class="mono">PO-00002</span> (open). Quotes <span class="mono">QT-00001..4</span>. Opted-out contact: Sahyadri (<span class="mono">CUS-00003</span>). Accounting sync error: <span class="mono">SHP-00002</span> (customer without tax ID).</p></div>`;
};

/* ------------------------------------------------------------------ Weighment & labels */
function qrGrid(text) {
  let h = 0; const cells = [];
  for (let i = 0; i < 441; i++) {
    h = (h * 31 + text.charCodeAt(i % text.length) + i) >>> 0;
    const r = Math.floor(i / 21), c = i % 21;
    const finder = (r < 7 && c < 7) || (r < 7 && c > 13) || (r > 13 && c < 7);
    cells.push(finder ? ((r % 6 === 0 || c % 6 === 0 || (r > 1 && r < 5 && c > 1 && c < 5) || (c > 13 && (c - 14) % 6 === 0) || (r > 13 && (r - 14) % 6 === 0)) ? 1 : 0) : (h >> 7) & 1);
  }
  return `<div class="qr" title="Illustrative QR pattern. Payload shown below.">${cells.map(x => `<i class="${x ? 'k' : ''}"></i>`).join('')}</div>`;
}
function labelHtml(lb) {
  return `<div class="label"><div style="display:flex;justify-content:space-between;align-items:center"><b>SANGHAVI</b><span class="mut">${esc(lb.product)}</span></div>${qrGrid(lb.qr_payload)}<div style="font-size:17px;font-weight:700">${esc(lb.uid)}</div>
  <div style="font-size:12px">${esc(lb.machine)} · ${esc(lb.date)} · ${esc(lb.shift)} · #${esc(lb.serial)}</div><div class="mut" style="font-size:11px;margin-top:4px;word-break:break-all">QR: ${esc(lb.qr_payload)}</div><div class="mut" style="font-size:11px">No weight is printed or encoded.</div></div>`;
}

PAGES.station = async (el, p) => {
  const ms = siteMachines(); const mid = +(p.m || localStorage.stM || (ms[0] || {}).id);
  if (!ms.length) { el.innerHTML = '<div class="card">No machines at this site.</div>'; return; }
  const st = await get('station', { machine_id: mid }); const m = ms.find(x => x.id === mid) || ms[0];
  const prods = B().products.filter(x => x.tracking === 'SERIAL' && (x.permitted_machines || '').split(',').includes(m.code));
  const sc = st.scale;
  el.innerHTML = head('Weighment station', 'Weight comes only from a fresh, stable reading of the machine\'s scale. Manual weight entry does not exist.',
    `<span class="badge b-sim">${ico('scales')} SIMULATED SCALE</span>`) +
    `<div class="two">
      <div class="card">
        <div class="row">
          <label>Machine<select id="sm">${machOpts()}</select></label>
          <label>Product<select id="sp">${opts(prods, 'id', x => `${x.sku} (std ${x.std_wt} kg)`, false)}</select></label>
          <label>Shift<select id="ss">${shiftOpts()}</select></label>
          <label>Operator<input id="so" value="${esc(S.me.name)}"></label>
        </div>
        <p style="margin:12px 0 4px">Scale <span class="mono">${esc(sc?.code)}</span> · ${badge(sc?.status)} ${badge(sc?.mode)} · printer <span class="mono">${esc(st.printer?.code)}</span></p>
        <div class="scale-console">
          <div>
            <div class="mut" style="font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:#8ab4b0">Live Scale Output</div>
            <div class="big" id="sw">— kg</div>
            <div class="mut" id="si" style="color:#a9c4c2;font-size:12.5px;margin-top:6px">Press Read scale. A reading older than 120 seconds, unstable or already used cannot make a bundle.</div>
          </div>
          <div class="coil-stage" id="coil3d" title="3D Bundle Coil Twin"></div>
        </div>
        <div class="row" style="margin-top:10px">
          <button class="btn sec" id="sr">${ico('scales')} Read scale</button>
          <button class="btn" id="sb" disabled>${ico('printer')} Create bundle &amp; print label</button>
        </div>
        <div id="sres" style="margin-top:14px"></div>
      </div>
      <div class="card">
        <div class="card-head"><h2>Recent print jobs</h2></div>
        ${tbl(st.jobs, ['job_no', 'uid', 'kind', 'status', 'attempts'], { act: j => j.status === 'FAILED' ? `<button class="btn sm" data-retry="${j.id}">Retry same job</button>` : '' })}
        <h2>Recent bundles</h2>
        ${tbl(st.recent, [['uid', 'uid', v => link('bundles?uid=' + v, v)], 'status', 'prod_date', 'shift'])}
      </div>
    </div>`;

  $('#sm').value = m.id;
  $('#sm').onchange = e => { localStorage.stM = e.target.value; location.hash = '#/station?m=' + e.target.value; };
  window.SG3D?.mountCoilPreview($('#coil3d'), sc?.mode || 'STABLE');

  let cap = null;
  $('#sr').onclick = async () => {
    try {
      const r = await api('station/read', { device_id: sc.id });
      cap = r;
      $('#sw').textContent = fmt(r.weight) + ' kg';
      $('#si').innerHTML = `${badge(r.stable ? 'STABLE' : 'UNSTABLE')} capture <span class="mono">${esc(r.capture_id)}</span> at ${esc(r.ts)} · ${esc(r.source)}`;
      $('#sb').disabled = !r.stable;
      window.SG3D?.setCoilState(r.stable ? 'STABLE' : 'UNSTABLE');
    } catch (e) {
      cap = null;
      $('#sw').textContent = '— kg';
      $('#si').innerHTML = `<span class="err">${esc(e.message)}</span>`;
      $('#sb').disabled = true;
      window.SG3D?.setCoilState('DISCONNECTED');
    }
  };
  $('#sb').onclick = async () => {
    $('#sb').disabled = true;
    try {
      const r = await act('station/bundle', { machine_id: m.id, product_id: +$('#sp').value, capture_id: cap.capture_id, shift: $('#ss').value, operator: $('#so').value });
      window.SG3D?.pulseCoil();
      $('#sres').innerHTML = `<p>${badge(r.bundle.status)} Bundle ${link('bundles?uid=' + r.bundle.uid, r.bundle.uid)} · ${fmt(r.bundle.weight)} kg · print job <span class="mono">${esc(r.job.job_no)}</span> ${badge(r.job.status)}</p>${r.exception ? `<p class="banner">${esc(r.exception)}</p>` : ''}${labelHtml(r.label)}`;
      cap = null;
    } catch (e) { $('#sres').innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  };
  el.querySelectorAll('[data-retry]').forEach(b => b.onclick = async () => { await act('print/retry', { job_id: +b.dataset.retry }, 'Retried the same print job'); route(); });
};

PAGES.bundles = async (el, p) => {
  if (p.uid) {
    const b = await get('bundle', { uid: p.uid });
    el.innerHTML = head('Bundle ' + b.uid, `${esc(b.product)} · ${esc(b.machine)} · source ${esc(b.source)}${b.parent_uid ? ' · from ' + esc(b.parent_uid) : ''}`, `<a class="btn sec" href="#/bundles">All bundles</a>`) +
      `<div class="two"><div class="card">${kv(b, ['status', 'weight', 'std_wt', 'location', 'prod_date', 'shift', 'serial', 'device', 'operator', 'shipment'])}
      <div class="row" style="margin-top:12px">${can('weigh', 'supervise') ? `<button class="btn sec" id="brp">${ico('printer')} Reprint label</button>` : ''}${can('supervise') && b.valid_next.length ? `<select id="bto">${b.valid_next.map(s => `<option>${s}</option>`).join('')}</select><button class="btn" id="bst">Change status</button>` : ''}
      ${can('dispatch', 'supervise') && b.status === 'DISPATCHED' ? '<button class="btn sec" id="bret">Record customer return</button>' : ''}</div></div>
      <div class="card"><div class="card-head"><h2>Label (reprints use the same ID)</h2></div>${labelHtml(b.label)}</div></div>
      <div class="card"><div class="card-head"><h2>History</h2></div>${tbl(b.events)}<h2>Print jobs</h2>${tbl(b.print_jobs, ['job_no', 'kind', 'status', 'attempts', 'reason', 'created_at'])}${b.children.length ? '<h2>Converted into</h2>' + tbl(b.children) : ''}</div>`;
    $('#brp') && ($('#brp').onclick = () => formModal('Reprint label', [['reason', 'Reason', 'select', reasonOpts('REPRINT'), 1]], v => act('bundle/reprint', { uid: b.uid, ...v }, 'Reprint queued. No new stock was created.')));
    $('#bst') && ($('#bst').onclick = () => formModal('Change status to ' + $('#bto').value, [['reason', 'Reason', 'text', '', 1]], v => act('bundle/status', { uid: b.uid, to: $('#bto').value, ...v }, 'Status changed')));
    $('#bret') && ($('#bret').onclick = () => formModal('Customer return', [['reason', 'Reason', 'text', '', 1]], v => act('return/create', { uid: b.uid, ...v }, 'Return recorded, pending inspection')));
    return;
  }
  el.innerHTML = head('Bundle registry', 'One row per physical bundle. Search by ID or SKU.', `<label>Open by ID<input id="buid" placeholder="JLG-M01-…"></label>`) + '<div id="lp"></div>';
  $('#buid').onkeydown = e => { if (e.key === 'Enter') location.hash = '#/bundles?uid=' + e.target.value.trim(); };
  await listPage($('#lp', el), { res: 'bundles', onRow: r => location.hash = '#/bundles?uid=' + r.uid, cols: ['uid', 'sku', 'machine', 'prod_date', 'shift', 'weight', 'status', 'location', 'source'] });
};
PAGES.printjobs = simpleList('Print jobs', 'Failed jobs keep their ID; retry reuses it. Reprints are separate jobs for the same bundle.', { res: 'print_jobs',
  rowAct: r => r.status === 'FAILED' && can('weigh', 'supervise') ? `<button class="btn sm" onclick="act('print/retry',{job_id:${r.id}},'Retried').then(route)">Retry</button>` : '' });
PAGES.readings = simpleList('Scale readings', 'Every capture from the simulated scale, and which bundle used it (each capture can be used once).', { res: 'readings' });
PAGES.exceptions = simpleList('Exceptions', 'Weight tolerance, missing data and other items that block shift close until resolved.', { res: 'exceptions',
  rowAct: r => r.status === 'OPEN' && can('supervise') ? `<button class="btn sm" data-x="${r.id}">Resolve</button>` : '',
  rowBind: el => el.querySelectorAll('[data-x]').forEach(b => b.onclick = () => formModal('Resolve exception', [['resolution', 'Resolution', 'textarea', '', 1]], v => act('exception/resolve', { id: +b.dataset.x, ...v }, 'Resolved'))) });

PAGES.shift = async (el, p) => {
  const date = p.date || today(), shift = p.shift || 'DAY';
  const r = await get('shift_report', { site: S.site, date, shift });
  el.innerHTML = head('Shift report & close', 'Totals come from bundle and scrap records. Closing is blocked while exceptions or print jobs are open.',
    `<label>Date<input type="date" id="shd" value="${date}"></label><label>Shift<select id="shs">${shiftOpts()}</select></label><button class="btn sec" onclick="print()">${ico('printer')} Print / PDF</button>`) +
    `<div class="card">${kv(r.totals)}<p>Close status: ${r.close ? badge(r.close.status) + ' by ' + esc(r.close.closed_by) + (r.close.reopen_reason ? ' · reopened: ' + esc(r.close.reopen_reason) : '') : badge('OPEN')}</p>
    <div class="row noprint">${can('supervise') ? `<button class="btn" id="shc">Close shift</button><button class="btn sec" id="shr">Reopen with reason</button>` : ''}</div></div>
    <div class="card"><div class="card-head"><h2>By machine</h2></div>${tbl(r.machines)}<h2>Open exceptions</h2>${tbl(r.open_exceptions, ['kind', 'ref', 'detail', 'status'], { empty: 'None' })}<h2>Pending print jobs</h2>${tbl(r.pending_print_jobs, null, { empty: 'None' })}</div>`;
  $('#shs').value = shift; const go = () => location.hash = `#/shift?date=${$('#shd').value}&shift=${$('#shs').value}`; $('#shd').onchange = go; $('#shs').onchange = go;
  $('#shc') && ($('#shc').onclick = async () => { await act('shift/close', { site_id: S.site, biz_date: date, shift }, 'Shift closed'); route(); });
  $('#shr') && ($('#shr').onclick = () => formModal('Reopen shift', [['reason', 'Reason', 'text', '', 1]], v => act('shift/reopen', { site_id: S.site, biz_date: date, shift, ...v }, 'Shift reopened')));
};

/* ------------------------------------------------------------------ Inventory */
PAGES.inventory = async el => {
  const d = await get('inventory', { site: S.site });
  el.innerHTML = head('Stock summary', 'Bundled finished goods are counted by bundle (no ledger double count). Raw material, WIP, dripper output and scrap are quantity ledger balances.') +
    `<div class="card"><div class="card-head"><h2>Finished goods by bundle</h2></div>${tbl(d.serialized)}</div><div class="card"><div class="card-head"><h2>Quantity stock by location</h2></div>${tbl(d.quantity, ['item', 'warehouse', 'kind', 'qty', 'unit', ['estimated', 'estimated', v => v ? badge('ESTIMATED') : '']])}</div>`;
};
PAGES.ledger = simpleList('Stock ledger', 'Posted entries are never edited. Corrections are reversals with a reason.', { res: 'stock_moves',
  actions: [{ label: 'Adjustment', perm: 'supervise', fn: () => formModal('Stock adjustment', [['warehouse_id', 'Location', 'select', whOpts(), 1], ['item_id', 'Material', 'select', matOpts(), 1], ['qty', 'Quantity (+/-)', 'number', '', 1], ['reason', 'Reason', 'select', reasonOpts('ADJUSTMENT'), 1]], v => act('inv/adjust', { ...v, item_type: 'MAT', site_id: S.site }, 'Adjustment posted')) }],
  rowAct: r => can('supervise') && !r.reversal_of && r.doc_type !== 'REVERSAL' ? `<button class="btn sm sec" data-rv="${r.id}">Reverse</button>` : '',
  rowBind: el => el.querySelectorAll('[data-rv]').forEach(b => b.onclick = () => formModal('Reverse ledger entry', [['reason', 'Reason', 'text', '', 1]], v => act('inv/reverse', { id: +b.dataset.rv, ...v }, 'Reversal posted'))) });
PAGES.transfers = simpleList('Transfers', 'Moves between locations post out and in together.', { res: 'transfers',
  actions: [{ label: 'New transfer', perm: 'stores', fn: () => formModal('Transfer material', [['from_wh', 'From', 'select', whOpts(), 1], ['to_wh', 'To', 'select', whOpts(), 1], ['item_id', 'Material', 'select', matOpts(), 1], ['qty', 'Quantity', 'number', '', 1]], v => act('inv/transfer', { ...v, item_type: 'MAT', site_id: S.site }, 'Transferred')) }] });
PAGES.stocktakes = simpleList('Stock counts', 'Count against the book balance at a cutoff; variances post only after approval with a reason, dated at the cutoff.', { res: 'stocktakes',
  actions: [{ label: 'New count', perm: ['stores', 'supervise'], fn: () => formModal('Count stock', [['warehouse_id', 'Location', 'select', whOpts(), 1], ['item_id', 'Material', 'select', matOpts(), 1], ['cutoff', 'Cutoff date', 'date', today(), 1], ['physical', 'Physical quantity', 'number', '', 1]], v => act('inv/stocktake', { ...v, item_type: 'MAT', site_id: S.site }, 'Count recorded')) }],
  rowAct: r => r.status === 'PENDING_APPROVAL' && can('supervise') ? `<button class="btn sm" data-ap="${r.id}">Approve variance</button>` : '',
  rowBind: el => el.querySelectorAll('[data-ap]').forEach(b => b.onclick = () => formModal('Approve variance', [['reason', 'Reason', 'select', reasonOpts('ADJUSTMENT'), 1]], v => act('inv/stocktake-approve', { id: +b.dataset.ap, ...v }, 'Variance posted'))) });
PAGES.returns = simpleList('Returns inspection', 'Returned bundles wait here until inspected: back to stock, damaged or rejected.', { res: 'returns',
  rowAct: r => r.status === 'PENDING_INSPECTION' && can('supervise', 'stores') ? `<button class="btn sm" data-in="${r.id}">Inspect</button>` : '',
  rowBind: el => el.querySelectorAll('[data-in]').forEach(b => b.onclick = () => formModal('Inspect return', [['outcome', 'Outcome', 'select', '<option>AVAILABLE</option><option>DAMAGED</option><option>REJECTED</option>', 1], ['note', 'Note', 'text', '', 1]], v => act('return/inspect', { id: +b.dataset.in, ...v }, 'Inspection recorded'))) });

/* ------------------------------------------------------------------ Dispatch */
PAGES.shipments = async (el, p) => {
  if (p.id) return shipmentPage(el, +p.id);
  el.innerHTML = head('Shipments & scanning', 'Create a shipment for an order, then scan bundle IDs onto it.') + '<div id="lp"></div>';
  const orders = (await get('list/orders', { site: S.site, size: 100 })).rows.filter(o => ['OPEN', 'PARTIAL', 'CONFIRMED'].includes(o.status));
  await listPage($('#lp', el), { res: 'shipments', onRow: r => location.hash = '#/shipments?id=' + r.id,
    actions: [{ label: 'New shipment', perm: 'dispatch', fn: () => formModal('New shipment', [['order_id', 'Order', 'select', opts(orders, 'id', o => `${o.no} · ${o.customer} (${o.status})`), 1], ['vehicle', 'Vehicle', 'text', '', 1], ['challan', 'Challan no.', 'text']],
      async v => { const s = await act('ship/create', v, 'Shipment created'); setTimeout(() => location.hash = '#/shipments?id=' + s.id, 50); }) }] });
};
async function shipmentPage(el, id) {
  const s = await get('shipment', { id }); const draft = s.status === 'DRAFT';
  const picks = draft ? await get('pick_list', { id }) : [];
  el.innerHTML = head(`Shipment ${s.no}`, `${esc(s.order_no)} · ${esc(s.customer)} · vehicle ${esc(s.vehicle)} · ${badge(s.status)}`, `<a class="btn sec" href="#/shipments">All shipments</a><button class="btn" onclick="pdfOpen('challan',{id:${s.id}})">${ico('file-pdf')} Challan PDF</button><button class="btn sec" onclick="print()">${ico('printer')} Print page</button>`) +
    (draft && can('dispatch') ? `<div class="card noprint"><div class="row"><label>Scan or type bundle ID<input id="scan" size="32" autofocus placeholder="JLG-M01-…"></label><button class="btn" id="sgo">${ico('qr-code')} Add</button>
      ${S.offline ? `<span class="badge b-warn">Offline: scans are queued locally (${S.queue.length})</span>` : ''}</div><div id="smsg" class="mut" style="margin-top:6px"></div></div>` : '') +
    `<div class="two"><div class="card"><div class="card-head"><h2>Loaded: ${s.count} bundles · ${fmt(s.total_kg)} kg</h2></div>${tbl(s.lines, ['uid', 'sku', 'weight', 'status'], { act: l => draft && can('dispatch') ? `<button class="btn sm sec" data-rm="${esc(l.uid)}">Remove</button>` : '' })}
      <div class="row noprint" style="margin-top:12px">${draft && can('dispatch') ? `<button class="btn" id="scf">${ico('check-circle')} Confirm &amp; lock</button><button class="btn red" id="scx">Cancel shipment</button>` : ''}</div></div>
    <div class="card"><div class="card-head"><h2>Order lines</h2></div>${tbl(s.order_lines)}${draft ? '<h2>Pick list (oldest first)</h2>' + picks.map(pk => `<p><b>${esc(pk.sku)}</b> open ${fmt(pk.open_qty)} · available ${pk.available}<br><span class="mut mono" style="font-size:12px">${pk.oldest_first.map(b => esc(b.uid)).join(', ') || 'none'}</span></p>`).join('') : ''}</div></div>`;
  const add = async () => {
    const uid = $('#scan').value.trim().toUpperCase(); if (!uid) return; $('#scan').value = '';
    if (S.offline) { S.queue.push({ uuid: uuid(), kind: 'scan', shipment_id: id, uid }); localStorage.queue = JSON.stringify(S.queue); $('#smsg').textContent = `Queued ${uid} offline. Untick "Simulate offline" to sync.`; render(); return; }
    try { await act('ship/scan', { shipment_id: id, uid }); route(); } catch (e) { $('#smsg').innerHTML = `<span class="err">${esc(e.message)}</span>`; }
  };
  if ($('#sgo')) { $('#sgo').onclick = add; $('#scan').onkeydown = e => e.key === 'Enter' && add(); }
  el.querySelectorAll('[data-rm]').forEach(b => b.onclick = async () => { await act('ship/remove', { shipment_id: id, uid: b.dataset.rm }, 'Removed'); route(); });
  $('#scf') && ($('#scf').onclick = async () => { if (!confirm(`Confirm ${s.count} bundles and lock ${s.no}? This cannot be edited afterwards.`)) return; await act('ship/confirm', { shipment_id: id }, 'Shipment confirmed and locked. Customer notified on simulated WhatsApp.'); route(); });
  $('#scx') && ($('#scx').onclick = () => formModal('Cancel shipment', [['reason', 'Reason', 'text', '', 1]], v => act('ship/cancel', { shipment_id: id, ...v }, 'Cancelled; bundles back to available')));
}
PAGES.orders = async (el, p) => {
  if (p.id) {
    const o = await get('order', { id: p.id });
    el.innerHTML = head(`Order ${o.no}`, `${esc(o.customer)} · ${badge(o.status)} · ${esc(o.order_date)}`, `<a class="btn sec" href="#/orders">All orders</a>${can('sales', 'dispatch') ? '<button class="btn sec" id="ores">Reserve stock</button>' : ''}${can('sales') ? '<button class="btn sec" id="ocx">Cancel open quantity</button>' : ''}`) +
      `<div class="card">${tbl(o.lines, ['sku', 'qty', 'price', 'reserved', 'dispatched', 'cancelled', 'open_qty'])}<h2>Shipments</h2>${tbl(o.shipments, [['no', 'no', (v, r) => link('shipments?id=' + r.id, v)], 'status', 'vehicle', 'challan'])}</div>`;
    $('#ores') && ($('#ores').onclick = async () => { await act('order/reserve', { id: o.id }, 'Reservation refreshed'); route(); });
    $('#ocx') && ($('#ocx').onclick = () => formModal('Cancel open quantity', [['reason', 'Reason', 'text', '', 1]], v => act('order/cancel-open', { id: o.id, ...v }, 'Open quantity cancelled')));
    return;
  }
  await simpleList('Orders', 'Ordered, reserved and dispatched quantities are tracked per line.', { res: 'orders', onRow: r => location.hash = '#/orders?id=' + r.id })(el);
};

/* ------------------------------------------------------------------ Procurement & production */
PAGES.prs = simpleList('Purchase requests', '', { res: 'purchase_requests',
  actions: [{ label: 'New request', perm: ['procure', 'stores'], fn: () => formModal('Purchase request', [['material_id', 'Material', 'select', matOpts(), 1], ['qty', 'Quantity', 'number', '', 1], ['needed_by', 'Needed by', 'date', today()]], v => act('pr/create', { ...v, site_id: S.site }, 'Requested')) }],
  rowAct: r => r.status === 'PENDING_APPROVAL' && can('supervise', 'admin') ? `<button class="btn sm" onclick="act('pr/approve',{id:${r.id}},'Approved').then(route)">Approve</button>` : '' });
PAGES.pos = async (el, p) => {
  if (p.id) {
    const po = await get('po', { id: p.id });
    el.innerHTML = head(`Purchase order ${po.no}`, `${esc(po.supplier)} · ${badge(po.status)}`, `<a class="btn sec" href="#/pos">All POs</a>${can('procure', 'stores') && po.status !== 'CLOSED' ? '<button class="btn" id="grn">Post goods receipt</button>' : ''}`) +
      `<div class="card">${tbl(po.lines, ['code', 'name', 'qty', 'rate', 'received', 'rejected', 'pending', 'unit'])}<h2>Receipts</h2>${tbl(po.grns, ['no', 'challan', 'grn_date', 'status'])}</div>`;
    $('#grn') && ($('#grn').onclick = () => {
      const open = po.lines.filter(l => l.pending > 0);
      formModal('Goods receipt against ' + po.no, [['challan', 'Supplier challan', 'text', '', 1], ...open.flatMap(l => [[`acc_${l.id}`, `${l.code} accepted (pending ${l.pending})`, 'number', l.pending], [`rej_${l.id}`, `${l.code} rejected`, 'number', 0], [`lot_${l.id}`, `${l.code} lot no.`, 'text', `LOT-${Date.now() % 100000}`]])],
        v => act('grn/post', { po_id: po.id, challan: v.challan, lines: open.map(l => ({ po_line_id: l.id, accepted: v['acc_' + l.id] || 0, rejected: v['rej_' + l.id] || 0, lot: v['lot_' + l.id] })) }, 'Receipt posted to stock'));
    });
    return;
  }
  await simpleList('Purchase orders', 'Receipts cannot exceed the pending quantity; rejected quantity never enters stock.', { res: 'purchase_orders', onRow: r => location.hash = '#/pos?id=' + r.id,
    actions: [{ label: 'New PO', perm: 'procure', fn: () => formModal('New purchase order', [['supplier_id', 'Supplier', 'select', suppOpts(), 1], ['material_id', 'Material', 'select', matOpts(), 1], ['qty', 'Quantity', 'number', '', 1], ['rate', 'Rate (₹)', 'number', '', 1]],
      v => act('po/create', { supplier_id: v.supplier_id, site_id: S.site, lines: [{ material_id: v.material_id, qty: v.qty, rate: v.rate }] }, 'PO created')) }] })(el);
};
PAGES.grns = simpleList('Goods receipts', 'One row per received lot.', { res: 'grns', rowAct: r => can('procure', 'stores') ? `<button class="btn sm sec" data-sr='${r.id}'>Return to supplier</button>` : '',
  rowBind: el => el.querySelectorAll('[data-sr]').forEach(b => b.onclick = () => formModal('Return to supplier', [['qty', 'Quantity', 'number', '', 1], ['reason', 'Reason', 'text', '', 1]], v => act('supplier-return/create', { grn_line_id: +b.dataset.sr, ...v }, 'Supplier return posted'))) });
PAGES.srn = simpleList('Supplier returns', 'Accepted material sent back, with a reason. Stock is reduced by a ledger entry.', { res: 'supplier_returns', siteScoped: false });

PAGES.batches = async (el, p) => {
  if (p.id) return batchPage(el, +p.id);
  await simpleList('Batches', 'A batch links machine, product, recipe version, materials and output.', { res: 'batches', onRow: r => location.hash = '#/batches?id=' + r.id,
    actions: [{ label: 'Start batch', perm: ['produce', 'supervise'], fn: () => formModal('Start batch', [['machine_id', 'Machine', 'select', machOpts(), 1], ['product_id', 'Product', 'select', prodOpts(), 1], ['shift', 'Shift', 'select', shiftOpts(), 1], ['target_kg', 'Target kg', 'number', 300, 1], ['operator', 'Operator', 'text', S.me.name]],
      async v => { const b = await act('batch/create', v, 'Batch started'); setTimeout(() => location.hash = '#/batches?id=' + b.id, 50); }) }] })(el);
};
async function batchPage(el, id) {
  const b = await get('batch', { id }); const run = b.status === 'RUNNING';
  el.innerHTML = head(`Batch ${b.no}`, `${esc(b.machine)} · ${esc(b.sku)} · recipe v${b.recipe_version} · ${esc(b.biz_date)} ${esc(b.shift)} · ${badge(b.status)}`, `<a class="btn sec" href="#/batches">All batches</a>`) +
    `<div class="card">${kv(b, ['target_kg', 'bundles', 'bundle_kg', 'output_kg', 'good_qty', 'reject_kg', 'operator'])}
    <div class="row noprint" style="margin-top:10px">${run && can('produce', 'stores') ? '<button class="btn sec" data-k="ISSUE">Issue material</button><button class="btn sec" data-k="CONSUME">Record consumption</button>' : ''}${can('produce', 'stores') ? '<button class="btn sec" data-k="RETURN">Return unused</button>' : ''}
    ${run && can('produce') ? '<button class="btn sec" id="bco">Coating mix</button>' : ''}${run && can('produce', 'supervise') ? '<button class="btn sec" id="bout">Record output / scrap</button><button class="btn" id="bcomp">Complete batch</button>' : ''}</div></div>
    <div class="card"><div class="card-head"><h2>Material reconciliation (standard from recipe vs actual)</h2></div>${tbl(b.materials)}<h2>Coating mix</h2>${tbl(b.coating, null, { empty: 'None recorded' })}<h2>Transactions</h2>${tbl(b.txns, ['no', 'kind', 'code', 'qty', 'unit', 'biz_date', 'actor'])}</div>`;
  el.querySelectorAll('[data-k]').forEach(x => x.onclick = () => formModal(x.textContent, [['material_id', 'Material', 'select', matOpts(), 1], ['qty', 'Quantity', 'number', '', 1]].concat(x.dataset.k === 'ISSUE' ? [['warehouse_id', 'From store', 'select', whOpts('RM'), 0]] : []),
    v => act('mat/txn', { ...v, batch_id: id, kind: x.dataset.k }, 'Posted')));
  $('#bco') && ($('#bco').onclick = () => formModal('Coating mix', [['hdpe', 'HDPE kg', 'number', '', 1], ['lldpe', 'LLDPE kg', 'number', '', 1], ['other', 'Other kg', 'number', 0]], v => act('coating/add', { ...v, batch_id: id }, 'Coating recorded')));
  $('#bout') && ($('#bout').onclick = () => formModal('Output and scrap', [['good_qty', b.tracking === 'QTY' ? 'Good quantity (pcs)' : 'Good qty (bundles come from weighment)', 'number', 0], ['reject_kg', 'Process scrap kg', 'number', 0], ['reason', 'Scrap reason', 'select', reasonOpts('SCRAP')]],
    v => act('batch/output', { ...v, batch_id: id }, 'Recorded')));
  $('#bcomp') && ($('#bcomp').onclick = async () => { await act('batch/complete', { batch_id: id }, 'Batch completed'); route(); });
}
PAGES.mattxn = simpleList('Material issue / consumption', 'Issue moves stock from store to material-in-progress; consumption uses it up; returns go back.', { res: 'material_txns',
  actions: [{ label: 'New transaction', perm: ['produce', 'stores'], fn: async () => {
    const bs = (await get('list/batches', { site: S.site, status: 'RUNNING', size: 100 })).rows;
    formModal('Material transaction', [['batch_id', 'Running batch', 'select', opts(bs, 'id', x => `${x.no} · ${x.machine} · ${x.sku}`), 1], ['kind', 'Type', 'select', '<option>ISSUE</option><option>CONSUME</option><option>RETURN</option>', 1], ['material_id', 'Material', 'select', matOpts(), 1], ['qty', 'Quantity', 'number', '', 1]],
      v => act('mat/txn', v, 'Posted'));
  } }] });
PAGES.coating = simpleList('Coating mix', 'Coating material recorded per batch.', { res: 'coating_mix' });
PAGES.scrap = async el => {
  const s = await get('scrap_summary', { site: S.site });
  el.innerHTML = head('Scrap & regrind', 'Scrap is generated by batches, then sent out with a slip or reprocessed into regrind.') + `<div class="card">${kv(s)}</div><div id="lp"></div>`;
  await listPage($('#lp', el), { res: 'scrap', actions: [{ label: 'Send / reprocess scrap', perm: ['stores', 'produce'], fn: () => formModal('Scrap action', [['kind', 'Action', 'select', '<option>SENT</option><option>REPROCESSED</option>', 1], ['kg', 'Scrap kg', 'number', '', 1], ['slip', 'Slip no. (sent)', 'text'], ['recipient', 'Recipient (sent)', 'text'], ['vehicle', 'Vehicle', 'text'], ['yield_kg', 'Regrind yield kg (reprocessed)', 'number'], ['loss_kg', 'Loss kg (reprocessed)', 'number']],
    v => act('scrap/action', { ...v, site_id: S.site }, 'Scrap updated')) }] });
};
PAGES.conversions = simpleList('Conversion / rework', 'Source bundles become new bundles. Source kg must equal target kg plus loss.', { res: 'conversions',
  actions: [{ label: 'Convert bundles', perm: 'supervise', fn: () => formModal('Convert bundles', [['source_uids', 'Source bundle IDs (comma separated)', 'text', '', 1], ['target_product_id', 'Target product', 'select', prodOpts(p => p.tracking === 'SERIAL'), 1], ['target_weights', 'Target weights kg (comma separated, from re-weighment)', 'text', '', 1], ['loss_kg', 'Loss kg', 'number', 0]],
    v => act('convert', { ...v, source_uids: v.source_uids.split(','), target_weights: v.target_weights.split(',').map(Number) }, 'Converted')) }] });

/* ------------------------------------------------------------------ Costing */
PAGES.costing = async (el, p) => {
  const pid = +(p.product || 1), from = p.from || back7(), to = p.to || today();
  const [c, ytd] = await Promise.all([get('cost_compare', { product_id: pid, site: S.site, from, to }), get('cost_ytd', { site: S.site, date: to })]);
  const comp = (o) => tbl(Object.entries(o || {}).map(([k, v]) => ({ component: k.replace(/_/g, ' '), per_kg: v })));
  el.innerHTML = head('Standard vs actual cost', 'Standard uses the approved recipe and dated rates. Actual uses consumption, meter readings, attendance and work orders, allocated by kg.',
    `<label>Product<select id="cp">${prodOpts(x => x.tracking === 'SERIAL', false)}</select></label><label>From<input type="date" id="cf" value="${from}"></label><label>To<input type="date" id="ct" value="${to}"></label>`) +
    `<div class="grid">${kpi('Standard ₹/kg', inr(c.standard.per_kg), 'recipe v' + c.standard.recipe_version, 'currency-inr')}${kpi('Actual ₹/kg', inr(c.actual.per_kg), fmt(c.actual.good_kg) + ' kg good output', 'currency-inr')}${kpi('Variance', c.variance_pct == null ? '—' : fmt(c.variance_pct) + '%', inr(c.variance_per_kg) + ' per kg', 'chart-bar')}${kpi('Rejection', fmt(c.actual.rejection_pct) + '%', fmt(c.actual.rejection_kg) + ' kg', 'warning')}</div>
    ${(c.actual.incomplete || []).length || (c.standard.incomplete || []).length ? `<div class="banner">Incomplete data: ${esc([...c.standard.incomplete, ...c.actual.incomplete].join('; '))}</div>` : ''}
    <div class="card dv-reveal"><div class="card-head"><h2>Cost component breakdown (Standard vs Actual)</h2></div><div class="chart-box" id="costchart"></div></div>
    <div class="two"><div class="card"><div class="card-head"><h2>Standard components</h2></div>${comp(c.standard.components)}<h2>Material lines</h2>${tbl(c.standard.material_lines)}<p class="mut">${esc(c.standard.formula)}</p></div>
    <div class="card"><div class="card-head"><h2>Actual components</h2></div>${comp(c.actual.components)}<p class="mut">${esc(c.actual.rules)} Allocation share ${fmt(c.actual.allocation_share)}.</p></div></div>
    <div class="card"><div class="card-head"><h2>Financial year to date by product</h2></div>${tbl(ytd)}</div>`;
  $('#cp').value = pid; const go = () => location.hash = `#/costing?product=${$('#cp').value}&from=${$('#cf').value}&to=${$('#ct').value}`; ['#cp', '#cf', '#ct'].forEach(s => $(s).onchange = go);
  window.SGCharts?.renderCostChart($('#costchart'), c.standard.components, c.actual.components);
};
PAGES.whatif = async el => {
  const fams = B().families;
  el.innerHTML = head('What-if & quote calculator', 'What-if changes rates for this calculation only. Approved masters and locked cost runs do not change.') +
    `<div class="two"><div class="card"><div class="card-head"><h2>What-if on standard cost</h2></div><div class="row"><label>Product<select id="wp">${prodOpts(x => x.tracking === 'SERIAL', false)}</select></label>
      <label>HDPE ₹/kg<input id="wh" type="number" placeholder="current"></label><label>LLDPE ₹/kg<input id="wl" type="number" placeholder="current"></label><label>Electricity ₹/kWh<input id="we" type="number" placeholder="current"></label><button class="btn" id="wgo">Calculate</button></div><div id="wout" style="margin-top:12px"></div></div>
    <div class="card"><div class="card-head"><h2>Quote calculator</h2></div><div class="row"><label>Family<select id="qf">${opts(fams, 'id', f => f.code + ' · ' + f.name, false)}</select></label><label>Target bundle kg<input id="qw" type="number" value="21"></label>
      <label>Packaging kg<input id="qp" type="number" value="0.3"></label><label>Length m<input id="ql" type="number" value="500"></label><label>Spacing cm<input id="qs" type="number" value="30"></label><label>Margin %<input id="qm" type="number" value="12"></label><label>Tax % (illustrative)<input id="qt" type="number" value="18"></label><button class="btn" id="qgo">Price it</button></div><div id="qout" style="margin-top:12px"></div></div></div>`;
  $('#wgo').onclick = async () => {
    const ov = {}; if ($('#wh').value) ov['MATERIAL:HDPE'] = +$('#wh').value; if ($('#wl').value) ov['MATERIAL:LLDPE'] = +$('#wl').value; if ($('#we').value) ov['ELECTRICITY:RATE'] = +$('#we').value;
    try {
      const [base, w] = await Promise.all([api('cost/whatif', { product_id: +$('#wp').value, site_id: S.site }), api('cost/whatif', { product_id: +$('#wp').value, site_id: S.site, overrides: ov })]);
      $('#wout').innerHTML = tbl(Object.keys(base.components).map(k => ({ component: k, current: base.components[k], what_if: w.components[k], change: Math.round((w.components[k] - base.components[k]) * 100) / 100 }))) +
        `<p><b>Per kg ${inr(base.per_kg)} → ${inr(w.per_kg)}</b> · per bundle ${inr(base.per_bundle)} → ${inr(w.per_bundle)}</p><p class="mut">Not saved. ${esc(w.formula)}</p>`;
    } catch (e) { $('#wout').innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  };
  $('#qgo').onclick = async () => {
    try {
      const q = await api('quote/calc', { family_id: +$('#qf').value, target_weight: +$('#qw').value, packaging_weight: +$('#qp').value, length_m: +$('#ql').value, spacing_cm: +$('#qs').value, margin_pct: +$('#qm').value, tax_pct: +$('#qt').value });
      $('#qout').innerHTML = kv(q, ['drippers_per_bundle', 'pipe_kg', 'cost_per_bundle', 'price_ex_tax', 'tax', 'price_inc_tax', 'price_per_kg']) + `<p class="mut">${esc(q.formula)}</p>`;
    } catch (e) { $('#qout').innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  };
};
PAGES.costruns = simpleList('Locked cost runs', 'A cost run is a saved snapshot. Later rate or recipe changes do not alter it.', { res: 'cost_runs',
  onRow: async r => { const d = await get('cost_run', { id: r.id }); modal(`<h2 style="margin-top:0">${esc(r.no)} ${badge(r.status)}</h2><pre style="white-space:pre-wrap;max-height:60vh;overflow:auto">${esc(JSON.stringify(d, null, 1))}</pre><button class="btn" onclick="closeModal()">Close</button>`); },
  actions: [{ label: 'Lock a cost run', perm: 'costing', fn: () => formModal('New locked cost run', [['product_id', 'Product', 'select', prodOpts(x => x.tracking === 'SERIAL'), 1], ['from', 'From', 'date', back7(), 1], ['to', 'To', 'date', today(), 1]], v => act('cost/run', { ...v, site_id: S.site }, 'Cost run locked')) }] });
PAGES.recipes = async (el) => {
  el.innerHTML = head('BOM / recipes', 'Versions are effective-dated. Drafts need approval; batches use the approved version in force on their date.') + '<div id="lp"></div><div id="rd"></div>';
  await listPage($('#lp', el), { res: 'recipes', siteScoped: false, onRow: async r => {
    const d = await get('recipe', { id: r.id });
    $('#rd').innerHTML = `<div class="card"><div class="card-head"><h2>${esc(r.family)} v${r.version} ${badge(r.status)}</h2></div>${tbl(d.lines, ['component', 'code', 'basis', 'qty', 'unit'])}<div class="row" style="margin-top:10px">${can('masters', 'costing') ? '<button class="btn sec" id="rnv">New version from this</button>' : ''}${r.status === 'DRAFT' && can('masters') ? '<button class="btn" id="rap">Approve</button>' : ''}
      <label>Simulate kg<input id="rsk" type="number" value="100" size="6"></label><button class="btn sec" id="rsim">Standard usage</button></div><div id="rso" style="margin-top:10px"></div></div>`;
    $('#rnv') && ($('#rnv').onclick = () => formModal('New recipe version (draft)', [['effective', 'Effective from', 'date', today(), 1], ['note', 'Note', 'text'], ...d.lines.map(l => [String(l.id), `${l.component} ${l.code} (${l.basis})`, 'number', l.qty])],
      v => act('recipe/new-version', { id: r.id, effective: v.effective, note: v.note, qty: Object.fromEntries(d.lines.map(l => [l.id, v[String(l.id)]])) }, 'Draft version created')));
    $('#rap') && ($('#rap').onclick = async () => { await act('recipe/approve', { id: r.id }, 'Approved'); route(); });
    $('#rsim').onclick = async () => $('#rso').innerHTML = tbl(Object.values(await get('bom_simulate', { recipe_id: r.id, kg: $('#rsk').value, bundles: 0 })));
  } });
};

/* ------------------------------------------------------------------ Machines, electricity */
PAGES.perf = async (el, p) => {
  const from = p.from || back7(), to = p.to || today(); const d = await get('machine_perf', { site: S.site, from, to });
  el.innerHTML = head('Machine performance', esc(d.denominator), `<label>From<input type="date" id="pf" value="${from}"></label><label>To<input type="date" id="pt" value="${to}"></label>`) +
    `<div class="card dv-reveal"><div class="card-head"><h2>Utilisation vs Rejection %</h2></div><div class="chart-box" id="perfchart"></div></div>
    <div class="card">${tbl(d.machines, ['machine', 'name', 'working_days', 'capacity_kg', 'actual_kg', 'bundles', 'avg_kg_per_day', 'utilisation_pct', 'rejection_pct', 'downtime_min', ['missing_entry_days', 'missing entry days', v => esc((v || []).join(', '))], 'status'])}<p class="mut" style="margin-top:8px">A day with no entry is shown as missing, not as zero production.</p></div>`;
  const go = () => location.hash = `#/perf?from=${$('#pf').value}&to=${$('#pt').value}`; $('#pf').onchange = go; $('#pt').onchange = go;
  window.SGCharts?.renderPerfChart($('#perfchart'), d.machines);
};
PAGES.wos = simpleList('Work orders', 'Breakdown and preventive jobs; completing one logs downtime and moves the next preventive date.', { res: 'work_orders',
  actions: [{ label: 'New work order', perm: ['maint', 'supervise'], fn: () => formModal('Work order', [['machine_id', 'Machine', 'select', machOpts(), 1], ['kind', 'Type', 'select', '<option>BREAKDOWN</option><option>PREVENTIVE</option>', 1], ['description', 'Description', 'text', '', 1], ['technician', 'Technician', 'text'], ['due_date', 'Due', 'date', today()]], v => act('wo/create', v, 'Work order created')) }],
  rowAct: r => r.status !== 'DONE' && can('maint') ? `<button class="btn sm" data-wo="${r.id}">Complete</button>` : '',
  rowBind: el => el.querySelectorAll('[data-wo]').forEach(b => b.onclick = () => formModal('Complete work order', [['downtime_min', 'Downtime minutes', 'number', 0, 1], ['parts_cost', 'Parts ₹', 'number', 0], ['labour_cost', 'Labour ₹', 'number', 0], ['note', 'Note', 'text']], v => act('wo/complete', { id: +b.dataset.wo, ...v }, 'Completed'))) });
PAGES.pm = simpleList('Preventive schedule', '', { res: 'pm_schedule' });
PAGES.downtime = simpleList('Downtime', 'Stoppages reduce available hours in machine performance.', { res: 'downtime',
  actions: [{ label: 'Log downtime', perm: ['maint', 'supervise'], fn: () => formModal('Log downtime', [['machine_id', 'Machine', 'select', machOpts(), 1], ['shift', 'Shift', 'select', shiftOpts(), 1], ['minutes', 'Minutes', 'number', '', 1], ['reason', 'Reason', 'select', reasonOpts('DOWNTIME'), 1]], v => act('downtime/add', v, 'Logged')) }] });
PAGES.meters = async (el, p) => {
  const ms = (B().meters || []).filter(m => m.site_id === S.site); const mid = +(p.m || (ms[0] || {}).id);
  const log = mid ? await get('meter_log', { id: mid }) : [];
  el.innerHTML = head('Meter readings', 'Cumulative readings. A lower reading is refused unless recorded as a meter replacement.', `<label>Meter<select id="mm">${opts(ms, 'id', 'code', false)}</select></label>${can('power') ? '<button class="btn" id="madd">Add reading</button>' : ''}`) +
    `<div class="card">${tbl(log.slice(-20).reverse(), ['biz_date', 'shift', 'kind', 'kwh', 'delta_kwh', 'kvah', 'pf', 'actor'])}<p class="mut" style="margin-top:8px">Latest 20 of ${log.length}.</p></div>`;
  $('#mm').value = mid; $('#mm').onchange = e => location.hash = '#/meters?m=' + e.target.value;
  $('#madd') && ($('#madd').onclick = () => formModal('Meter reading', [['biz_date', 'Date', 'date', today(), 1], ['shift', 'Shift end', 'select', shiftOpts(), 1], ['kwh', 'kWh reading', 'number', '', 1], ['kvah', 'kVAh', 'number'], ['pf', 'Power factor', 'number'], ['kind', 'Type', 'select', '<option>NORMAL</option><option>REPLACEMENT</option>']], v => act('meter/reading', { ...v, meter_id: mid }, 'Reading saved')));
};
PAGES.power = async (el, p) => {
  const month = p.month || '2026-11'; let r, err = '';
  try { r = await get('reconcile', { site: S.site, month }); } catch (e) { err = e.message; }
  const e7 = await get('energy', { site: S.site, from: back7(), to: today() });
  el.innerHTML = head('Bill reconciliation', 'Metered usage vs the utility bill, with a ±3% tolerance.', `<label>Month<input id="pm" value="${month}" size="8"></label>${can('power', 'costing') ? '<button class="btn sec" id="pbill">Enter bill</button>' : ''}`) +
    (r ? `<div class="card"><p>${badge(r.status.startsWith('OK') ? 'OK' : 'EXCEPTION')} ${esc(r.status)}</p>${kv(r, ['metered_kwh', 'variance_kwh', 'variance_pct', 'expected_amount', 'amount_variance', 'production_kg', 'kwh_per_kg', 'energy_cost_per_kg'])}<div class="chart-box" id="powerchart" style="margin:12px 0"></div><h2>Bill</h2>${kv(r.bill, ['billed_kwh', 'amount', 'note'])}<h2>Metered by shift</h2>${kv(r.by_shift)}</div>` : `<div class="card"><p class="mut">${esc(err)}</p></div>`) +
    `<div class="card"><div class="card-head"><h2>Last 7 days</h2></div>${kv(e7)}</div>`;
  $('#pm').onchange = e => location.hash = '#/power?month=' + e.target.value;
  $('#pbill') && ($('#pbill').onclick = () => formModal('Utility bill', [['month', 'Month', 'text', month, 1], ['billed_kwh', 'Billed kWh', 'number', '', 1], ['amount', 'Amount ₹', 'number', '', 1], ['note', 'Note', 'text']], v => act('bill/save', { ...v, site_id: S.site }, 'Bill saved and reconciled')));
  if (r) window.SGCharts?.renderPowerChart($('#powerchart'), r);
};

/* ------------------------------------------------------------------ People */
PAGES.attendance = simpleList('Attendance', 'One mark per employee per day. Locked pay periods refuse changes.', { res: 'attendance',
  actions: [{ label: 'Mark attendance', perm: 'attend', fn: () => formModal('Mark attendance', [['employee_id', 'Employee', 'select', empOpts(), 1], ['biz_date', 'Date', 'date', today(), 1], ['shift', 'Shift', 'select', shiftOpts(), 1], ['status', 'Status', 'select', '<option value="P">Present</option><option value="A">Absent</option><option value="H">Half day</option><option value="L">Leave</option>', 1], ['ot_hours', 'Overtime hours (0–8)', 'number', 0]], v => act('attend/mark', v, 'Attendance saved')) }] });
PAGES.payroll = async (el, p) => {
  const periods = (await get('list/pay_periods', { size: 50 })).rows; const pid = +(p.id || (periods.find(x => x.status === 'OPEN' && x.kind === 'WEEKLY') || periods[0]).id);
  const d = await get('payroll', { id: pid });
  el.innerHTML = head('Payroll', esc(d.note), `<label>Period<select id="pp">${opts(periods, 'id', x => `${x.kind} ${x.start}..${x.end} (${x.status})`, false)}</select></label>${can('hr') && d.period.status === 'OPEN' ? '<button class="btn sec" id="padj">Adjustment</button><button class="btn" id="plk">Lock period</button>' : ''}${can('wages') ? `<button class="btn" onclick="pdfOpen('payslip',{id:${pid}})">${ico('file-pdf')} All payslips PDF</button>` : ''}<button class="btn sec" onclick="print()">${ico('printer')} Print</button>`) +
    `<div class="card"><p>${badge(d.period.status)} payday ${esc(d.period.payday)} ${d.period.locked_by ? '· locked by ' + esc(d.period.locked_by) : ''}</p>${kv(d.totals)}${tbl(d.rows, ['employee', 'name', 'basis', 'days_present', 'absent', 'ot_hours', 'rate', 'basic', 'overtime', 'night_allowance', 'additions', 'gross', 'net', 'calc'], can('wages') ? { act: r => `<button class="btn sm sec" onclick="pdfOpen('payslip',{id:${pid},employee:'${esc(r.employee)}'})">Payslip</button>` } : {})}</div>`;
  $('#pp').value = pid; $('#pp').onchange = e => location.hash = '#/payroll?id=' + e.target.value;
  $('#plk') && ($('#plk').onclick = async () => { if (!confirm('Lock this period? Attendance for these dates can no longer change.')) return; await act('payroll/lock', { id: pid }, 'Period locked'); route(); });
  $('#padj') && ($('#padj').onclick = () => formModal('Pay adjustment', [['employee_id', 'Employee', 'select', empOpts(), 1], ['kind', 'Type', 'select', '<option>ADVANCE</option><option>BONUS</option><option>DEDUCTION</option>', 1], ['amount', 'Amount ₹', 'number', '', 1], ['reason', 'Reason', 'text', '', 1]], v => act('payroll/adjust', { ...v, period_id: pid }, 'Adjustment saved')));
};
PAGES.employees = simpleList('Employees', 'Wages are visible to HR only.', { res: 'employees', actions: [{ label: 'Add employee', perm: 'hr', fn: () => masterForm('employees') }], onRow: r => can('hr', 'masters') && masterForm('employees', r) });

/* ------------------------------------------------------------------ Sales & communications */
PAGES.leads = simpleList('Leads & CRM', 'Duplicate phone numbers are flagged before a lead is created.', { res: 'leads',
  actions: [{ label: 'New lead', perm: 'sales', fn: () => formModal('New lead', [['name', 'Name', 'text', '', 1], ['phone', 'Phone (fictional)', 'text'], ['source', 'Source', 'select', '<option>WALK-IN</option><option>WHATSAPP</option><option>WEBCHAT</option><option>REFERRAL</option>'], ['interest', 'Interest', 'text'], ['est_value', 'Estimated value ₹', 'number'], ['next_follow', 'Next follow-up', 'date', today()], ['confirm_duplicate', 'Create anyway if duplicate', 'check']], v => act('lead/create', v, 'Lead created')) }],
  rowAct: r => can('sales') ? `${r.party_id ? '' : `<button class="btn sm sec" data-cv="${r.id}">Convert</button>`} <button class="btn sm sec" data-q="${r.id}">Quote</button> <button class="btn sm sec" data-ac="${r.id}">Follow-up</button>` : '',
  rowBind: el => {
    el.querySelectorAll('[data-cv]').forEach(b => b.onclick = async () => { await act('lead/convert', { id: +b.dataset.cv }, 'Converted to customer'); route(); });
    el.querySelectorAll('[data-q]').forEach(b => b.onclick = () => quoteForm({ lead_id: +b.dataset.q }));
    el.querySelectorAll('[data-ac]').forEach(b => b.onclick = () => formModal('Follow-up task', [['note', 'Note', 'text', '', 1], ['due', 'Due', 'date', today()]], v => act('activity/create', { ...v, ref_type: 'lead', ref_id: +b.dataset.ac }, 'Follow-up added')));
  } });
function quoteForm(base, prev) {
  formModal(prev ? 'Revise quote ' + prev.no : 'New quote', [...(base.lead_id || prev ? [] : [['party_id', 'Customer', 'select', custOpts(), 1]]), ['product_id', 'Product', 'select', prodOpts(x => x.tracking === 'SERIAL'), 1, prev?.lines[0]?.product_id], ['qty', 'Bundles', 'number', prev?.lines[0]?.qty || 10, 1], ['price', 'Price per bundle ₹', 'number', prev?.lines[0]?.price || '', 1],
    ['discount_pct', 'Discount %', 'number', prev?.lines[0]?.discount_pct || 0], ['freight', 'Freight ₹', 'number', prev?.freight || 0], ['tax_pct', 'Tax % (illustrative)', 'number', prev?.tax_pct ?? 18], ['validity', 'Valid until', 'date', ''], ['terms', 'Terms', 'textarea', prev?.terms || 'Ex-works. Prices valid for 15 days.']],
    v => act(prev ? 'quote/revise' : 'quote/create', { ...base, ...(prev ? { id: prev.id } : {}), party_id: v.party_id || base.party_id, lines: [{ product_id: v.product_id, qty: v.qty, price: v.price, discount_pct: v.discount_pct }], freight: v.freight, tax_pct: v.tax_pct, validity: v.validity, terms: v.terms }, prev ? 'New version created' : 'Quote created'));
}
PAGES.quotes = async (el, p) => {
  if (p.id) {
    const q = await get('quote', { id: p.id });
    el.innerHTML = head(`Quote ${q.no} v${q.version}`, `${esc(q.party || q.lead)} · ${badge(q.status)} · valid until ${esc(q.validity)}`, `<a class="btn sec" href="#/quotes">All quotes</a><button class="btn" onclick="pdfOpen('quote',{id:${q.id}})">${ico('file-pdf')} Quote PDF</button>${can('sales') && ['DRAFT', 'SENT'].includes(q.status) ? '<button class="btn sec" id="qrv">Revise</button><button class="btn sec" id="qsd">Send on WhatsApp (simulated)</button><button class="btn" id="qac">Mark accepted</button>' : ''}`) +
      `<div class="card">${tbl(q.lines, ['sku', 'name', 'qty', 'price', 'discount_pct', 'amount'])}${kv(q, ['subtotal', 'freight', 'tax', 'total'].concat(q.margin != null ? ['margin', 'margin_pct'] : []))}<p class="mut">${esc(q.terms)}</p>${q.margin == null ? '<p class="mut">Margin is visible to sales and accounts roles only.</p>' : ''}<h2>Versions</h2>${tbl(q.versions, [['no', 'version', (v, r) => link('quotes?id=' + r.id, 'v' + r.version)], 'status'])}</div>`;
    $('#qrv') && ($('#qrv').onclick = () => quoteForm({ party_id: q.party_id, lead_id: q.lead_id }, q));
    $('#qsd') && ($('#qsd').onclick = async () => { await act('quote/send', { id: q.id }, 'Sent on simulated WhatsApp. See Outbox for delivery.'); route(); });
    $('#qac') && ($('#qac').onclick = async () => { if (!confirm('Mark accepted and create a sales order?')) return; const r = await act('quote/accept', { id: q.id }, 'Accepted; order created and stock reserved'); setTimeout(() => location.hash = '#/orders?id=' + (r.order?.id || r.id), 50); });
    return;
  }
  await simpleList('Quotes', 'Each revision is a new version; accepted quotes become orders once.', { res: 'quotes', siteScoped: false, onRow: r => location.hash = '#/quotes?id=' + r.id, actions: [{ label: 'New quote', perm: 'sales', fn: () => quoteForm({}) }] })(el);
};
PAGES.customers = simpleList('Customers & suppliers', 'Fictional parties with .example emails and +91-90000 numbers.', { res: 'parties', siteScoped: false,
  actions: [{ label: 'Add party', perm: ['sales', 'masters'], fn: () => masterForm('parties') }], onRow: r => can('sales', 'masters') && masterForm('parties', r) });

PAGES.inbox = async (el, p) => {
  const list = (await get('list/conversations', { size: 50 })).rows; const cid = +(p.id || (list[0] || {}).id);
  const c = cid ? await get('conversation', { id: cid }) : null;
  el.innerHTML = head('Inbox', 'WhatsApp, email, SMS and web chat in one place. All channels are simulated; nothing leaves this machine.', can('comms', 'admin') ? `<button class="btn sec" id="inj">${ico('plus')} Inject inbound message</button>` : '') +
    `<div class="two" style="grid-template-columns:310px 1fr"><div class="card" style="padding:0;overflow:hidden">${list.map(x => `<a href="#/inbox?id=${x.id}" style="display:block;padding:12px 14px;border-bottom:1px solid var(--line);text-decoration:none;color:inherit;${x.id === cid ? 'background:var(--teal-l)' : ''}"><b>${esc(x.contact_name || x.contact)}</b> ${badge(x.channel)} ${x.unread ? `<span class="badge b-warn">${x.unread}</span>` : ''}<br><span class="mut" style="font-size:12px">${esc(x.assignee || 'unassigned')} · ${esc(x.status)}</span></a>`).join('')}</div>
    <div class="card">${c ? `<div class="row" style="justify-content:space-between;align-items:center"><div><b>${esc(c.contact_name)}</b> <span class="mono mut">${esc(c.contact)}</span> ${badge(c.channel)} ${badge(c.status)}<br><span class="mut" style="font-size:12.5px">Customer: ${esc(c.party || '—')} · lead ${esc(c.lead_no || '—')} · marketing consent ${c.consent ? (c.consent.marketing ? badge('OK') : badge('BLOCKED')) : 'not recorded'}</span></div>
      <div class="row">${can('comms', 'sales') ? `<select id="cact"><option value="">Action…</option><option value="assign">Assign to me</option><option value="lead">Create lead</option><option value="note">Internal note</option><option value="close">Close</option><option value="reopen">Reopen</option><option value="optout">Record opt-out</option><option value="optin">Record opt-in</option></select>` : ''}</div></div>
      <div class="chat" style="margin-top:12px">${c.messages.map(m => `<div class="msg ${m.direction}">${esc(m.body)}${m.attachment ? `<br><span class="mut">📎 ${esc(m.attachment)}</span>` : ''}<br><span class="mut" style="font-size:11px">${esc(m.ts)} ${m.direction === 'OUT' ? badge(m.status) + ' ' + esc(m.provider_id || '') : ''}</span></div>`).join('')}</div>
      ${can('comms', 'sales') ? `<div class="row" style="margin-top:10px"><input id="rb" style="flex:1" placeholder="Reply (simulated send)"><button class="btn" id="rsend">Send</button></div>` : ''}${c.quotes.length ? '<p style="margin-top:10px">Quotes: ' + c.quotes.map(q => link('quotes?id=' + q.id, `${q.no} v${q.version}`)).join(', ') + '</p>' : ''}` : '<p class="mut">No conversations.</p>'}</div></div>`;
  $('#inj') && ($('#inj').onclick = () => formModal('Inject simulated inbound message', [['channel', 'Channel', 'select', '<option>WHATSAPP</option><option>WEBCHAT</option><option>EMAIL</option><option>SMS</option>', 1], ['contact', 'Contact (fictional)', 'text', '+91-90000-' + (10000 + Math.floor(Math.random() * 89999)), 1], ['name', 'Name', 'text', 'Test Farmer', 1], ['body', 'Message (STOP opts out)', 'textarea', 'Need price for 16mm flat drip, 30cm spacing, 20 bundles.', 1]],
    async v => { const r = await act('inbox/inject', v, 'Inbound message received'); setTimeout(() => location.hash = '#/inbox?id=' + r.id, 50); }));
  if (!c) return;
  $('#rsend') && ($('#rsend').onclick = async () => { const body = $('#rb').value.trim(); if (!body) return; await act('conv/reply', { id: c.id, body, request_id: uuid() }); route(); });
  $('#cact') && ($('#cact').onchange = async e => {
    const a = e.target.value; if (!a) return;
    if (a === 'note') return formModal('Internal note', [['body', 'Note', 'textarea', '', 1]], v => act('conv/action', { id: c.id, action: 'note', ...v }, 'Note added'));
    await act('conv/action', { id: c.id, action: a, assignee: S.me.username }, 'Done'); route();
  });
};
PAGES.templates = simpleList('Templates', 'Versioned; only approved templates can be used in campaigns.', { res: 'templates', siteScoped: false,
  actions: [{ label: 'New template', perm: 'comms', fn: () => formModal('Template', [['name', 'Name', 'text', '', 1], ['channel', 'Channel', 'select', '<option>WHATSAPP</option><option>EMAIL</option><option>SMS</option>'], ['category', 'Category', 'select', '<option>MARKETING</option><option>TRANSACTIONAL</option>'], ['body', 'Body ({{name}} placeholders)', 'textarea', '', 1]], v => act('template/save', v, 'Draft saved')) }],
  rowAct: r => r.status === 'DRAFT' && can('admin', 'comms') ? `<button class="btn sm" onclick="act('template/approve',{id:${r.id}},'Approved').then(route)">Approve</button>` : '' });
PAGES.campaigns = simpleList('Campaigns', 'Recipients without marketing consent are skipped automatically. Test mode sends only to the internal tester.', { res: 'campaigns', siteScoped: false,
  actions: [{ label: 'New campaign', perm: 'comms', fn: async () => { const ts = (await get('list/templates', { status: 'APPROVED' })).rows; formModal('Campaign', [['name', 'Name', 'text', '', 1], ['template_id', 'Approved template', 'select', opts(ts, 'id', t => `${t.name} v${t.version}`), 1], ['test_mode', 'Test mode (internal tester only)', 'check', true]], v => act('campaign/create', v, 'Campaign drafted')); } }],
  rowAct: r => can('comms') ? `<button class="btn sm sec" data-au="${r.id}">Audience</button> ${r.status !== 'SENT' ? `<button class="btn sm" onclick="act('campaign/run',{id:${r.id}},'Campaign run').then(route)">Run</button> <button class="btn sm sec" onclick="act('campaign/pause',{id:${r.id}}).then(route)">${r.status === 'PAUSED' ? 'Resume' : 'Pause'}</button>` : ''}` : '',
  rowBind: el => el.querySelectorAll('[data-au]').forEach(b => b.onclick = async () => modal(`<h2 style="margin-top:0">Audience preview</h2>${tbl(await get('audience', { id: b.dataset.au }))}<button class="btn" onclick="closeModal()">Close</button>`)) });
PAGES.automations = simpleList('Automations', 'Rules run once per record (de-duplicated) and respect consent.', { res: 'automations', siteScoped: false,
  actions: [{ label: 'Run automations now', perm: 'comms', fn: async () => { const r = await act('automation/run', {}); modal(`<h2 style="margin-top:0">Automation run</h2>${tbl(r, null, { empty: 'Nothing due (already sent or no matching records).' })}<button class="btn" onclick="closeModal();route()">OK</button>`); } }],
  rowAct: r => can('comms') ? `<button class="btn sm sec" onclick="act('automation/toggle',{id:${r.id}}).then(route)">${r.active ? 'Turn off' : 'Turn on'}</button>` : '' });
PAGES.outbox = simpleList('Outbox & delivery', 'Every outgoing message has an idempotency key. Retrying reuses the same provider ID, so nothing is sent twice.', { res: 'outbox', siteScoped: false,
  rowAct: r => can('comms') ? (r.status === 'FAILED' ? `<button class="btn sm" onclick="act('outbox/retry',{id:${r.id}},'Retried').then(route)">Retry</button>` : r.status === 'DELIVERED' ? `<button class="btn sm sec" onclick="act('outbox/simulate-failure',{id:${r.id}},'Marked failed (simulation)').then(route)">Simulate failure</button>` : '') : '' });
PAGES.consents = simpleList('Consent & opt-out', 'Marketing needs consent. Replying STOP records an opt-out; START opts back in.', { res: 'consents', siteScoped: false });

/* ------------------------------------------------------------------ Reports, masters, admin */
PAGES.reports = async el => {
  const R = [['bundles', 'Bundle register', 'view.station'], ['stock_moves', 'Stock ledger', 'view.ops'], ['shipments', 'Dispatch register', 'view.ops'], ['batches', 'Production batches', 'view.ops'], ['material_txns', 'Material issue/consumption', 'view.ops'],
    ['scrap', 'Scrap register', 'view.ops'], ['grns', 'Goods receipts', 'view.ops'], ['attendance', 'Attendance', 'view.hr'], ['meter_readings', 'Meter readings', 'view.ops'], ['work_orders', 'Maintenance', 'view.ops'], ['quotes', 'Quotes', 'view.sales'], ['outbox', 'Message delivery', 'view.comms'], ['audit', 'Audit log', 'admin']];
  el.innerHTML = head('Reports & exports', 'CSV exports carry the filters used in their first line. PDF documents: quote (Quotes → open a quote), delivery challan (Shipments → open a shipment), payslips (Payroll, HR only). The shift report prints from its page.') +
    `<div class="card">${tbl(R.filter(r => can(r[2])).map(([k, l]) => ({ report: l, key: k })), ['report'], { act: r => `<button class="btn sm" data-ex="${r.key}">${ico('export')} Export CSV (this site)</button> <a class="btn sm sec" href="#/${{ bundles: 'bundles', stock_moves: 'ledger', shipments: 'shipments', batches: 'batches', material_txns: 'mattxn', scrap: 'scrap', grns: 'grns', attendance: 'attendance', meter_readings: 'meters', work_orders: 'wos', quotes: 'quotes', outbox: 'outbox', audit: 'audit' }[r.key]}">Open</a>` })}</div>`;
  el.querySelectorAll('[data-ex]').forEach(b => b.onclick = () => download(b.dataset.ex, { site: S.site }));
};
PAGES.health = async el => {
  const h = await get('health', { site: S.site });
  el.innerHTML = head('Data health', 'Gaps that would make reports or costs wrong. Each item says how to fix it.') + `<div class="card">${tbl(h, ['severity', 'check', 'ref', 'date', 'fix'], { empty: 'No issues found.' })}</div>`;
};
const MASTERS = [['products', 'Products'], ['families', 'Product families'], ['materials', 'Materials'], ['machines', 'Machines'], ['sites', 'Sites'], ['warehouses', 'Locations'], ['rates', 'Dated rates'], ['tariffs', 'Electricity tariffs'], ['reasons', 'Reason codes'], ['units', 'Units'], ['unit_conversions', 'Unit conversions'], ['shifts', 'Shifts'], ['aliases', 'Aliases / old names'], ['meters', 'Meters']];
const EDITABLE = ['products', 'materials', 'machines', 'employees', 'parties', 'warehouses', 'sites', 'families', 'rates', 'reasons', 'tariffs', 'meters', 'pm_schedule'];
function masterForm(table, row) {
  const FF = {
    products: [['sku', 'SKU', 'text'], ['name', 'Name'], ['family_id', 'Family', 'select', opts(B().families, 'id', 'code')], ['diameter_mm', 'Diameter mm', 'number'], ['spacing_cm', 'Spacing cm', 'number'], ['length_m', 'Length m', 'number'], ['std_wt', 'Standard bundle kg', 'number'], ['pack_wt', 'Packaging kg', 'number'], ['tracking', 'Tracking', 'select', '<option>SERIAL</option><option>QTY</option>'], ['unit', 'Unit', 'text', 'BDL'], ['permitted_machines', 'Permitted machines (codes)', 'text']],
    materials: [['code', 'Code'], ['name', 'Name'], ['category', 'Category'], ['unit', 'Unit', 'text', 'KG'], ['reorder_pt', 'Reorder point', 'number']],
    machines: [['site_id', 'Site', 'select', opts(B().sites, 'id', 'code')], ['code', 'Code'], ['name', 'Name'], ['line', 'Line'], ['capacity_kg_day', 'Capacity kg/day', 'number'], ['speed_mpm', 'Speed m/min', 'number'], ['hours_day', 'Hours/day', 'number'], ['days_week', 'Days/week', 'number']],
    employees: [['code', 'Code'], ['name', 'Name (fictional)'], ['designation', 'Designation'], ['site_id', 'Site', 'select', opts(B().sites, 'id', 'code')], ['shift', 'Shift', 'select', shiftOpts()], ['pay_basis', 'Pay basis', 'select', '<option>DAILY</option><option>MONTHLY</option>'], ['wage', 'Wage ₹ (HR only)', 'number'], ['weekly_off', 'Weekly off', 'text', 'SUN']],
    parties: [['code', 'Code'], ['name', 'Name'], ['is_customer', 'Customer', 'check'], ['is_supplier', 'Supplier', 'check'], ['contact', 'Contact person'], ['phone', 'Phone (fictional)'], ['email', 'Email (.example)'], ['city', 'City'], ['terms', 'Terms'], ['gstin', 'Tax ID'], ['confirm_duplicate', 'Create anyway if duplicate', 'check']],
    warehouses: [['site_id', 'Site', 'select', opts(B().sites, 'id', 'code')], ['code', 'Code'], ['name', 'Name'], ['bin', 'Bin'], ['kind', 'Kind', 'select', '<option>RM</option><option>WIP</option><option>FG</option><option>SCRAP</option><option>FG2</option>'], ['restriction', 'Restriction']],
    sites: [['code', 'Code'], ['name', 'Name'], ['tz', 'Time zone', 'text', 'Asia/Kolkata'], ['address', 'Address']],
    families: [['code', 'Code'], ['name', 'Name'], ['dripper_type', 'Dripper type'], ['drippers_per_kg', 'Drippers per kg', 'number'], ['pack_cost', 'Packaging cost ₹', 'number']],
    rates: [['kind', 'Kind', 'select', '<option>MATERIAL</option><option>STANDARD</option>'], ['ref', 'Reference (material code or rate key)'], ['rate', 'Rate', 'number'], ['unit', 'Unit'], ['from_date', 'From', 'date', today()], ['to_date', 'To', 'date'], ['note', 'Note']],
    reasons: [['kind', 'Kind'], ['code', 'Code'], ['label', 'Label']],
    tariffs: [['site_id', 'Site', 'select', opts(B().sites, 'id', 'code')], ['from_date', 'From', 'date'], ['energy_rate', '₹/kWh', 'number'], ['fixed_monthly', 'Fixed ₹/month', 'number'], ['pf_incentive_pct', 'PF incentive %', 'number'], ['note', 'Note']],
    meters: [['site_id', 'Site', 'select', opts(B().sites, 'id', 'code')], ['code', 'Code'], ['name', 'Name'], ['multiplier', 'Multiplier', 'number', 1]],
    pm_schedule: [['machine_id', 'Machine', 'select', machOpts()], ['task', 'Task'], ['every_days', 'Every (days)', 'number'], ['last_done', 'Last done', 'date'], ['next_due', 'Next due', 'date']]
  }[table];
  const fields = FF.map(([n, l, t = 'text', o]) => {
    let v = row ? row[n] : (t === 'select' ? null : o);
    if (row && t === 'select') { const bySite = n === 'site_id' && row.site_id; v = bySite || row[n]; }
    return [n, l, t, t === 'select' ? o : (t === 'check' ? (row ? !!row[n] : false) : (v ?? '')), 0, t === 'select' ? v : undefined];
  });
  formModal((row ? 'Edit ' : 'Add ') + table.replace(/_/g, ' '), fields, v => {
    if (table === 'parties') { v.is_customer = v.is_customer ? 1 : 0; v.is_supplier = v.is_supplier ? 1 : 0; }
    return act('master/' + table, { ...v, id: row?.id }, 'Saved');
  }, row ? `Renaming keeps the same ID; the old name is kept as an alias. ${row.active === 0 ? 'This record is inactive.' : ''}` : '');
  if (row && 'active' in row && can('masters', 'hr', 'sales')) {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'btn sec'; b.textContent = row.active ? 'Deactivate' : 'Activate';
    b.onclick = async () => { await act(`master/${table}/${row.active ? 'deactivate' : 'activate'}`, { id: row.id }, 'Updated'); closeModal(); route(); };
    $('#modal form .row').append(b);
  }
}
PAGES.masters = async (el, p) => {
  const t = p.t || 'products'; const editable = EDITABLE.includes(t);
  el.innerHTML = head('Masters', 'Records are deactivated, never deleted, so history keeps its references.', `<select id="mt">${MASTERS.map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select>${editable && can('masters') ? '<button class="btn sec" id="mimp">Import CSV</button>' : ''}`) + '<div id="lp"></div>';
  $('#mt').value = t; $('#mt').onchange = e => location.hash = '#/masters?t=' + e.target.value;
  $('#mimp') && ($('#mimp').onclick = () => {
    modal(`<h2 style="margin-top:0">Import ${esc(t)} from CSV</h2><p class="mut">First row is the header. Preview checks required fields and duplicates before anything is saved.</p><textarea id="csvt" rows="8" style="width:100%"></textarea><div class="row" style="margin-top:8px"><button class="btn sec" id="cpv">Preview</button><button class="btn" id="cim" disabled>Import</button></div><div id="cpo"></div>`);
    $('#cpv').onclick = async () => { try { const r = await api('master/import', { table: t, csv: $('#csvt').value }); $('#cpo').innerHTML = tbl(r.preview); $('#cim').disabled = r.preview.some(x => x.status !== 'OK'); } catch (e) { $('#cpo').innerHTML = `<p class="err">${esc(e.message)}</p>`; } };
    $('#cim').onclick = async () => { try { await api('master/import', { table: t, csv: $('#csvt').value, commit: true }); toast('Imported'); closeModal(); route(); } catch (e) { $('#cpo').innerHTML = `<p class="err">${esc(e.message)}</p>`; } };
  });
  await listPage($('#lp', el), { res: t, siteScoped: ['machines', 'warehouses', 'meters', 'tariffs'].includes(t), state: undefined,
    actions: editable ? [{ label: 'Add', perm: 'masters', fn: () => masterForm(t) }] : [], onRow: editable && can('masters') ? r => masterForm(t, r) : null });
};
PAGES.devices = simpleList('Devices', 'Scales and label printers per machine. Every device here is simulated and labelled as such.', { res: 'devices' });
PAGES.integrations = async el => {
  el.innerHTML = head('Integrations', 'Accounting sync is simulated. Each document syncs once (idempotency key); mapping errors are shown for correction.', can('integ') ? '<button class="btn" id="isy">Run sync</button><button class="btn sec" id="imap">Map customer as tax-exempt</button>' : '') + '<div class="card" id="i1"></div><div id="lp"></div>';
  $('#i1').innerHTML = tbl((await get('list/integrations')).rows) + '<h2>Channel connections</h2>' + (can('view.comms') ? tbl((await get('list/channel_connections')).rows) : '<p class="mut">Visible to communications roles.</p>');
  $('#isy') && ($('#isy').onclick = async () => { await act('integ/sync', {}, 'Sync run'); route(); });
  $('#imap') && ($('#imap').onclick = () => formModal('Mapping fix', [['party_code', 'Customer code', 'text', 'CUS-00004', 1]], v => act('integ/map-exempt', v, 'Mapping saved and sync re-run')));
  await listPage($('#lp', el), { res: 'sync_jobs', siteScoped: false });
};
PAGES.users = simpleList('Users & roles', 'System users. Each role maps to server-side permissions; helpers are limited to one site.', { res: 'users', siteScoped: false });
PAGES.audit = simpleList('Audit log', 'Who changed what and when. Exports are logged too.', { res: 'audit', siteScoped: false });
PAGES.demo = async el => {
  const devs = (await get('list/devices', { site: S.site, kind: 'SCALE', size: 50 })).rows;
  const sts = await Promise.all(devs.map(d => get('station', { machine_id: B().machines.find(m => m.code === d.machine).id })));
  el.innerHTML = head('System control', 'Simulator, business date and reset. Available only in simulation mode and only to admin.') +
    `<div class="card"><div class="card-head"><h2>Scale &amp; printer simulator (${esc(B().sites.find(s => s.id === S.site).code)})</h2></div>${tbl(sts.map(s => ({ id: s.scale.id, machine: devs.find(d => d.id === s.scale.id).machine, scale: s.scale.code, mode: s.scale.mode, weight: s.scale.weight, printer_fail: s.scale.printer_fail ? 'FAILING' : 'OK' })), ['machine', 'scale', 'mode', 'weight', 'printer_fail'],
      { act: r => `<select data-mo="${r.id}"><option>STABLE</option><option>UNSTABLE</option><option>ZERO</option><option>DISCONNECTED</option></select> <input data-w="${r.id}" type="number" step="0.01" value="${r.weight}" style="width:84px"> <label class="mut" style="display:inline-flex;align-items:center;gap:4px"><input type="checkbox" data-pf="${r.id}" ${r.printer_fail === 'FAILING' ? 'checked' : ''}> printer fails</label> <button class="btn sm" data-sv="${r.id}">Apply</button>` })}
      <p class="mut" style="margin-top:8px">The weight here is what the simulated scale will report on its next stable reading. The station never lets users type a weight.</p></div>
    <div class="two"><div class="card"><div class="card-head"><h2>Business date</h2></div><div class="row"><input type="date" id="bd" value="${today()}"><button class="btn sec" id="bdg">Set</button></div><p class="mut" style="margin-top:8px">Seeded history runs to 2026-12-15.</p></div>
    <div class="card"><div class="card-head"><h2>Reset environment data</h2></div><p>Restores the seeded state for everyone. All unsaved session changes are lost.</p><div class="row"><input id="rst" placeholder="Type RESET"><button class="btn red" id="rgo">Reset</button></div></div></div>`;
  sts.forEach(s => { el.querySelector(`[data-mo="${s.scale.id}"]`).value = s.scale.mode; });
  el.querySelectorAll('[data-sv]').forEach(b => b.onclick = async () => { const id = b.dataset.sv; await act('sim/set', { device_id: +id, mode: el.querySelector(`[data-mo="${id}"]`).value, weight: +el.querySelector(`[data-w="${id}"]`).value, printer_fail: el.querySelector(`[data-pf="${id}"]`).checked ? 1 : 0 }, 'Simulator updated'); route(); });
  $('#bdg').onclick = async () => { await act('admin/bizdate', { biz_date: $('#bd').value }, 'Business date set'); await start(); };
  $('#rgo').onclick = async () => { try { await api('admin/reset', { confirm: $('#rst').value }); toast('Environment data reset'); S.queue = []; localStorage.queue = '[]'; await start(); } catch (e) { toast(e.message, 1); } };
};

(async () => { if (S.tok) { try { await start(); } catch (e) { logout(); } } else render(); })();

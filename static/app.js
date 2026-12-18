/* Sanghavi ERP interactive demo — Design Vault Shell & Motion Runtime. Every total shown comes from the server. */
const API_BASE = (window.__SANGHAVI_API_BASE__ || document.querySelector('meta[name="sanghavi-api-base"]')?.content || '').replace(/\/+$/, '');
const S = {
  tok: localStorage.tok || '',
  me: null,
  boot: null,
  site: +(localStorage.site || 0),
  offline: localStorage.offline === '1',
  queue: JSON.parse(localStorage.queue || '[]'),
  theme: localStorage.theme || 'light',
  collapsed: localStorage.sideCollapsed === '1'
};
document.documentElement.setAttribute('data-theme', S.theme);

const $ = (s, r = document) => r.querySelector(s);
const esc = v => v == null ? '' : String(v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (v, d) => v == null || v === '' ? '' : typeof v === 'number' ? v.toLocaleString('en-IN', { maximumFractionDigits: d ?? 3 }) : v;
const inr = v => v == null ? '—' : '₹' + Number(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const uuid = () => (crypto.randomUUID ? crypto.randomUUID() : Date.now() + '-' + Math.random());
const can = (...p) => S.me && p.some(x => S.me.perms.includes(x));
const badge = v => v == null || v === '' ? '' : `<span class="badge b-${esc(String(v).split(' ')[0])}">${esc(v)}</span>`;
const ico = (name, cls = '') => `<i class="ph-duotone ph-${name} ${cls}" aria-hidden="true"></i>`;

function toast(m, err) {
  const d = document.createElement('div');
  d.className = err ? 'e' : '';
  d.innerHTML = `${ico(err ? 'warning' : 'check-circle')} <span>${esc(m)}</span>`;
  d.style.display = 'flex';
  d.style.alignItems = 'center';
  d.style.gap = '8px';
  $('#toast').append(d);
  setTimeout(() => d.remove(), err ? 7000 : 3500);
}

function toggleTheme() {
  S.theme = S.theme === 'dark' ? 'light' : 'dark';
  localStorage.theme = S.theme;
  const apply = () => {
    document.documentElement.setAttribute('data-theme', S.theme);
    if (S.me) render();
    else renderLogin();
  };
  if (document.startViewTransition) document.startViewTransition(apply);
  else apply();
}

function toggleMobileNav(force) {
  const s = $('#side'), b = $('#sback');
  if (!s) return;
  const open = force === undefined ? !s.classList.contains('open') : force;
  s.classList.toggle('open', open);
  b?.classList.toggle('open', open);
}

function toggleSidebar() {
  S.collapsed = !S.collapsed;
  localStorage.sideCollapsed = S.collapsed ? '1' : '0';
  $('.shell')?.classList.toggle('collapsed', S.collapsed);
}

async function api(path, body) {
  if (S.offline && !path.startsWith('offline/')) throw new Error('You are offline (simulated). Only dispatch scans can be queued offline; go online to do this.');
  const r = await fetch(API_BASE + '/api/' + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { Authorization: 'Bearer ' + S.tok, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  if (r.status === 401) { logout(); throw new Error('Please sign in again'); }
  const ct = r.headers.get('content-type') || '';
  const d = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) {
    const msg = (d && typeof d === 'object' && d.error) ? d.error : `Backend unreachable (HTTP ${r.status})`;
    const e = new Error(msg);
    e.field = d?.field;
    throw e;
  }
  return d;
}
const get = (p, q = {}) => api(p + '?' + new URLSearchParams(Object.entries(q).filter(([, v]) => v !== '' && v != null)));
async function act(path, body, okMsg) {
  try {
    const r = await api(path, { ...body, request_id: uuid() });
    if (okMsg) toast(okMsg);
    return r;
  } catch (e) { toast(e.message, 1); throw e; }
}

/* ------------------------------------------------------------------ generic UI pieces */
function tbl(rows, cols, opts = {}) {
  if (!rows || !rows.length) return `<p class="mut">${opts.empty || 'Nothing to show.'}</p>`;
  cols = cols || Object.keys(rows[0]).filter(k => typeof rows[0][k] !== 'object' || rows[0][k] === null);
  const lab = c => (Array.isArray(c) ? c[1] : c).replace(/_/g, ' '), key = c => Array.isArray(c) ? c[0] : c;
  const cell = (r, c) => {
    const k = key(c), v = r[k];
    if (Array.isArray(c) && c[2]) return c[2](v, r);
    if (/status|state|stage|flag|severity|mode$/.test(k)) return badge(v);
    return esc(fmt(v));
  };
  const num = c => typeof rows[0][key(c)] === 'number' && !/id$/.test(key(c));
  return `<div class="tw"><table><thead><tr>${cols.map(c => `<th class="${num(c) ? 'n' : ''}">${esc(lab(c))}</th>`).join('')}${opts.act ? '<th></th>' : ''}</tr></thead><tbody>${
    rows.map((r, i) => `<tr data-i="${i}" ${opts.click ? 'style="cursor:pointer"' : ''}>${cols.map(c => `<td class="${num(c) ? 'n' : ''}">${cell(r, c)}</td>`).join('')}${opts.act ? `<td style="white-space:nowrap">${opts.act(r, i)}</td>` : ''}</tr>`).join('')}</tbody></table></div>`;
}

function kv(o, keys) {
  keys = keys || Object.keys(o).filter(k => typeof o[k] !== 'object' || o[k] === null);
  return `<div class="grid">${keys.map(k => `<div class="kpi"><div class="l">${esc(k.replace(/_/g, ' '))}</div><div class="v" style="font-size:15px">${/status/.test(k) ? badge(o[k]) : esc(fmt(o[k]))}</div></div>`).join('')}</div>`;
}

const kpi = (l, v, note, icon = 'chart-bar') => `<div class="card kpi dv-reveal"><div class="kpi-top"><div class="l">${esc(l)}</div><span class="kpi-icon">${ico(icon)}</span></div><div class="v">${v}</div>${note ? `<div class="note">${note}</div>` : ''}</div>`;
const opts = (arr, v, l, blank = true) => (blank ? '<option value="">—</option>' : '') + arr.map(x => `<option value="${esc(x[v])}">${esc(typeof l === 'function' ? l(x) : x[l])}</option>`).join('');
const siteMachines = () => S.boot.machines.filter(m => m.site_id === S.site);

function modal(html) {
  const m = $('#modal');
  m.innerHTML = `<div class="box">${html}</div>`;
  m.classList.remove('hidden');
  m.onclick = e => { if (e.target === m) closeModal(); };
  return m;
}
function closeModal() { $('#modal').classList.add('hidden'); $('#modal').innerHTML = ''; }

/* fields: [name, label, type, options|default, required] ; type: text|number|date|select|textarea|check */
function formModal(title, fields, submit, note) {
  const f = fields.map(([n, l, t = 'text', o, req]) => {
    const full = t === 'textarea' ? ' full' : '';
    let inp = t === 'select' ? `<select name="${n}">${o}</select>`
      : t === 'textarea' ? `<textarea name="${n}" rows="3">${esc(o || '')}</textarea>`
        : t === 'check' ? `<input type="checkbox" name="${n}" ${o ? 'checked' : ''}>`
          : `<input name="${n}" type="${t}" ${t === 'number' ? 'step="any"' : ''} value="${esc(o ?? '')}">`;
    return `<label class="${full}">${esc(l)}${req ? ' *' : ''}${inp}<span class="err" data-f="${n}"></span></label>`;
  }).join('');
  const m = modal(`<h2 style="margin-top:0">${esc(title)}</h2>${note ? `<p class="mut" style="margin-bottom:12px">${note}</p>` : ''}<form class="form">${f}<div class="full row" style="margin-top:6px"><button class="btn">${ico('check-circle')} Save</button><button type="button" class="btn sec" onclick="closeModal()">Cancel</button><span class="err" data-f="_"></span></div></form>`);
  $('form', m).onsubmit = async e => {
    e.preventDefault();
    const fd = {};
    const btn = $('button', e.target);
    btn.disabled = true;
    fields.forEach(([n, , t]) => {
      const el = e.target.elements[n];
      fd[n] = t === 'check' ? el.checked : t === 'number' ? (el.value === '' ? null : +el.value) : el.value;
    });
    m.querySelectorAll('.err').forEach(x => x.textContent = '');
    try { await submit(fd); closeModal(); route(); }
    catch (er) { (m.querySelector(`[data-f="${er.field}"]`) || m.querySelector('[data-f="_"]')).textContent = er.message; btn.disabled = false; }
  };
  fields.forEach(([n, , t, o, r, def]) => { if (t === 'select' && def != null) $('form', m).elements[n].value = def; });
}

async function download(name, q) {
  const r = await fetch(API_BASE + '/api/export/' + name + '?' + new URLSearchParams(q), { headers: { Authorization: 'Bearer ' + S.tok } });
  if (!r.ok) return toast((await r.json()).error, 1);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await r.blob());
  a.download = name + '.csv';
  a.click();
}

async function pdfOpen(kind, q) {
  const w = window.open('', '_blank');
  try {
    const r = await fetch(API_BASE + '/api/pdf/' + kind + '?' + new URLSearchParams(q), { headers: { Authorization: 'Bearer ' + S.tok } });
    if (!r.ok) throw new Error((await r.json()).error || 'Could not make the PDF');
    const url = URL.createObjectURL(await r.blob());
    if (w) w.location = url;
    else { const a = document.createElement('a'); a.href = url; a.download = kind + '.pdf'; a.click(); }
  } catch (e) { if (w) w.close(); toast(e.message, 1); }
}

/* Generic list page: search, filters, pagination, CSV export, row click, toolbar actions. */
async function listPage(el, cfg) {
  const st = cfg.state || (cfg.state = { page: 1, q: '', f: {} });
  const q = { page: st.page, size: cfg.size || 25, q: st.q, ...st.f, ...(cfg.q || {}) };
  if (cfg.siteScoped !== false) q.site = S.site;
  let d;
  try { d = await get('list/' + cfg.res, q); }
  catch (e) { el.innerHTML = `<div class="card err">${esc(e.message)}</div>`; return; }
  const tools = (cfg.actions || []).filter(a => !a.perm || can(...[].concat(a.perm))).map((a, i) => `<button class="btn ${i ? 'sec' : ''}" data-a="${i}">${ico(i ? 'sliders' : 'plus')} ${esc(a.label)}</button>`).join('');
  el.innerHTML = `<div class="row noprint" style="margin-bottom:10px"><label>Search<input id="lq" value="${esc(st.q)}" placeholder="Search…"></label>${
    d.filters.map(f => `<label>${esc(f.replace(/_/g, ' '))}<input data-f="${f}" value="${esc(st.f[f] || '')}" size="11"></label>`).join('')}
    <button class="btn sec" id="lgo">${ico('magnifying-glass')} Apply</button><button class="btn sec" id="lclr">Clear</button><button class="btn sec" id="lcsv">${ico('export')} Export CSV</button><span style="flex:1"></span>${tools}</div>
    <div class="mut" style="margin-bottom:6px">${d.total} record(s)${cfg.note ? ' · ' + cfg.note : ''}</div>${tbl(d.rows, cfg.cols, { click: !!cfg.onRow, act: cfg.rowAct })}
    <div class="row noprint" style="margin-top:10px;align-items:center"><button class="btn sec sm" id="lprev" ${st.page <= 1 ? 'disabled' : ''}>Previous</button><span class="mut">Page ${st.page} of ${Math.max(1, Math.ceil(d.total / d.size))}</span><button class="btn sec sm" id="lnext" ${st.page * d.size >= d.total ? 'disabled' : ''}>Next</button></div>`;
  const apply = () => { st.q = $('#lq', el).value; el.querySelectorAll('[data-f]').forEach(i => st.f[i.dataset.f] = i.value); st.page = 1; listPage(el, cfg); };
  $('#lgo', el).onclick = apply;
  $('#lq', el).onkeydown = e => e.key === 'Enter' && apply();
  $('#lclr', el).onclick = () => { cfg.state = { page: 1, q: '', f: {} }; listPage(el, cfg); };
  $('#lcsv', el).onclick = () => download(cfg.res, Object.fromEntries(Object.entries(q).filter(([k, v]) => v !== '' && k !== 'page' && k !== 'size')));
  $('#lprev', el).onclick = () => { st.page--; listPage(el, cfg); };
  $('#lnext', el).onclick = () => { st.page++; listPage(el, cfg); };
  el.querySelectorAll('[data-a]').forEach(b => b.onclick = () => cfg.actions.filter(a => !a.perm || can(...[].concat(a.perm)))[b.dataset.a].fn());
  if (cfg.onRow) el.querySelectorAll('tbody tr').forEach(tr => tr.onclick = e => { if (e.target.closest('button')) return; cfg.onRow(d.rows[tr.dataset.i]); });
  if (cfg.rowBind) cfg.rowBind(el, d.rows);
}

/* ------------------------------------------------------------------ session, layout, routing */
const USERS = [
  ['admin', 'Admin', 'Everything incl. simulator, reset and masters', 'shield-check', 'Both sites'],
  ['supervisor', 'Plant supervisor', 'Production, shift close, corrections', 'factory', 'Both sites'],
  ['helper', 'Machine helper (Jalgaon only)', 'Weighment station only', 'scales', 'JLG only'],
  ['vrkhelper', 'Machine helper (Varkhedi only)', 'Site isolation check', 'scales', 'VRK only'],
  ['stores', 'Stores', 'GRN, issues, transfers, stock counts', 'package', 'Both sites'],
  ['dispatch', 'Dispatch', 'Shipments, scanning, returns', 'truck', 'Both sites'],
  ['management', 'Management', 'Read-only overview', 'chart-bar', 'Both sites'],
  ['accounts', 'Accounts', 'Costing, quote calc, accounting sync', 'currency-inr', 'Both sites'],
  ['hr', 'HR / payroll', 'Attendance and wages', 'users', 'Both sites'],
  ['sales', 'Sales', 'Leads, quotes, orders', 'clipboard-text', 'Both sites'],
  ['comms', 'Communications', 'Inbox, templates, campaigns', 'chats', 'Both sites']
];

function logout() { window.SG3D?.destroyAll(); window.SGCharts?.destroyAll(); S.tok = ''; localStorage.removeItem('tok'); S.me = null; location.hash = ''; render(); }
async function login(u) { try { const r = await api('login', { username: u }); S.tok = r.token; localStorage.tok = r.token; location.hash = '#/'; await start(); } catch (e) { toast(e.message, 1); } }
async function start() {
  S.me = await get('me'); S.boot = await get('boot');
  if (!S.boot.sites.some(s => s.id === S.site)) S.site = S.boot.sites[0].id;
  render();
}

const ICONS = {
  dashboard: 'gauge', walkthrough: 'play',
  batches: 'factory', shift: 'clipboard-text', mattxn: 'arrows-clockwise', coating: 'sliders', scrap: 'recycle', conversions: 'arrows-clockwise',
  station: 'scales', bundles: 'qr-code', printjobs: 'printer', readings: 'gauge', exceptions: 'warning',
  inventory: 'package', ledger: 'database', transfers: 'truck', stocktakes: 'check-circle', returns: 'recycle',
  shipments: 'truck', orders: 'clipboard-text',
  prs: 'clipboard-text', pos: 'package', grns: 'check-circle', srn: 'recycle',
  costing: 'currency-inr', whatif: 'sliders', costruns: 'shield-check', recipes: 'database',
  perf: 'chart-bar', wos: 'wrench', pm: 'sliders', downtime: 'warning',
  meters: 'lightning', power: 'lightning',
  attendance: 'users', payroll: 'currency-inr', employees: 'user-circle',
  leads: 'users', quotes: 'file-pdf', customers: 'user-circle',
  inbox: 'chats', templates: 'clipboard-text', campaigns: 'play', automations: 'arrows-clockwise', outbox: 'export', consents: 'shield-check',
  reports: 'download-simple', health: 'shield-check',
  masters: 'database', devices: 'scales', integrations: 'arrows-clockwise',
  users: 'users', audit: 'shield-check', demo: 'sliders'
};

const NAV = [
  ['Overview', [['dashboard', 'Dashboard', ['view.ops', 'view.station', 'view.hr', 'view.sales']], ['walkthrough', 'Guided walkthrough', null]]],
  ['Production', [['batches', 'Batches', 'view.ops'], ['shift', 'Shift report & close', 'view.station'], ['mattxn', 'Material issue / consumption', 'view.ops'], ['coating', 'Coating mix', 'view.ops'], ['scrap', 'Scrap & regrind', 'view.ops'], ['conversions', 'Conversion / rework', 'view.ops']]],
  ['Weighment & Labels', [['station', 'Weighment station', 'weigh'], ['bundles', 'Bundle registry', 'view.station'], ['printjobs', 'Print jobs', 'view.station'], ['readings', 'Scale readings', 'view.station'], ['exceptions', 'Exceptions', 'view.station']]],
  ['Inventory & Stores', [['inventory', 'Stock summary', 'view.ops'], ['ledger', 'Stock ledger', 'view.ops'], ['transfers', 'Transfers', 'view.ops'], ['stocktakes', 'Stock counts', 'view.ops'], ['returns', 'Returns inspection', 'view.ops']]],
  ['Dispatch', [['shipments', 'Shipments & scanning', ['dispatch', 'view.ops']], ['orders', 'Orders', ['view.sales', 'view.ops']]]],
  ['Procurement', [['prs', 'Purchase requests', 'view.ops'], ['pos', 'Purchase orders', 'view.ops'], ['grns', 'Goods receipts', 'view.ops'], ['srn', 'Supplier returns', 'view.ops']]],
  ['Costing', [['costing', 'Standard vs actual', 'view.cost'], ['whatif', 'What-if & quote calculator', ['view.cost', 'quotecalc']], ['costruns', 'Locked cost runs', 'view.cost'], ['recipes', 'BOM / recipes', 'view.ops']]],
  ['Machines & Maintenance', [['perf', 'Machine performance', 'view.ops'], ['wos', 'Work orders', 'view.ops'], ['pm', 'Preventive schedule', 'view.ops'], ['downtime', 'Downtime', 'view.ops']]],
  ['Electricity', [['meters', 'Meter readings', 'view.ops'], ['power', 'Bill reconciliation', 'view.ops']]],
  ['People & Payroll', [['attendance', 'Attendance', 'view.hr'], ['payroll', 'Payroll', 'view.hr'], ['employees', 'Employees', 'view.hr']]],
  ['Sales', [['leads', 'Leads & CRM', 'view.sales'], ['quotes', 'Quotes', 'view.sales'], ['customers', 'Customers & suppliers', ['view.sales', 'view.ops']]]],
  ['Communications', [['inbox', 'Inbox', 'view.comms'], ['templates', 'Templates', 'view.comms'], ['campaigns', 'Campaigns', 'view.comms'], ['automations', 'Automations', 'view.comms'], ['outbox', 'Outbox & delivery', ['view.comms', 'view.sales']], ['consents', 'Consent & opt-out', 'view.comms']]],
  ['Reports', [['reports', 'Reports & exports', ['view.ops', 'view.hr', 'view.sales', 'view.cost']], ['health', 'Data health', ['view.ops', 'view.hr']]]],
  ['Masters & Settings', [['masters', 'Masters', ['view.ops', 'masters']], ['devices', 'Devices', 'view.station'], ['integrations', 'Integrations', ['integ', 'view.cost']]]],
  ['Administration', [['users', 'Users & roles', 'admin'], ['audit', 'Audit log', 'admin'], ['demo', 'System control', 'admin']]],
];
const allowed = p => !p || can(...[].concat(p));

function openCmdk() {
  if (!S.me) return;
  const items = NAV.flatMap(([g, arr]) => arr.filter(i => allowed(i[2])).map(([k, l]) => ({ g, k, l })));
  const box = $('#cmdk');
  box.innerHTML = `<div class="box"><div class="row" style="align-items:center"><span style="font-size:18px;color:var(--teal)">${ico('magnifying-glass')}</span><input id="cmdin" style="flex:1;border:0;box-shadow:none;font-size:15px" placeholder="Jump to module or paste Bundle UID (e.g. JLG-M01-...)..." autofocus><span class="kbd">ESC</span></div><div class="cmd-list" id="cmdlist"></div></div>`;
  box.classList.remove('hidden');
  box.onclick = e => { if (e.target === box) closeCmdk(); };
  const paint = q => {
    const t = q.trim().toLowerCase();
    const hits = items.filter(x => !t || x.l.toLowerCase().includes(t) || x.g.toLowerCase().includes(t) || x.k.includes(t));
    const jumpUid = t && /^[a-z]{3}-m\d+/i.test(t) ? `<button class="cmd-item" data-hash="#/bundles?uid=${esc(q.trim().toUpperCase())}"><span>${ico('qr-code')} Open bundle <b>${esc(q.trim().toUpperCase())}</b></span><span class="badge b-sim">Bundle</span></button>` : '';
    $('#cmdlist', box).innerHTML = jumpUid + (hits.slice(0, 14).map(x => `<button class="cmd-item" data-hash="#/${x.k}"><span>${ico(ICONS[x.k] || 'cube')} ${esc(x.l)}</span><span class="mut" style="font-size:12px">${esc(x.g)}</span></button>`).join('') || '<p class="mut" style="padding:8px">No matching modules.</p>');
    box.querySelectorAll('[data-hash]').forEach(b => b.onclick = () => { closeCmdk(); location.hash = b.dataset.hash; });
  };
  paint('');
  $('#cmdin', box).oninput = e => paint(e.target.value);
  $('#cmdin', box).onkeydown = e => { if (e.key === 'Enter') { const first = $('#cmdlist .cmd-item', box); if (first) first.click(); } };
  setTimeout(() => $('#cmdin', box)?.focus(), 10);
}
function closeCmdk() { $('#cmdk').classList.add('hidden'); $('#cmdk').innerHTML = ''; }

window.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openCmdk(); }
  if (e.key === 'Escape') { closeCmdk(); closeModal(); }
});

function observeReveals() {
  const els = document.querySelectorAll('.dv-reveal');
  if (!els.length) return;
  if (typeof IntersectionObserver === 'undefined') { els.forEach(e => e.classList.add('is-visible')); return; }
  const io = new IntersectionObserver(entries => {
    entries.forEach((en, idx) => {
      if (en.isIntersecting) {
        en.target.style.transitionDelay = `${Math.min(idx * 35, 220)}ms`;
        en.target.classList.add('is-visible');
        io.unobserve(en.target);
      }
    });
  }, { threshold: 0.05 });
  els.forEach(el => io.observe(el));
}

function render() {
  if (!S.tok || !S.me) return renderLogin();
  window.SG3D?.destroyAll();
  const cur = (location.hash.slice(2).split('?')[0]) || 'dashboard';
  const initials = S.me.name.split(' ').map(w => w[0]).slice(0, 2).join('').toUpperCase();
  $('#app').innerHTML = `<div class="shell ${S.collapsed ? 'collapsed' : ''}"><div class="side-backdrop" id="sback" onclick="toggleMobileNav(false)"></div><nav class="side" id="side"><div class="brand"><img src="/logo.webp" alt="" onerror="this.remove()"><div class="brand-text"><span class="brand-title">Sanghavi ERP</span><span class="brand-sub">Manufacturing Suite</span></div><button class="icon-btn hamb" style="margin-left:auto" onclick="toggleMobileNav(false)" title="Close menu">&times;</button></div>${
    NAV.map(([g, items]) => {
      const vis = items.filter(i => allowed(i[2]));
      return vis.length ? `<h6>${g}</h6>` + vis.map(([k, l]) => `<a href="#/${k}" title="${esc(l)}" class="${k === cur ? 'on' : ''}">${ico(ICONS[k] || 'cube')}<span>${l}</span></a>`).join('') : '';
    }).join('')}</nav>
  <div class="main"><header class="top">
    <button class="icon-btn hamb" onclick="toggleMobileNav()" title="Menu">${ico('sidebar-simple')}</button>
    <button class="icon-btn desk-collapse" onclick="toggleSidebar()" title="Collapse sidebar">${ico('sidebar-simple')}</button>
    <select id="site" class="site-select" title="Active factory site">${S.boot.sites.map(s => `<option value="${s.id}" ${s.id === S.site ? 'selected' : ''}>${esc(s.code)} · ${esc(s.name)}</option>`).join('')}</select>
    <button class="cmd-trigger" onclick="openCmdk()">${ico('magnifying-glass')} <span class="cmd-label">Quick jump</span> <span class="kbd">Ctrl K</span></button>
    <span class="sp"></span>
    <span class="badge top-date">Date ${esc(S.me.biz_date)}</span>
    ${S.me.demo_mode ? '<span class="badge b-sim top-sim">SIMULATED</span>' : ''}
    ${S.offline ? `<span class="badge b-warn">${ico('wifi-slash')} OFFLINE · ${S.queue.length}</span>` : ''}
    <label class="offline-toggle"><input type="checkbox" id="offt" ${S.offline ? 'checked' : ''}> <span>Offline</span></label>
    <button class="icon-btn" onclick="toggleTheme()" title="Toggle light/dark mode">${ico(S.theme === 'dark' ? 'sun' : 'moon')}</button>
    <div class="user-pill"><span class="user-avatar">${esc(initials)}</span><span class="user-name">${esc(S.me.name)}</span> <span class="badge">${esc(S.me.role)}</span></div>
    <button class="btn sec sm" onclick="logout()">${ico('sign-out')} Switch</button>
  </header>
  <main class="page dv-page-enter" id="page"></main></div></div>`;
  $('#site').onchange = e => { S.site = +e.target.value; localStorage.site = S.site; route(); };
  $('#offt').onchange = e => setOffline(e.target.checked);
  route();
}

async function setOffline(on) {
  S.offline = on; localStorage.offline = on ? '1' : '0';
  if (!on && S.queue.length) {
    try {
      const res = await api('offline/replay', { items: S.queue });
      S.queue = []; localStorage.queue = '[]';
      modal(`<h2 style="margin-top:0">Offline queue replayed</h2><p class="mut">Each queued scan was sent once with its own key. Conflicts are shown, not hidden.</p>${tbl(res, ['uuid', 'uid', 'status', 'error'])}<div style="margin-top:12px"><button class="btn" onclick="closeModal()">OK</button></div>`);
    } catch (e) { toast(e.message, 1); }
  }
  render();
}

function renderLogin() {
  window.SG3D?.destroyAll();
  window.SGCharts?.destroyAll();
  $('#app').innerHTML = `<div class="login-shell"><canvas class="login-canvas" id="logincv"></canvas><div class="login dv-page-enter"><div class="card">
    <div class="row" style="align-items:center;justify-content:space-between;margin-bottom:14px">
      <div class="row" style="align-items:center;gap:12px">
        <img src="/logo.webp" style="height:38px;border-radius:8px" onerror="this.remove()">
        <div><h1 style="margin:0">Sanghavi Unbreakable ERP</h1>
        <p class="sub">Fictional plant data with simulated scale, printer, WhatsApp &amp; accounting. Pick a user role to explore permissions enforced by the server.</p></div>
      </div>
      <button class="icon-btn" onclick="toggleTheme()" title="Toggle light/dark mode">${ico(S.theme === 'dark' ? 'sun' : 'moon')}</button>
    </div>
    <div class="ucards">${USERS.map(([u, n, d, icon]) => `<button class="role-btn" onclick="login('${u}')"><span class="role-top"><b>${esc(n)}</b>${ico(icon)}</span><span class="mut">${esc(d)}</span><code>${u}</code></button>`).join('')}</div>
  </div></div></div>`;
  window.SG3D?.mountLoginHero($('#logincv'));
}

window.addEventListener('hashchange', () => { if (S.me) render(); });

async function route() {
  const [k, qs] = location.hash.slice(2).split('?');
  const key = k || 'dashboard';
  const params = Object.fromEntries(new URLSearchParams(qs || ''));
  const el = $('#page');
  if (!el) return;
  window.SGCharts?.destroyAll();
  window.SG3D?.destroyAll();
  toggleMobileNav(false);
  const item = NAV.flatMap(g => g[1]).find(i => i[0] === key);
  if (item && !allowed(item[2])) {
    el.innerHTML = `<div class="card"><h1>Not available for your role</h1><p class="sub">The server would refuse this too. Switch to a role that has access.</p></div>`;
    return;
  }
  const fn = PAGES[key];
  if (!fn) { el.innerHTML = '<div class="card"><h1>Page not found</h1></div>'; return; }
  el.innerHTML = '<div class="card mut">Loading telemetry…</div>';
  try {
    await fn(el, params);
    observeReveals();
  } catch (e) {
    el.innerHTML = `<div class="card"><h1>Could not load</h1><p class="err">${esc(e.message)}</p></div>`;
  }
}

const head = (t, s, right = '') => `<div class="page-head"><div><h1>${esc(t)}</h1>${s ? `<p class="sub">${s}</p>` : ''}</div><div class="row noprint">${right}</div></div>`;
const PAGES = {};
const simpleList = (title, sub, cfg) => async el => { el.innerHTML = head(title, sub) + '<div id="lp"></div>'; await listPage($('#lp', el), cfg); };

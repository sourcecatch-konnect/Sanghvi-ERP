/* Sanghavi ERP — Design Vault ApexCharts Bridge (zero client-side business math; renders server aggregates) */
window.SGCharts = (() => {
  const active = [];
  function destroyAll() {
    while (active.length) {
      try { active.pop().destroy(); } catch {}
    }
  }
  const isDark = () => document.documentElement.getAttribute('data-theme') === 'dark';
  const baseCfg = () => ({
    chart: {
      background: 'transparent',
      toolbar: { show: false },
      fontFamily: 'Inter, system-ui, sans-serif',
      animations: { enabled: true, easing: 'easeinout', speed: 420 }
    },
    theme: { mode: isDark() ? 'dark' : 'light' },
    grid: { borderColor: isDark() ? '#212c38' : '#e2e8ec', strokeDashArray: 3 },
    dataLabels: { enabled: false }
  });

  function mount(el, options) {
    if (!el || typeof window.ApexCharts !== 'function') return null;
    try {
      const merged = {
        ...baseCfg(),
        ...options,
        chart: { ...baseCfg().chart, ...(options.chart || {}) }
      };
      const ch = new window.ApexCharts(el, merged);
      ch.render();
      active.push(ch);
      return ch;
    } catch {
      return null;
    }
  }

  function renderDashboardCharts(prodEl, stockEl, data) {
    const util = data.machine_utilisation_7d || [];
    if (prodEl && util.length) {
      mount(prodEl, {
        chart: { type: 'bar', height: 265, stacked: false },
        series: [
          { name: 'Actual kg (7d)', type: 'column', data: util.map(m => Number(m.actual_kg || 0)) },
          { name: 'Utilisation %', type: 'line', data: util.map(m => Number(m.utilisation_pct || 0)) }
        ],
        colors: ['#0f8b7d', '#2563eb'],
        stroke: { width: [0, 3], curve: 'smooth' },
        plotOptions: { bar: { borderRadius: 6, columnWidth: '48%' } },
        xaxis: { categories: util.map(m => m.machine) },
        yaxis: [
          { title: { text: 'Actual kg' }, labels: { formatter: v => Math.round(v).toLocaleString('en-IN') } },
          { opposite: true, max: 120, title: { text: 'Util %' }, labels: { formatter: v => `${Math.round(v)}%` } }
        ]
      });
    }

    const stock = data.stock_by_location || [];
    if (stockEl && stock.length) {
      const labels = stock.map(s => s.location || s.warehouse || s.sku || 'Stock');
      const vals = stock.map(s => Number(s.kg ?? s.qty ?? s.bundles ?? 0));
      mount(stockEl, {
        chart: { type: 'donut', height: 265 },
        series: vals.some(v => v > 0) ? vals : [1],
        labels: vals.some(v => v > 0) ? labels : ['No stock'],
        colors: ['#0f8b7d', '#2563eb', '#14b8a6', '#f59e0b', '#6366f1', '#10b981'],
        legend: { position: 'bottom' },
        plotOptions: { pie: { donut: { size: '64%' } } }
      });
    }
  }

  function renderCostChart(el, stdComp, actComp) {
    if (!el || !stdComp || !actComp) return;
    const keys = [...new Set([...Object.keys(stdComp), ...Object.keys(actComp)])];
    if (!keys.length) return;
    mount(el, {
      chart: { type: 'bar', height: 260 },
      series: [
        { name: 'Standard ₹/kg', data: keys.map(k => Number(stdComp[k] || 0)) },
        { name: 'Actual ₹/kg', data: keys.map(k => Number(actComp[k] || 0)) }
      ],
      colors: ['#0f8b7d', '#f59e0b'],
      plotOptions: { bar: { borderRadius: 6, columnWidth: '52%' } },
      xaxis: { categories: keys.map(k => k.replace(/_/g, ' ')) }
    });
  }

  function renderPerfChart(el, machines) {
    if (!el || !machines || !machines.length) return;
    mount(el, {
      chart: { type: 'bar', height: 260 },
      series: [
        { name: 'Utilisation %', data: machines.map(m => Number(m.utilisation_pct || 0)) },
        { name: 'Rejection %', data: machines.map(m => Number(m.rejection_pct || 0)) }
      ],
      colors: ['#0f8b7d', '#dc2626'],
      plotOptions: { bar: { borderRadius: 6, columnWidth: '50%' } },
      xaxis: { categories: machines.map(m => m.machine) }
    });
  }

  function renderPowerChart(el, rec) {
    if (!el || !rec || !rec.by_shift) return;
    const shifts = Object.entries(rec.by_shift);
    mount(el, {
      chart: { type: 'bar', height: 240 },
      series: [{ name: 'kWh', data: [...shifts.map(([, v]) => Number(v || 0)), Number(rec.bill?.billed_kwh || 0)] }],
      colors: ['#0f8b7d', '#2563eb', '#f59e0b'],
      plotOptions: { bar: { distributed: true, borderRadius: 6, columnWidth: '48%' } },
      legend: { show: false },
      xaxis: { categories: [...shifts.map(([k]) => `${k} metered`), 'Utility billed'] }
    });
  }

  return { destroyAll, renderDashboardCharts, renderCostChart, renderPerfChart, renderPowerChart };
})();

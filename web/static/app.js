/* PI4 BTC Miner — dashboard client */

let hashrateChart = null;
let metricsChart = null;
let lastStatus = {};

function formatUptime(seconds) {
  if (seconds == null) return '—';
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

function formatHashrate(khs) {
  if (khs == null || khs === 0) return '0 kH/s';
  if (khs >= 1000) return `${(khs / 1000).toFixed(3)} MH/s`;
  return `${khs.toFixed(2)} kH/s`;
}

function formatPrice(price, currency) {
  if (price == null) return '—';
  const sym = (currency || 'USD').toUpperCase() === 'USD' ? '$' : '';
  return `${sym}${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function setText(id, text) {
  const el = document.getElementById(id);
  if (el) el.textContent = text;
}

function setHint(id, text, ok) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = text;
  el.className = 'hint ' + (ok ? 'ok' : 'err');
}

/* Navigation */
document.querySelectorAll('.nav-item').forEach((btn) => {
  btn.addEventListener('click', () => {
    const view = btn.dataset.view;
    document.querySelectorAll('.nav-item').forEach((b) => b.classList.remove('active'));
    document.querySelectorAll('.view').forEach((v) => v.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById(`view-${view}`)?.classList.add('active');
    if (view === 'metrics') loadMetricsView();
    if (view === 'system') { refreshLogs(); refreshSystem(); }
  });
});

/* Gauges */
function updateGauge(el, value, max) {
  const pct = Math.min(100, Math.max(0, (value / max) * 100));
  let ring = el.querySelector('.gauge-ring');
  if (!ring) {
    ring = document.createElement('div');
    ring.className = 'gauge-ring';
    const val = document.createElement('span');
    val.className = 'gauge-value';
    ring.appendChild(val);
    const label = document.createElement('div');
    label.className = 'gauge-label';
    label.textContent = el.dataset.label || '';
    el.appendChild(ring);
    el.appendChild(label);
  }
  ring.style.setProperty('--pct', `${pct}%`);
  ring.style.background = `conic-gradient(var(--accent) ${pct}%, var(--surface-2) 0)`;
  const unit = el.dataset.unit || '';
  const display = value != null ? `${Number(value).toFixed(value < 10 ? 1 : 0)}${unit}` : '—';
  ring.querySelector('.gauge-value').textContent = display;
}

function updateGauges(data) {
  document.querySelectorAll('.gauge[data-gauge]').forEach((el) => {
    const key = el.dataset.gauge;
    const max = parseFloat(el.dataset.max) || 100;
    updateGauge(el, data[key] ?? 0, max);
  });

  const statusRing = document.getElementById('miner-status-ring');
  if (statusRing) {
    statusRing.textContent = data.mining ? 'ON' : 'OFF';
    statusRing.className = 'status-ring ' + (data.mining ? 'mining' : 'stopped');
  }
}

/* Charts */
function buildChartConfig(series10, series1h, series1d) {
  const labels = [];
  const maxLen = Math.max(series10.length, series1h.length, series1d.length, 1);
  for (let i = 0; i < maxLen; i++) labels.push('');

  const toData = (series) => {
    const arr = new Array(maxLen).fill(null);
    series.forEach((p, i) => { arr[i] = p.v / 1000; });
    return arr;
  };

  return {
    type: 'line',
    data: {
      labels,
      datasets: [
        {
          label: 'Hashrate-10m',
          data: toData(series10),
          borderColor: '#5ac8fa',
          backgroundColor: 'transparent',
          tension: 0.35,
          pointRadius: 0,
          borderWidth: 2,
        },
        {
          label: 'Hashrate-1h',
          data: toData(series1h),
          borderColor: '#bf5af2',
          backgroundColor: 'transparent',
          tension: 0.35,
          pointRadius: 0,
          borderWidth: 2,
        },
        {
          label: 'Hashrate-1d',
          data: toData(series1d),
          borderColor: '#7c5cbf',
          backgroundColor: 'transparent',
          tension: 0.35,
          pointRadius: 0,
          borderWidth: 2,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: false },
      },
      scales: {
        x: {
          display: true,
          grid: { color: 'rgba(255,255,255,0.05)' },
          ticks: { color: '#9aa0a6', maxTicksLimit: 8 },
        },
        y: {
          display: true,
          title: { display: true, text: 'MH/s', color: '#9aa0a6' },
          grid: { color: 'rgba(255,255,255,0.06)' },
          ticks: { color: '#9aa0a6' },
          beginAtZero: true,
        },
      },
    },
  };
}

async function refreshChart() {
  try {
    const res = await fetch('/api/chart');
    if (res.status === 401) return;
    const data = await res.json();
    const canvas = document.getElementById('hashrate-chart');
    if (!canvas || typeof Chart === 'undefined') return;

    const cfg = buildChartConfig(
      data.hashrate_10m || [],
      data.hashrate_1h || [],
      data.hashrate_1d || []
    );

    if (hashrateChart) {
      hashrateChart.data = cfg.data;
      hashrateChart.update('none');
    } else {
      hashrateChart = new Chart(canvas, cfg);
    }
  } catch (e) {
    console.warn('Chart refresh failed', e);
  }
}

async function loadMetricsView() {
  try {
    const res = await fetch('/api/metrics');
    if (res.status === 401) return;
    const data = await res.json();
    const canvas = document.getElementById('metrics-chart');
    const summary = document.getElementById('metrics-summary');

    if (summary) {
      summary.textContent = JSON.stringify({
        samples: data.samples?.length || 0,
        best_difficulty_all: data.best_difficulty_all,
        best_difficulty_boot: data.best_difficulty_boot,
        latest: data.samples?.slice(-3) || [],
      }, null, 2);
    }

    if (canvas && typeof Chart !== 'undefined') {
      const samples = data.samples || [];
      const labels = samples.map((s) => new Date(s.t * 1000).toLocaleTimeString());
      const values = samples.map((s) => s.hr_khs / 1000);

      if (metricsChart) {
        metricsChart.data.labels = labels;
        metricsChart.data.datasets[0].data = values;
        metricsChart.update('none');
      } else {
        metricsChart = new Chart(canvas, {
          type: 'line',
          data: {
            labels,
            datasets: [{
              label: 'MH/s',
              data: values,
              borderColor: '#f5a623',
              backgroundColor: 'rgba(245,166,35,0.1)',
              fill: true,
              tension: 0.3,
              pointRadius: 0,
            }],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
              x: { ticks: { color: '#9aa0a6', maxTicksLimit: 10 }, grid: { color: 'rgba(255,255,255,0.05)' } },
              y: { ticks: { color: '#9aa0a6' }, grid: { color: 'rgba(255,255,255,0.06)' }, beginAtZero: true },
            },
          },
        });
      }
    }
    window._metricsExport = data;
  } catch (e) {
    console.warn('Metrics load failed', e);
  }
}

function exportMetrics() {
  if (!window._metricsExport) {
    loadMetricsView().then(() => {
      if (window._metricsExport) downloadJson(window._metricsExport, 'pi4-btc-miner-metrics.json');
    });
    return;
  }
  downloadJson(window._metricsExport, 'pi4-btc-miner-metrics.json');
}

function downloadJson(obj, filename) {
  const blob = new Blob([JSON.stringify(obj, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
}

/* Status */
async function refreshStatus() {
  try {
    const res = await fetch('/api/status');
    if (res.status === 401) {
      window.location.href = '/login';
      return;
    }
    const data = await res.json();
    lastStatus = data;

    setText('kpi-hashrate', formatHashrate(data.hashrate_khs));
    setText('kpi-hashrate-expected', `${data.expected_hashrate_mhs?.toFixed(2) || '—'} MH/s`);
    setText('kpi-shares', data.accepted ?? '0');
    setText('kpi-rejected', `${data.rejected ?? 0} rejected (${data.rejected_percent ?? 0}%)`);
    setText('kpi-efficiency', data.efficiency_j_per_mh != null ? `${data.efficiency_j_per_mh} W/MH` : '—');
    setText('kpi-best-diff', data.best_difficulty_all_fmt || '—');
    setText('kpi-best-diff-boot', data.best_difficulty_boot_fmt || '—');
    setText('pool-tag', data.pool_host || 'No pool');

    if (window.PI4_KIOSK) {
      setText('kiosk-status', data.mining ? 'Mining' : 'Stopped');
      setText('kpi-temp', data.temperature_c != null ? `${data.temperature_c}°C` : '—');
    }

    if (data.btc_price?.ok) {
      setText('btc-price-value', formatPrice(data.btc_price.price, data.btc_price.currency));
      const changeEl = document.getElementById('btc-price-change');
      if (changeEl && data.btc_price.change_24h_percent != null) {
        const c = data.btc_price.change_24h_percent;
        changeEl.textContent = `${c >= 0 ? '+' : ''}${c.toFixed(2)}% (24h)`;
        changeEl.className = c >= 0 ? 'up' : 'down';
      }
    }

    updateGauges(data);
  } catch (e) {
    console.warn('Status refresh failed', e);
  }
}

async function refreshBtcPrice() {
  try {
    const res = await fetch('/api/btc-price');
    if (res.status === 401) return;
    const data = await res.json();
    if (data.ok) {
      setText('btc-price-value', formatPrice(data.price, data.currency));
      const changeEl = document.getElementById('btc-price-change');
      if (changeEl && data.change_24h_percent != null) {
        const c = data.change_24h_percent;
        changeEl.textContent = `${c >= 0 ? '+' : ''}${c.toFixed(2)}% (24h)`;
        changeEl.className = c >= 0 ? 'up' : 'down';
      }
    }
  } catch (e) {
    console.warn('BTC price refresh failed', e);
  }
}

async function refreshSystem() {
  try {
    const res = await fetch('/api/system');
    if (res.status === 401) return;
    const data = await res.json();
    setText('sys-disk', `${data.disk_used} used / ${data.disk_avail} free (${data.disk_percent})`);
    setText('sys-load', `${data.load_1m} / ${data.load_5m}`);
  } catch (e) {
    console.warn('System refresh failed', e);
  }
}

async function refreshLogs() {
  const el = document.getElementById('miner-log');
  if (!el) return;
  try {
    const res = await fetch('/api/logs?lines=100');
    if (res.status === 401) return;
    const data = await res.json();
    el.textContent = data.lines?.length ? data.lines.join('\n') : '(no log output yet)';
  } catch (e) {
    el.textContent = 'Failed to load logs';
  }
}

/* Miner & config */
async function minerAction(action) {
  setHint('miner-msg', '', true);
  try {
    const res = await fetch(`/api/miner/${action}`, { method: 'POST' });
    const data = await res.json();
    if (!data.ok) {
      setHint('miner-msg', data.error || 'Action failed', false);
      return;
    }
    setHint('miner-msg', `Miner ${action}ed successfully`, true);
    refreshStatus();
    refreshChart();
  } catch (e) {
    setHint('miner-msg', 'Network error', false);
  }
}

async function postConfig(body, msgId) {
  const res = await fetch('/api/config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!data.ok) {
    setHint(msgId, data.error || 'Save failed', false);
    return false;
  }
  setHint(msgId, 'Saved successfully', true);
  refreshStatus();
  return true;
}

async function savePoolConfig(e) {
  e.preventDefault();
  await postConfig({
    pool_url: document.getElementById('pool_url').value,
    btc_address: document.getElementById('btc_address').value,
  }, 'pool-msg');
}

async function saveSettings(e) {
  e.preventDefault();
  const body = {
    cpu_limit_percent: parseInt(document.getElementById('cpu_limit_percent').value, 10),
    threads: parseInt(document.getElementById('threads').value, 10),
    hostname: document.getElementById('hostname').value,
    display: {
      kiosk_enabled: document.getElementById('display_kiosk_enabled')?.checked ?? true,
      hdmi_force_hotplug: document.getElementById('display_hdmi_force_hotplug')?.checked ?? true,
      disable_overscan: document.getElementById('display_disable_overscan')?.checked ?? true,
      resolution_preset: document.getElementById('resolution_preset')?.value || 'auto',
      rotation: parseInt(document.getElementById('display_rotation')?.value || '0', 10),
      gpu_mem: parseInt(document.getElementById('display_gpu_mem')?.value || '128', 10),
    },
  };
  const pw = document.getElementById('portal_password');
  const user = document.getElementById('portal_username');
  if (pw?.value) body.portal_password = pw.value;
  if (user?.value) body.portal_username = user.value;
  const ok = await postConfig(body, 'settings-msg');
  if (ok) {
    if (body.portal_username) setText('portal-username', body.portal_username);
    if (pw) pw.value = '';
    if (user) user.value = '';
    if (body.display) {
      setHint('settings-msg', 'Saved. Reboot the Pi to apply HDMI resolution changes.', true);
    }
  }
}

function applyPreset() {
  const sel = document.getElementById('preset');
  if (sel?.value) document.getElementById('pool_url').value = sel.value;
}

const priceRefreshMs = (window.PI4_BTC_PRICE_REFRESH_SECONDS || 45) * 1000;

setInterval(refreshStatus, 5000);
setInterval(refreshBtcPrice, priceRefreshMs);
setInterval(refreshChart, 30000);

refreshStatus();
refreshBtcPrice();
refreshChart();

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', refreshChart);
}

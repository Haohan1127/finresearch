/* FinResearch 前端：原生 JS，无构建步骤 */
const API = '/api/v1';

const state = {
  token: sessionStorage.getItem('fr_token') || '',
  user: JSON.parse(sessionStorage.getItem('fr_user') || 'null'),
  companies: [],
  current: null,
  ptype: 'annual',
  periods: { annual: [], quarterly: [] },
  period: '',
  metrics: null,
  financials: null,
  insight: null,
  trend: ['revenue', 'net_profit', 'net_margin'],
  trendMode: 'line',
};

const $ = (id) => document.getElementById(id);

/* ---------------- 基础 ---------------- */
function toast(msg, ms = 2600) {
  const el = $('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove('show'), ms);
}

async function api(path, opts = {}) {
  const headers = Object.assign({}, opts.headers || {});
  if (state.token) headers['Authorization'] = 'Bearer ' + state.token;
  let body = opts.body;
  if (body && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  const res = await fetch(API + path, Object.assign({}, opts, { headers, body }));
  const data = await res.json().catch(() => ({ code: 5001, message: '响应解析失败' }));
  if (data.code !== 0) {
    if (data.code === 2001) logout();
    throw new Error(data.message || '请求失败');
  }
  return data.data;
}

/* ---------------- 登录 ---------------- */
async function login(username, password) {
  const btn = $('loginBtn');
  btn.disabled = true;
  btn.textContent = '登录中…';
  try {
    const data = await api('/auth/login', { method: 'POST', body: { username, password } });
    state.token = data.token;
    state.user = data.user;
    sessionStorage.setItem('fr_token', data.token);
    sessionStorage.setItem('fr_user', JSON.stringify(data.user));
    enterApp();
  } catch (e) {
    toast(e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = '登录';
  }
}

function logout() {
  state.token = '';
  state.user = null;
  sessionStorage.removeItem('fr_token');
  sessionStorage.removeItem('fr_user');
  $('app').style.display = 'none';
  $('login').style.display = 'flex';
}

async function enterApp() {
  $('login').style.display = 'none';
  $('app').style.display = 'block';
  $('userName').textContent = state.user ? state.user.username : '';
  await loadCompanies();
  if (state.companies.length && !state.current) {
    selectCompany(state.companies[0].code);
  }
}

/* ---------------- 公司 ---------------- */
async function loadCompanies() {
  const data = await api('/companies?size=50');
  state.companies = data.items;
  $('companyList').innerHTML = state.companies.map(c => `
    <div class="company-item" data-code="${c.code}">
      <div class="name">${c.name}</div>
      <div class="meta">${c.code} · ${c.industry || '—'}</div>
    </div>`).join('');
  document.querySelectorAll('.company-item').forEach(el => {
    el.addEventListener('click', () => selectCompany(el.dataset.code));
  });
  markActive();
}

function markActive() {
  document.querySelectorAll('.company-item').forEach(el => {
    el.classList.toggle('active', state.current && el.dataset.code === state.current.code);
  });
}

async function selectCompany(code) {
  state.current = state.companies.find(c => c.code === code) || { code, name: code };
  markActive();
  state.insight = null;
  renderInsight(null);
  await loadPeriods();
}

async function loadPeriods() {
  if (!state.current) return;
  try {
    const p = await api(`/companies/${state.current.code}/periods`);
    state.periods = { annual: p.annual || [], quarterly: p.quarterly || [] };
    state.ptype = 'annual';
    const first = p.latest_annual || state.periods.annual[0] || '';
    if (first) {
      await loadPeriod(first);
    } else {
      showEmpty('暂无数据，请在左侧上传年报 PDF');
    }
  } catch (e) {
    state.periods = { annual: [], quarterly: [] };
    showEmpty(e.message);
  }
}

function currentPeriods() {
  return state.ptype === 'quarter' ? state.periods.quarterly : state.periods.annual;
}

function renderPeriodBar() {
  document.querySelectorAll('#typeSeg button').forEach(b => {
    b.classList.toggle('active', b.dataset.type === state.ptype);
  });
  const list = currentPeriods();
  $('periodChips').innerHTML = list.map(p => `
    <button data-period="${p}" class="${p === state.period ? 'active' : ''}">${p}</button>`).join('');
  document.querySelectorAll('#periodChips button').forEach(b => {
    b.addEventListener('click', () => loadPeriod(b.dataset.period));
  });
}

async function loadPeriod(period) {
  if (!state.current) return;
  state.period = period;
  renderPeriodBar();
  const code = state.current.code;
  try {
    const fin = await api(`/companies/${code}/financials?period=${period}`);
    state.financials = fin;
    const met = await api(`/companies/${code}/metrics?period=${period}&years=4`);
    state.metrics = met;
    renderMetrics();
    renderTrend();
    renderCharts();
    renderFinancials();

    const quarterly = period.includes('Q');
    $('insightBtn').disabled = quarterly;
    $('briefBtn').disabled = quarterly;
    if (quarterly) {
      state.insight = null;
      renderInsight(null, true);
    } else {
      try {
        const ins = await api(`/companies/${code}/insights/${period}`);
        state.insight = ins;
        renderInsight(ins);
      } catch (e) {
        renderInsight(null);
      }
    }
    renderHead();
  } catch (e) {
    showEmpty(e.message);
  }
}

function showEmpty(msg) {
  $('companyTitle').textContent = state.current ? state.current.name : '请选择一家公司';
  $('companySub').textContent = msg;
  $('metricCards').innerHTML = '<div class="empty">暂无数据</div>';
  $('finTable').innerHTML = '<div class="empty">暂无数据，请在左侧上传年报 PDF</div>';
  $('chartWrap').innerHTML = '';
  ['chartProfit', 'chartBalance', 'chartCash', 'chartAsset'].forEach(id => { $(id).innerHTML = ''; });
  $('periodBadge').textContent = '—';
  $('chartPeriod').textContent = '—';
}

/* ---------------- 渲染：公司头 ---------------- */
function renderHead() {
  const c = state.current || {};
  $('companyTitle').textContent = c.name || '请选择一家公司';
  $('companySub').textContent = c.code ? `${c.code} · ${c.industry || '—'} · ${c.market || ''}` : '';
  $('periodBadge').textContent = state.period ? state.period + (state.period.includes('Q') ? '' : ' 年') : '—';
  $('chartPeriod').textContent = state.period || '—';
}

/* ---------------- 指标 ---------------- */
function fmtMetric(m) {
  if (m.unit === '%') return (m.value * 100).toFixed(1) + '<small>%</small>';
  return m.value.toFixed(2) + `<small>${m.unit}</small>`;
}

function renderMetrics() {
  const list = (state.metrics && state.metrics.metrics) || [];
  if (!list.length) {
    $('metricCards').innerHTML = '<div class="empty">暂无指标</div>';
    return;
  }
  $('metricCards').innerHTML = list.map(m => `
    <div class="metric">
      <div class="k">${m.name}</div>
      <div class="v">${fmtMetric(m)}</div>
      <div class="f">${m.formula}</div>
    </div>`).join('');
}

/* ---------------- 趋势图：多指标折线（左轴亿元 / 右轴 %） ---------------- */
const TREND_DEFS = [
  { key: 'revenue', label: '营业收入', unit: 'yi', color: '#2563eb' },
  { key: 'net_profit', label: '净利润', unit: 'yi', color: '#16a34a' },
  { key: 'net_margin', label: '净利率', unit: 'pct', color: '#f59e0b' },
  { key: 'gross_margin', label: '毛利率', unit: 'pct', color: '#8b5cf6' },
  { key: 'roe', label: 'ROE', unit: 'pct', color: '#ec4899' },
  { key: 'debt_ratio', label: '资产负债率', unit: 'pct', color: '#64748b' },
];

function renderTrendChips() {
  $('trendChips').innerHTML = TREND_DEFS.map(d => {
    const on = state.trend.includes(d.key);
    return `<button data-key="${d.key}" class="${on ? 'on' : 'off'}">
      <i style="background:${d.color}"></i>${d.label}</button>`;
  }).join('');
  document.querySelectorAll('#trendChips button').forEach(b => {
    b.addEventListener('click', () => {
      const k = b.dataset.key;
      if (state.trend.includes(k)) {
        if (state.trend.length === 1) return toast('至少保留一个指标');
        state.trend = state.trend.filter(x => x !== k);
      } else {
        state.trend.push(k);
      }
      renderTrendChips();
      renderTrend();
    });
  });
}

function periodLabel(p) {
  return p.includes('Q') ? p.slice(2) : p;
}

function renderTrendMode() {
  document.querySelectorAll('#trendMode button').forEach(b => {
    b.classList.toggle('active', b.dataset.mode === state.trendMode);
    b.onclick = () => {
      if (state.trendMode === b.dataset.mode) return;
      state.trendMode = b.dataset.mode;
      renderTrend();
    };
  });
}

function renderTrend() {
  renderTrendChips();
  renderTrendMode();
  const series = (state.metrics && state.metrics.series) || [];
  if (series.length < 2) { $('chartWrap').innerHTML = ''; return; }

  const W = 820, H = 320;
  const pad = { l: 58, r: 76, t: 34, b: 46 };
  const innerW = W - pad.l - pad.r;
  const innerH = H - pad.t - pad.b;

  const picked = TREND_DEFS.filter(d => state.trend.includes(d.key));
  const amount = picked.filter(d => d.unit === 'yi');
  const pcts = picked.filter(d => d.unit === 'pct');

  const yiVals = [], pctVals = [];
  picked.forEach(d => {
    series.forEach(s => {
      const v = s[d.key];
      if (v == null) return;
      if (d.unit === 'yi') yiVals.push(v / 1e8); else pctVals.push(v * 100);
    });
  });
  const niceMax = (v) => {
    if (!v || v <= 0) return 1;
    const mag = Math.pow(10, Math.floor(Math.log10(v)));
    const step = mag / 2;
    return Math.ceil(v / step) * step;
  };
  const yMax = niceMax(Math.max(1, ...yiVals) * 1.05);
  const pMax = 100;

  const x = i => pad.l + (innerW * i) / (series.length - 1);
  const yYi = v => pad.t + innerH * (1 - v / yMax);
  const yPct = v => pad.t + innerH * (1 - v / pMax);

  let grid = '';
  for (let g = 0; g <= 4; g++) {
    const yy = pad.t + (innerH * g) / 4;
    const left = (yMax * (1 - g / 4)).toFixed(0);
    const right = (pMax * (1 - g / 4)).toFixed(0);
    grid += `<line x1="${pad.l}" y1="${yy}" x2="${W - pad.r}" y2="${yy}" stroke="#eef2f7"/>`;
    grid += `<text x="${pad.l - 8}" y="${yy + 4}" font-size="10" fill="#9ca3af" text-anchor="end">${left}</text>`;
    grid += `<text x="${W - pad.r + 8}" y="${yy + 4}" font-size="10" fill="#9ca3af">${right}%</text>`;
  }

  let marks = '';

  // 柱状模式：金额类画柱子
  if (state.trendMode === 'bar' && amount.length) {
    const bw = Math.max(7, Math.min(20, (innerW / series.length) * 0.26));
    series.forEach((s, i) => {
      amount.forEach((d, k) => {
        const raw = s[d.key];
        if (raw == null) return;
        const v = raw / 1e8;
        const hh = Math.max(0, innerH * (v / yMax));
        let x0 = x(i) - (amount.length * (bw + 2)) / 2 + k * (bw + 2);
        x0 = Math.min(x0, W - pad.r - bw - 2);
        x0 = Math.max(x0, pad.l);
        marks += `<rect x="${x0}" y="${pad.t + innerH - hh}" width="${bw}" height="${hh}" rx="2" fill="${d.color}">
          <title>${d.label} ${s.period}：${v.toFixed(2)} 亿元</title></rect>`;
      });
    });
  }

  // 折线：折线模式画全部；柱状模式只画比率类（叠加在柱子上）
  const lineSet = state.trendMode === 'bar' ? pcts : picked;
  lineSet.forEach(d => {
    const pts = [];
    series.forEach((s, i) => {
      const v = s[d.key];
      if (v == null) return;
      const val = d.unit === 'yi' ? v / 1e8 : v * 100;
      pts.push({ x: x(i), y: d.unit === 'yi' ? yYi(val) : yPct(val), v: val, p: s.period });
    });
    if (!pts.length) return;
    marks += `<polyline points="${pts.map(pt => `${pt.x},${pt.y}`).join(' ')}" fill="none"
      stroke="${d.color}" stroke-width="2.2" stroke-linejoin="round"/>`;
    marks += pts.map(pt => `<circle cx="${pt.x}" cy="${pt.y}" r="3.4" fill="#fff" stroke="${d.color}" stroke-width="2">
      <title>${d.label} ${pt.p}：${pt.v.toFixed(2)}${d.unit === 'yi' ? ' 亿元' : '%'}</title></circle>`).join('');
  });

  const labels = series.map((s, i) =>
    `<text x="${x(i)}" y="${H - 20}" font-size="10.5" fill="#6b7280" text-anchor="middle">${periodLabel(s.period)}</text>`).join('');

  $('chartWrap').innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" width="100%">
      ${grid}
      <line x1="${pad.l}" y1="${pad.t + innerH}" x2="${W - pad.r}" y2="${pad.t + innerH}" stroke="#cbd5e1"/>
      ${marks}${labels}
      <text x="${pad.l - 8}" y="${pad.t - 12}" font-size="10" fill="#9ca3af" text-anchor="end">亿元</text>
      <text x="${W - pad.r + 8}" y="${pad.t - 12}" font-size="10" fill="#9ca3af">占收入比</text>
    </svg>`;
}

/* ---------------- 资产构成饼图 ---------------- */
function renderAssetPie(it) {
  const assets = it.total_assets || 0;
  const cash = it.cash || 0;
  const recv = it.receivables || 0;
  const inv = it.inventory || 0;
  const other = Math.max(0, assets - cash - recv - inv);
  const slices = [
    { name: '货币资金', v: cash, color: '#2563eb' },
    { name: '应收账款', v: recv, color: '#f59e0b' },
    { name: '存货', v: inv, color: '#16a34a' },
    { name: '其他资产', v: other, color: '#cbd5e1' },
  ].filter(s => s.v > 0);

  if (!slices.length) { $('chartAsset').innerHTML = '<div class="empty">暂无数据</div>'; return; }
  const total = slices.reduce((a, b) => a + b.v, 0) || 1;
  let acc = 0;
  const stops = slices.map(s => {
    const from = (acc / total) * 100;
    acc += s.v;
    const to = (acc / total) * 100;
    return `${s.color} ${from}% ${to}%`;
  });
  const legend = slices.map(s =>
    `<div><i style="background:${s.color}"></i>${s.name}<span class="pct">${(s.v / 1e8).toFixed(1)} 亿 · ${(s.v / total * 100).toFixed(1)}%</span></div>`).join('');

  $('chartAsset').innerHTML = `
    <div class="donut-wrap">
      <div class="donut" style="background: conic-gradient(${stops.join(',')})">
        <div class="donut-center">资产总计<b>${(assets / 1e8).toFixed(0)} 亿</b></div>
      </div>
      <div class="legend">${legend}</div>
    </div>`;
}

/* ---------------- 报表可视化 ---------------- */
function itemsOf() {
  const out = {};
  const fin = state.financials;
  if (!fin) return out;
  fin.statements.forEach(st => st.items.forEach(it => { out[it.item_code] = it.value; }));
  return out;
}

function svgBars(rows, maxV) {
  const W = 400, rowH = 46, H = rows.length * rowH + 16;
  const max = maxV || Math.max(...rows.map(r => r.v || 0)) || 1;
  const left = 92, barMax = W - left - 70;
  const parts = rows.map((r, i) => {
    const yy = 16 + i * rowH;
    const w = Math.max(2, (Math.max(r.v, 0) / max) * barMax);
    return `
      <text x="0" y="${yy + 15}" font-size="11.5" fill="#6b7280">${r.label}</text>
      <rect x="${left}" y="${yy + 2}" width="${barMax}" height="16" rx="4" fill="#f1f5f9"/>
      <rect x="${left}" y="${yy + 2}" width="${w}" height="16" rx="4" fill="${r.color}"/>
      <text x="${left + barMax + 6}" y="${yy + 15}" font-size="11.5" fill="#1f2937">${(r.v / 1e8).toFixed(2)}</text>`;
  }).join('');
  return `<svg viewBox="0 0 ${W} ${H}" width="100%">${parts}</svg>`;
}

function renderCharts() {
  const it = itemsOf();
  const yi = v => (v ? v / 1e8 : 0);

  // 1. 收入 / 成本 / 净利润
  $('chartProfit').innerHTML = svgBars([
    { label: '营业收入', v: it.revenue || 0, color: '#2563eb' },
    { label: '营业成本', v: it.cost || 0, color: '#93c5fd' },
    { label: '净利润', v: it.net_profit || 0, color: '#16a34a' },
  ]);

  // 2. 资产负债结构（负债 + 权益 = 资产）
  const assets = yi(it.total_assets), liab = yi(it.total_liabilities), equity = yi(it.equity);
  const total = assets || (liab + equity) || 1;
  const wLiab = (liab / total) * 340, wEq = (equity / total) * 340;
  const rate = assets ? (liab / assets * 100).toFixed(1) : '—';
  $('chartBalance').innerHTML = `
    <svg viewBox="0 0 400 160" width="100%">
      <text x="0" y="18" font-size="12" fill="#374151">资产总计 ${assets.toFixed(2)} 亿元</text>
      <rect x="0" y="30" width="${wLiab}" height="26" rx="4" fill="#f97316"/>
      <rect x="${wLiab}" y="30" width="${wEq}" height="26" rx="4" fill="#3b82f6"/>
      <text x="0" y="86" font-size="11.5" fill="#f97316">■ 负债合计 ${liab.toFixed(2)} 亿元</text>
      <text x="0" y="108" font-size="11.5" fill="#2563eb">■ 所有者权益 ${equity.toFixed(2)} 亿元</text>
      <text x="0" y="132" font-size="11.5" fill="#374151">资产负债率 ${rate}%</text>
    </svg>`;

  // 3. 经营现金流 vs 净利润
  $('chartCash').innerHTML = svgBars([
    { label: '经营现金流', v: it.ocf || 0, color: '#0ea5e9' },
    { label: '净利润', v: it.net_profit || 0, color: '#16a34a' },
  ]) + `<div style="font-size:11px;color:#6b7280;margin-top:4px">现金流/净利润 ${(it.net_profit ? (it.ocf / it.net_profit).toFixed(2) : '—')} 倍</div>`;

  renderAssetPie(it);
}

/* ---------------- 三表 ---------------- */
function fmtMoney(v) { return v == null ? '—' : (v / 1e8).toFixed(2); }

function renderFinancials() {
  const fin = state.financials;
  if (!fin) return;
  const html = fin.statements.map(st => `
    <div style="margin-bottom:14px">
      <div style="font-size:12.5px;color:#6b7280;margin:6px 0 4px">${st.title}</div>
      <div class="table-scroll"><table class="data">
        <thead><tr><th style="width:32%">科目</th><th class="num" style="width:22%">金额（亿元）</th><th style="width:14%">页码</th><th style="width:16%">置信度</th><th style="width:16%">来源</th></tr></thead>
        <tbody>
        ${st.items.map(it => `
          <tr>
            <td>${it.name}</td>
            <td class="num"><span class="val" data-id="${it.item_id}">${fmtMoney(it.value)}</span></td>
            <td>${it.page || '—'}</td>
            <td>${it.confidence < 0.9 ? '<span class="pill low">待校对</span>' : '<span class="pill">高</span>'}</td>
            <td>${it.source === 'manual' ? '人工' : (it.source === 'seed' ? '示例' : '规则')}</td>
          </tr>`).join('')}
        </tbody>
      </table></div>
    </div>`).join('');
  $('finTable').innerHTML = html;
  document.querySelectorAll('.val').forEach(el => {
    el.style.cursor = 'pointer';
    el.title = '点击修改';
    el.addEventListener('click', () => editItem(el));
  });
}

function editItem(el) {
  if (el._editing) return;
  el._editing = true;
  const itemId = el.dataset.id;
  const old = el.textContent;
  const input = document.createElement('input');
  input.type = 'number';
  input.step = '0.01';
  input.value = old;
  input.style.width = '110px';
  input.style.textAlign = 'right';
  el.textContent = '';
  el.appendChild(input);
  input.focus();
  input.select();

  const finish = async (save) => {
    el._editing = false;
    if (!save) { el.textContent = old; return; }
    const v = parseFloat(input.value);
    if (isNaN(v) || v < 0) { toast('请输入非负数字'); el.textContent = old; return; }
    try {
      await api(`/financials/${itemId}`, { method: 'PATCH', body: { value: v * 1e8 } });
      toast('已保存，指标重新计算');
      await loadPeriod(state.period);
    } catch (e) {
      toast(e.message);
      el.textContent = old;
    }
  };

  input.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') finish(true);
    if (ev.key === 'Escape') finish(false);
  });
  input.addEventListener('blur', () => finish(true));
}

/* ---------------- 解读 ---------------- */
function renderInsight(ins, quarterly) {
  const box = $('insightBox');
  const badge = $('insightBadge');
  if (quarterly) {
    badge.textContent = '季度';
    box.innerHTML = '<div class="empty">季度报表暂不生成 AI 解读，切换到「年度报表」查看。</div>';
    return;
  }
  if (!ins || !ins.sections || !ins.sections.length) {
    badge.textContent = '未生成';
    box.innerHTML = '<div class="empty">还没有解读，点右上角「生成 AI 解读」</div>';
    return;
  }
  badge.textContent = ins.model || 'AI';
  box.innerHTML = ins.sections.map(sec => `
    <div class="insight-sec">
      <h4>${sec.title}</h4>
      <p>${sec.text}</p>
      ${(sec.citations || []).map(c => `<span class="cite" data-page="${c.page}" data-quote="${escapeAttr(c.quote)}">第 ${c.page} 页 · 引用</span>`).join('')}
      ${(!sec.citations || !sec.citations.length) ? '<span class="pill low">无依据，仅供参考</span>' : ''}
    </div>`).join('');
  document.querySelectorAll('.cite').forEach(el => {
    el.addEventListener('click', () => {
      $('modalQuote').textContent = el.dataset.quote;
      $('modalPage').textContent = '来源：第 ' + el.dataset.page + ' 页';
      $('modal').classList.add('show');
    });
  });
}

function escapeAttr(s) {
  return String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
}

/* ---------------- 动作 ---------------- */
async function generateInsight() {
  if (!state.current) return toast('请先选择公司');
  if (state.period.includes('Q')) return toast('季度报表暂不生成解读');
  const btn = $('insightBtn');
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>生成中';
  try {
    await api(`/companies/${state.current.code}/insights`, { method: 'POST', body: { period: state.period } });
    const ins = await api(`/companies/${state.current.code}/insights/${state.period}`);
    state.insight = ins;
    renderInsight(ins);
    toast('解读已生成');
  } catch (e) {
    toast(e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = '生成 AI 解读';
  }
}

async function exportBrief() {
  if (!state.current) return toast('请先选择公司');
  if (state.period.includes('Q')) return toast('季度报表暂不支持导出简报');
  if (!state.insight) return toast('请先生成 AI 解读');
  const btn = $('briefBtn');
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>生成中';
  try {
    const data = await api(`/companies/${state.current.code}/briefs`, { method: 'POST', body: { period: state.period } });
    const res = await fetch(API + `/briefs/${data.brief_id}/file`, {
      headers: { Authorization: 'Bearer ' + state.token },
    });
    if (!res.ok) throw new Error('下载失败');
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${state.current.code}_${state.period}_简报.pdf`;
    a.click();
    URL.revokeObjectURL(url);
    toast('简报已导出');
  } catch (e) {
    toast(e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = '导出简报 PDF';
  }
}

/* ---------------- 上传 ---------------- */
async function uploadPdf() {
  const file = $('pdfFile').files[0];
  const code = $('codeInput').value.trim();
  const period = $('periodInput').value.trim();
  if (!file) return toast('请选择 PDF 文件');
  if (!code || !period) return toast('请填写代码和报告期');

  const fd = new FormData();
  fd.append('file', file);
  fd.append('company_code', code);
  fd.append('period', period);
  const btn = $('uploadBtn');
  btn.disabled = true;
  const status = $('uploadStatus');
  status.innerHTML = '<span class="spinner"></span>上传中…';

  try {
    const data = await api('/filings', { method: 'POST', body: fd });
    status.innerHTML = `<span class="spinner"></span>解析中（${data.filing_id}）`;
    pollFiling(data.filing_id);
  } catch (e) {
    status.textContent = e.message;
    btn.disabled = false;
  }
}

async function pollFiling(filingId) {
  const status = $('uploadStatus');
  const timer = setInterval(async () => {
    try {
      const d = await api('/filings/' + filingId);
      status.innerHTML = `<span class="spinner"></span>${d.stage} · ${d.progress}%`;
      if (d.status === 'success') {
        clearInterval(timer);
        status.textContent = `解析完成，共 ${d.items_count} 个科目`;
        $('uploadBtn').disabled = false;
        await loadCompanies();
        const code = $('codeInput').value.trim();
        if (code) await selectCompany(code);
      }
      if (d.status === 'failed') {
        clearInterval(timer);
        status.textContent = '解析失败：' + (d.error || '未知错误');
        $('uploadBtn').disabled = false;
      }
    } catch (e) {
      clearInterval(timer);
      status.textContent = e.message;
      $('uploadBtn').disabled = false;
    }
  }, 1000);
}

/* ---------------- 绑定 ---------------- */
$('loginForm').addEventListener('submit', (e) => {
  e.preventDefault();
  login($('username').value.trim(), $('password').value);
});
$('logoutBtn').addEventListener('click', logout);
$('insightBtn').addEventListener('click', generateInsight);
$('briefBtn').addEventListener('click', exportBrief);
$('uploadBtn').addEventListener('click', uploadPdf);
$('modalClose').addEventListener('click', () => $('modal').classList.remove('show'));

document.querySelectorAll('#typeSeg button').forEach(b => {
  b.addEventListener('click', async () => {
    if (b.dataset.type === state.ptype) return;
    state.ptype = b.dataset.type;
    const list = currentPeriods();
    if (!list.length) {
      renderPeriodBar();
      showEmpty(state.ptype === 'quarter' ? '该公司暂无季度数据' : '该公司暂无年度数据');
      return;
    }
    await loadPeriod(list[0]);
  });
});

/* 启动 */
(async function boot() {
  const demo = new URLSearchParams(location.search).get('demo');
  if (state.token) {
    try {
      await enterApp();
      return;
    } catch (e) {
      logout();
    }
  }
  if (demo) {
    await login('researcher', 'demo1234');
  }
})();

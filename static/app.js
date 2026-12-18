/* FinResearch 前端：投研工作台（估值 / 结论 / 同业 / 趋势 / 研报） */
const API = '/api/v1';

const store = {
  get(key) {
    return localStorage.getItem(key) || sessionStorage.getItem(key) || '';
  },
  save(data, remember) {
    const keep = remember ? localStorage : sessionStorage;
    const drop = remember ? sessionStorage : localStorage;
    drop.removeItem('fr_token'); drop.removeItem('fr_user');
    keep.setItem('fr_token', data.token);
    keep.setItem('fr_user', JSON.stringify(data.user));
  },
  clear() {
    ['fr_token', 'fr_user'].forEach(k => { localStorage.removeItem(k); sessionStorage.removeItem(k); });
  },
};

const state = {
  token: store.get('fr_token'),
  user: JSON.parse(store.get('fr_user') || 'null'),
  companies: [],
  current: null,
  ptype: 'annual',
  periods: { annual: [], quarterly: [] },
  period: '',
  metrics: null,
  financials: null,
  valuation: null,
  peers: null,
  thesis: null,
  insight: null,
  trend: ['revenue', 'net_profit', 'net_margin'],
  trendMode: 'line',
  trendQuarter: '',
  trendRange: '',
  chat: [],
  chatTyping: false,
  watchlist: [],
  aiChat: [],
  aiTyping: false,
};

const $ = (id) => document.getElementById(id);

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

/* ---------------- 登录 / 注册 ---------------- */
async function login(username, password) {
  const btn = $('loginBtn');
  $('loginError').textContent = '';
  btn.disabled = true;
  btn.textContent = '登录中…';
  try {
    const remember = $('rememberMe').checked;
    const data = await api('/auth/login', { method: 'POST', body: { username, password, remember } });
    state.token = data.token;
    state.user = data.user;
    store.save(data, remember);
    await enterApp();
  } catch (e) {
    $('loginError').textContent = e.message;
    toast(e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = '登录';
  }
}

async function register(username, password, confirm) {
  const btn = $('registerBtn');
  const err = $('regError');
  err.textContent = '';
  if (password !== confirm) {
    err.textContent = '两次输入的密码不一致';
    return;
  }
  btn.disabled = true;
  btn.textContent = '注册中…';
  try {
    const remember = $('rememberMe').checked;
    const data = await api('/auth/register', { method: 'POST', body: { username, password, remember } });
    state.token = data.token;
    state.user = data.user;
    store.save(data, remember);
    toast('注册成功，已自动登录');
    await enterApp();
  } catch (e) {
    err.textContent = e.message;
  } finally {
    btn.disabled = false;
    btn.textContent = '注册并登录';
  }
}

function logout() {
  state.token = '';
  state.user = null;
  store.clear();
  $('app').style.display = 'none';
  $('login').style.display = 'flex';
}

async function enterApp() {
  $('login').style.display = 'none';
  $('app').style.display = 'block';
  $('userName').textContent = state.user ? state.user.username : '';
  await loadCompanies();
  showLanding();
  loadWatchlist();
  loadRecommendations();
}


function showLanding() {
  state.current = null;
  state.period = '';
  markActive();
  document.querySelectorAll('.data-panel').forEach(el => { el.style.display = 'none'; });
  const landing = $('landingPanel');
  if (landing) landing.style.display = '';
  const actions = document.querySelector('.head-actions');
  const pbar = document.querySelector('.period-bar');
  if (actions) actions.style.display = 'none';
  if (pbar) pbar.style.display = 'none';
  $('companyTitle').textContent = '请选择一家公司';
  $('companySub').textContent = '从左侧公司列表或推荐公司选择，开始分析';
  $('periodBadge').textContent = '—';
  $('valPeriod').textContent = '—';
  $('peerPeriod').textContent = '—';
  $('thesisBtn').disabled = true;
  $('briefBtn').disabled = true;
  state.chat = [];
  state.chatTyping = false;
  if ($('chatMsgs')) $('chatMsgs').innerHTML = '';
  if ($('analysisRow')) $('analysisRow').innerHTML = '';
}

/* ---------------- 公司 ---------------- */
function renderCompanyList(keyword = '') {
  const box = $('companyList');
  if (box) { box.style.maxHeight = ''; box.style.overflowY = ''; }
  const kw = (keyword || '').trim().toLowerCase();
  const list = state.companies.filter(c =>
    !kw || (c.name || '').toLowerCase().includes(kw) || (c.code || '').toLowerCase().includes(kw));
  $('companyList').innerHTML = list.length ? list.map(c => `
    <div class="company-item" data-code="${c.code}">
      <div class="name">${c.name}</div>
      <div class="meta">${c.code} · ${c.industry || '—'}</div>
    </div>`).join('') : '<div class="hint">没有匹配的公司</div>';
  document.querySelectorAll('.company-item').forEach(el => {
    el.addEventListener('click', () => selectCompany(el.dataset.code));
  });
  markActive();
}

function _searchBadge(reasons) {
  const r = (reasons || []).join(' ');
  if (r.includes('同音')) return '同音匹配';
  if (r.includes('近音') || r.includes('拼音')) return '拼音匹配';
  if (r.includes('错别字') || r.includes('近似')) return '模糊匹配';
  if (/ROE|PE|负债|增速|净利率|毛利率|现金流/.test(r)) return '数据筛选';
  if (r.includes('业务') || r.includes('行业')) return '相关业务';
  return '名称匹配';
}

function renderSearchResults(items, query) {
  const box = $('companyList');
  box.style.maxHeight = 'none';          // 搜索结果带命中原因，允许完整展开
  box.style.overflowY = 'visible';
  if (!items.length) {
    box.innerHTML = `<div class="hint">未找到与“${aiEsc(query)}”相关的公司<br>试试：白酒 / 新能源 / 低估值 / 高ROE<br>也可以输入拼音或带错别字的公司名</div>`;
    return;
  }
  box.innerHTML = `<div class="search-summary">找到 ${items.length} 家相关公司</div>` + items.map(it => `
    <div class="company-item" data-code="${it.code}">
      <div class="name">${aiEsc(it.name)}<span class="match-badge">${_searchBadge(it.reasons)}</span></div>
      <div class="meta">${it.code} · ${it.industry || '—'}</div>
      ${(it.reasons && it.reasons.length) ? `<div class="match-reason">${aiEsc(it.reasons.slice(0, 3).join(' · '))}</div>` : ''}
    </div>`).join('');
  box.querySelectorAll('.company-item').forEach(el => {
    el.addEventListener('click', () => selectCompany(el.dataset.code));
  });
  markActive();
}

async function doCompanySearch(raw) {
  const q = (raw || '').trim();
  if (!q) { renderCompanyList(''); return; }
  try {
    const d = await api('/companies/search?q=' + encodeURIComponent(q));
    if (($('companySearch').value || '').trim() !== q) return;  // 只渲染最新一次输入
    renderSearchResults(d.items || [], q);
  } catch (e) {
    renderCompanyList(q);   // 接口异常时回退旧的本地过滤
  }
}

async function loadCompanies() {
  const data = await api('/companies?size=50');
  state.companies = data.items;
  renderCompanyList($('companySearch') ? $('companySearch').value : '');
}

function markActive() {
  document.querySelectorAll('.company-item').forEach(el => {
    el.classList.toggle('active', state.current && el.dataset.code === state.current.code);
  });
}

function setSwitching(on, text) {
  document.body.classList.toggle('switching', !!on);
  const pill = $('mainLoading');
  if (!pill) return;
  pill.classList.toggle('show', !!on);
  if (on && text) $('mainLoadingText').textContent = text;
}

async function selectCompany(code, period = null) {
  state.current = state.companies.find(c => c.code === code) || { code, name: code };
  markActive();
  updateWatchButton();   // 切换公司时立刻刷新「☆ 自选 / ★ 已自选」，不能沿用上一家公司的状态
  if ($('landingPanel')) $('landingPanel').style.display = 'none';
  document.querySelectorAll('.data-panel').forEach(el => { el.style.display = ''; });
  const actions = document.querySelector('.head-actions');
  const pbar = document.querySelector('.period-bar');
  if (actions) actions.style.display = '';
  if (pbar) pbar.style.display = '';
  state.insight = null;
  state.thesis = null;
  state.trendRange = '';
  state.trendQuarter = '';
  // 立即给出反馈；用户连续切换时，旧请求的结果由 token 丢弃
  const token = (state.loadToken || 0) + 1;
  state.loadToken = token;
  $('companyTitle').textContent = state.current.name || code;
  $('companySub').textContent = '正在加载…';
  setSwitching(true, '正在加载 ' + (state.current.name || code) + '…');
  try {
    await loadPeriods(period, token);
  } finally {
    if (token === state.loadToken) setSwitching(false);
  }
}

async function loadPeriods(prefer = null, token = null) {
  if (!state.current) return;
  const code = state.current.code;
  if (token === null) token = state.loadToken || 0;
  try {
    const p = await api(`/companies/${code}/periods`);
    if (token !== state.loadToken || !state.current || state.current.code !== code) return;
    state.periods = { annual: p.annual || [], quarterly: p.quarterly || [] };
    renderTrendQuarterSelect();
    if (prefer) {
      const isQ = prefer.includes('Q');
      const list = isQ ? state.periods.quarterly : state.periods.annual;
      if (list.includes(prefer)) {
        state.ptype = isQ ? 'quarter' : 'annual';
        await loadPeriod(prefer, token);
        return;
      }
    }
    state.ptype = 'annual';
    const first = p.latest_annual || state.periods.annual[0] || '';
    if (first) await loadPeriod(first, token);
    else showEmpty('暂无数据，请在左侧上传年报 PDF');
  } catch (e) {
    if (token !== state.loadToken) return;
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
  $('periodChips').innerHTML = currentPeriods().map(p => `
    <button data-period="${p}" class="${p === state.period ? 'active' : ''}">${p}</button>`).join('');
  document.querySelectorAll('#periodChips button').forEach(b => {
    b.addEventListener('click', () => loadPeriod(b.dataset.period));
  });
}

async function loadPeriod(period, token = null) {
  if (!state.current) return;
  if (token === null) { state.loadToken = (state.loadToken || 0) + 1; token = state.loadToken; }
  state.period = period;
  renderPeriodBar();
  const code = state.current.code;
  setSwitching(true, '正在加载 ' + (state.current.name || code) + ' ' + period + '…');
  try {
    const quarterly = period.includes('Q');
    // 一次并发拉取：financials / metrics / valuation / peers / thesis / insights
    const [finR, metR, valR, peersR, thesisR, insightR] = await Promise.allSettled([
      api(`/companies/${code}/financials?period=${period}`),
      api(`/companies/${code}/metrics?period=${period}&years=4`),
      api(`/companies/${code}/valuation?period=${period}`),
      api(`/companies/${code}/peers?period=${period}`),
      api(`/companies/${code}/thesis/${period}`),
      quarterly ? Promise.resolve(null) : api(`/companies/${code}/insights/${period}`),
    ]);
    if (token !== state.loadToken) return;   // 已经切到别的公司/报告期，丢弃过期响应
    if (finR.status === 'rejected') throw finR.reason;
    if (metR.status === 'rejected') throw metR.reason;
    state.financials = finR.value;
    state.metrics = metR.value;
    const val = valR.status === 'fulfilled' ? valR.value : null;
    const peers = peersR.status === 'fulfilled' ? peersR.value : null;
    state.valuation = val;
    state.peers = peers;
    state.thesis = thesisR.status === 'fulfilled' ? thesisR.value : null;
    state.insight = insightR.status === 'fulfilled' ? insightR.value : null;

    renderHead();
    renderValuation(val);
    renderPeers(peers);
    renderMetrics();
    renderTrend();
    renderFinancials();
    loadAnalysis();
    renderThesis(state.thesis);
    resetChat();
    $('thesisBtn').disabled = false;
    $('briefBtn').disabled = false;
    renderInsight(state.insight, quarterly);
  } catch (e) {
    if (token === state.loadToken) showEmpty(e.message);
  } finally {
    if (token === state.loadToken) setSwitching(false);
  }
}

function showEmpty(msg) {
  $('companyTitle').textContent = state.current ? state.current.name : '请选择一家公司';
  $('companySub').textContent = msg;
  $('metricCards').innerHTML = '<div class="empty">暂无数据</div>';
  $('finTable').innerHTML = '';
  $('chartWrap').innerHTML = '';
  $('thesisBox').innerHTML = '<div class="empty">暂无数据</div>';
  $('valCards').innerHTML = '';
  $('valBar').innerHTML = '';
  $('peerTable').innerHTML = '';
  $('periodBadge').textContent = '—';
  $('valPeriod').textContent = '—';
  $('peerPeriod').textContent = '—';
}

/* ---------------- 公司头 ---------------- */
function renderHead() {
  const c = state.current || {};
  $('companyTitle').textContent = c.name || '请选择一家公司';
  $('companySub').textContent = c.code ? `${c.code} · ${c.industry || '—'} · ${c.market || ''}` : '';
  $('periodBadge').textContent = state.period ? state.period + (state.period.includes('Q') ? '' : ' 年') : '—';
  $('valPeriod').textContent = state.period || '—';
  $('peerPeriod').textContent = state.period || '—';
}

/* ---------------- 投资结论 ---------------- */
function ratingClass(r) {
  if (!r) return 'none';
  if (r.includes('买入')) return 'buy';
  if (r.includes('增持')) return 'add';
  if (r.includes('中性')) return 'hold';
  return 'sell';
}

function renderThesis(t) {
  const box = $('thesisBox');
  const badge = $('thesisBadge');
  if (!t) {
    badge.textContent = '未生成';
    box.innerHTML = '<div class="empty">还没有投资结论，点右上角「生成投资结论」（会结合估值与财务指标给出评级、目标价、逻辑与风险）。</div>';
    return;
  }
  const upside = t.upside == null ? '—' : (t.upside * 100).toFixed(1) + '%';
  const target = t.target ? t.target.toFixed(2) + ' 元' : '—';
  const curPrice = t.price || (state.valuation && state.valuation.price) || null;
  badge.textContent = t.rating || '—';
  box.innerHTML = `
    <div class="thesis-head">
      <div class="rating ${ratingClass(t.rating)}">${t.rating || '暂无评级'}</div>
      <div class="thesis-kpi"><span>目标价</span><b>${target}</b></div>
      <div class="thesis-kpi"><span>上行空间</span><b>${upside}</b></div>
      <div class="thesis-kpi"><span>现价</span><b>${curPrice ? curPrice.toFixed(2) + ' 元' : '—'}</b></div>
    </div>
    <div class="thesis-cols">
      <div>
        <h4>核心逻辑</h4>
        <ul>${(t.logic || []).map(x => `<li>${x}</li>`).join('')}</ul>
      </div>
      <div>
        <h4>风险提示</h4>
        <ul class="risk">${(t.risks || []).map(x => `<li>${x}</li>`).join('')}</ul>
      </div>
    </div>
    <div class="thesis-foot">${t.summary || ''}　<span style="color:#9ca3af">生成于 ${t.generated_at ? t.generated_at.slice(0, 16).replace('T', ' ') : '—'}</span></div>`;
}

async function generateThesis() {
  if (!state.current) return toast('请先选择公司');
  const btn = $('thesisBtn');
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>生成中';
  try {
    const t = await api(`/companies/${state.current.code}/thesis`, { method: 'POST', body: { period: state.period } });
    state.thesis = t;
    renderThesis(t);
    // 年度报告才顺带生成研究与解读
    if (!state.period.includes('Q')) {
      try {
        await api(`/companies/${state.current.code}/insights`, { method: 'POST', body: { period: state.period } });
        state.insight = await api(`/companies/${state.current.code}/insights/${state.period}`);
        renderInsight(state.insight);
      } catch (e) { /* 解读失败不影响结论 */ }
    }
    toast('投资结论与研究解读已生成');
  } catch (e) {
    toast(e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = '生成投资结论';
  }
}

/* ---------------- 估值 ---------------- */
function renderValuation(v) {
  if (!v) {
    $('valCards').innerHTML = '<div class="empty">暂无估值数据</div>';
    return;
  }
  if ($('valHint')) {
    const mk0 = v.market || {};
    $('valHint').textContent = '估值参数每日自动更新，当日固定' +
      (mk0.price_date ? '（行情日期：' + mk0.price_date + '）' : '') +
      '；盘中跌幅 ≥ ' + ((mk0.crash_drop || 0.07) * 100).toFixed(0) + '% 时自动刷新';
  }
  $('priceInput').value = v.price != null ? v.price : '';
  $('waccInput').value = ((v.dcf && v.dcf.wacc ? v.dcf.wacc : 0.09) * 100).toFixed(1);
  $('growthInput').value = ((v.dcf && v.dcf.g1 ? v.dcf.g1 : 0.1) * 100).toFixed(1);

  const dcf = v.dcf || {};
  const pe = v.pe || {};
  const pb = v.pb || {};
  const fmt = (x) => (x == null ? '—' : Number(x).toFixed(2));

  $('valCards').innerHTML = `
    <div class="val-card">
      <div class="k">DCF 每股价值</div>
      <div class="v">${fmt(dcf.value)}<small>元</small></div>
      <div class="f">WACC ${(dcf.wacc * 100).toFixed(1)}% · 增长 ${(dcf.g1 * 100).toFixed(1)}%</div>
    </div>
    <div class="val-card">
      <div class="k">PE 相对估值</div>
      <div class="v">${fmt(pe.values ? pe.values[0] : null)}–${fmt(pe.values ? pe.values[2] : null)}<small>元</small></div>
      <div class="f">${pe.band ? pe.band.join('× / ') + '×' : '—'}</div>
    </div>
    <div class="val-card">
      <div class="k">PB 相对估值（参考）</div>
      <div class="v">${fmt(pb.values ? pb.values[0] : null)}–${fmt(pb.values ? pb.values[2] : null)}<small>元</small></div>
      <div class="f">${pb.band ? pb.band.join('× / ') + '×' : '—'}</div>
    </div>
    <div class="val-card highlight">
      <div class="k">综合目标价</div>
      <div class="v">${fmt(v.target)}<small>元</small></div>
      <div class="f">${v.upside == null ? '缺少现价' : '较现价 ' + (v.upside * 100).toFixed(1) + '%'}</div>
    </div>`;

  // 区间条：目标价在上、现价在下，避免标签重叠
  const low = v.range ? v.range.low : 0, high = v.range ? v.range.high : 0;
  const price = v.price || 0, target = v.target || 0;
  const inRange = price >= low && price <= high;
  const spanMax = Math.max(high, price, target, 1) * 1.10;
  const sx = (val) => 36 + (Math.max(0, Math.min(val, spanMax)) / spanMax) * 430;
  const xL = sx(low), xH = sx(high), xT = sx(target), xP = sx(price);
  $('valBar').innerHTML = `
    <div class="range-caption">估值区间 ${low.toFixed(2)} – ${high.toFixed(2)} 元${v.basis && v.basis !== state.period ? '（基准：' + v.basis + ' 年报）' : ''}</div>
    <svg viewBox="0 0 520 104" width="100%">
      <line x1="30" y1="52" x2="500" y2="52" stroke="#e5e7eb"/>
      <rect x="${xL}" y="44" width="${Math.max(3, xH - xL)}" height="16" rx="8" fill="#dbeafe"/>
      ${target ? `<circle cx="${xT}" cy="52" r="6" fill="#2563eb"/>
        <text x="${xT}" y="30" font-size="11" fill="#2563eb" text-anchor="middle">目标 ${target.toFixed(2)}</text>` : ''}
      ${price ? `<circle cx="${xP}" cy="52" r="6" fill="#f59e0b"/>
        <text x="${xP}" y="86" font-size="11" fill="#b45309" text-anchor="middle">现价 ${price.toFixed(2)}</text>` : ''}
    </svg>`;

  const basisNote = (v.basis && v.basis !== state.period)
    ? '· 估值基准：' + v.basis + ' 年报（季度只看财务变化，不单独估值）<br>' : '';
  const mk = v.market || {};
  const waccNote = (mk.wacc != null)
    ? '· WACC ' + (mk.wacc * 100).toFixed(2) + '% = 股权成本 ' + (mk.ke * 100).toFixed(2) + '% × ' +
      (mk.w_equity * 100).toFixed(0) + '% + 税后债务成本 ' + (mk.kd * (1 - mk.tax) * 100).toFixed(2) + '% × ' +
      (mk.w_debt * 100).toFixed(0) + '%（β ' + mk.beta + '，无风险利率 ' + (mk.rf * 100).toFixed(2) +
      '%，风险溢价 ' + (mk.erp * 100).toFixed(0) + '%，税率 ' + (mk.tax * 100).toFixed(0) + '%）<br>'
    : '';
  const priceNote = (mk.price_date)
    ? '· 现价 ' + price.toFixed(2) + ' 元（' + mk.price_date + ' 日行情，每日只读取一次；' +
      '当日跌幅 ≥ ' + ((mk.crash_drop || 0.07) * 100).toFixed(0) + '% 时自动刷新）<br>'
    : '';
  $('valNote').innerHTML = basisNote + waccNote + priceNote +
    (v.assumptions || []).map(a => '· ' + a).join('<br>') +
    (price ? (inRange ? '<br>· 当前处于估值区间内' : '<br>· 当前已偏离估值区间') : '');
}

async function recalcValuation() {
  if (!state.valuation) return toast('暂无估值数据');
  const btn = $('recalcBtn');
  btn.disabled = true;
  try {
    const v = await api(`/companies/${state.current.code}/valuation?period=${state.period}`);
    state.valuation = v;
    renderValuation(v);
    loadRecommendations();
    toast('已刷新（当日行情固定，次日自动更新）');
  } catch (e) {
    toast(e.message);
  } finally {
    btn.disabled = false;
  }
}

/* ---------------- 同业对比 ---------------- */
function fmtPct(v) {
  return v == null ? '—' : (v * 100).toFixed(1) + '%';
}

function renderPeers(p) {
  if (!p || !p.items || !p.items.length) {
    $('peerTable').innerHTML = '<div class="empty">暂无同业数据</div>';
    return;
  }
  const rows = p.items.map(x => `
    <tr class="${x.is_self ? 'self' : ''}">
      <td>${x.name}${x.is_self ? ' <span class="pill">本公司</span>' : ''}${(x.basis && p.period && x.basis !== p.period) ? ` <span class="pill low">${x.basis}年报</span>` : ''}</td>
      <td>${x.code}</td>
      <td class="num">${fmtPct(x.revenue_growth)}</td>
      <td class="num">${fmtPct(x.net_margin)}</td>
      <td class="num">${fmtPct(x.roe)}</td>
      <td class="num">${fmtPct(x.debt_ratio)}</td>
      <td class="num">${x.pe == null ? '—' : x.pe.toFixed(1) + '×'}</td>
    </tr>`).join('');
  $('peerTable').innerHTML = `
    <div class="table-scroll"><table class="data">
      <thead><tr><th>公司</th><th>代码</th><th class="num">营收增速</th><th class="num">净利率</th>
      <th class="num">ROE</th><th class="num">资产负债率</th><th class="num">PE</th></tr></thead>
      <tbody>${rows}</tbody>
    </table></div>`;
}

/* ---------------- 指标 ---------------- */
function fmtMetric(m) {
  if (m.unit === '%') return (m.value * 100).toFixed(1) + '<small>%</small>';
  if (m.unit === '次' && m.value > 500) return '—<small>应收极小</small>';
  return m.value.toFixed(2) + `<small>${m.unit}</small>`;
}

function renderMetrics() {
  const list = (state.metrics && state.metrics.metrics) || [];
  if (!list.length) { $('metricCards').innerHTML = '<div class="empty">暂无指标</div>'; return; }
  $('metricCards').innerHTML = list.map(m => `
    <div class="metric">
      <div class="k">${m.name}</div>
      <div class="v">${fmtMetric(m)}</div>
      <div class="f">${m.formula}</div>
    </div>`).join('');
}

/* ---------------- 趋势 ---------------- */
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
      renderTrend();
    });
  });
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

function periodLabel(p) {
  return p.includes('Q') ? p.slice(2) : p;
}

function trendNiceMax(v) {
  if (!v || v <= 0) return 1;
  const mag = Math.pow(10, Math.floor(Math.log10(v)));
  return Math.ceil(v / (mag / 2)) * (mag / 2);
}

function trendPctMax(v) {
  if (!v || v <= 0) return 10;
  const nice = [10, 20, 25, 30, 40, 50, 60, 80, 100, 120, 150, 200];
  for (const n of nice) if (v <= n) return n;
  return Math.ceil(v / 50) * 50;
}

function trendLegend(lines, x0) {
  return lines.map((d, idx) => {
    const lx = x0 + idx * 102;
    return `<rect x="${lx}" y="11" width="10" height="10" rx="2" fill="${d.color}"/><text x="${lx + 14}" y="20" font-size="10.5" fill="#4b5563">${d.label}</text>`;
  }).join('');
}

function renderTrend() {
  if (state.trendRange) { renderTrendMonthly(state.trendRange); return; }
  if ($('trendChips')) $('trendChips').style.display = '';
  if ($('trendMode')) $('trendMode').style.display = '';
  renderTrendChips();
  renderTrendMode();
  const series = (state.metrics && state.metrics.series) || [];
  const wrap = $('chartWrap');
  if (series.length < 2) { wrap.innerHTML = ''; return; }

  const barMode = state.trendMode === 'bar';
  const picked = TREND_DEFS.filter(d => state.trend.includes(d.key));
  const amount = picked.filter(d => d.unit === 'yi');
  const pcts = picked.filter(d => d.unit === 'pct');

  if (barMode && !amount.length) {
    wrap.innerHTML = '<div class="chart-hint">柱状模式需要至少选择一个金额指标：营业收入 或 净利润。</div>';
    return;
  }
  wrap.innerHTML = '';
  if (barMode) {
    renderTrendBars(series, amount, pcts);
  } else {
    // 金额（亿元）与比率（%）分开画：各用自己的坐标轴，避免把 47.9% 读成 47.9 亿元
    if (amount.length) renderTrendLines(series, amount, 'amount');
    if (pcts.length) renderTrendLines(series, pcts, 'pct');
  }
}

function renderTrendLines(series, lines, kind) {
  const wrap = $('chartWrap');
  const isPct = kind === 'pct';
  const W = 820, H = 272;
  const pad = { l: 64, r: 22, t: 34, b: 44 };
  const innerW = W - pad.l - pad.r, innerH = H - pad.t - pad.b;
  const vals = [];
  lines.forEach(d => series.forEach(s => {
    const raw = s[d.key];
    if (raw != null) vals.push(isPct ? raw * 100 : raw / 1e8);
  }));
  if (!vals.length) return;
  const yMax = isPct ? trendPctMax(Math.max(...vals, 0.01) * 1.08)
                     : trendNiceMax(Math.max(...vals, 1) * 1.12);
  const slot = innerW / series.length;
  const xc = i => pad.l + slot * (i + 0.5);
  const yOf = v => pad.t + innerH * (1 - v / yMax);
  const baseY = pad.t + innerH;

  let grid = '';
  for (let g = 0; g <= 4; g++) {
    const yy = pad.t + (innerH * g) / 4;
    const lv = yMax * (1 - g / 4);
    grid += `<line x1="${pad.l}" y1="${yy}" x2="${W - pad.r}" y2="${yy}" stroke="#eef2f7" ${g === 4 ? 'stroke="#cbd5e1"' : ''}/>`;
    grid += `<text x="${pad.l - 10}" y="${yy + 4}" font-size="10.5" fill="#9ca3af" text-anchor="end">${isPct ? lv.toFixed(0) + '%' : lv.toFixed(0)}</text>`;
  }

  let marks = '';
  lines.forEach(d => {
    const pts = [];
    series.forEach((s, i) => {
      const raw = s[d.key];
      if (raw == null) return;
      const val = isPct ? raw * 100 : raw / 1e8;
      pts.push({ x: xc(i), y: yOf(val), v: val, p: s.period });
    });
    if (!pts.length) return;
    marks += `<polyline points="${pts.map(pt => `${pt.x},${pt.y}`).join(' ')}" fill="none" stroke="${d.color}" stroke-width="2.2" stroke-linejoin="round"/>`;
    marks += pts.map(pt => `<circle cx="${pt.x}" cy="${pt.y}" r="3.6" fill="#fff" stroke="${d.color}" stroke-width="2"/>`).join('');
  });
  const labels = series.map((s, i) => `<text x="${xc(i)}" y="${H - 14}" font-size="10.5" fill="#6b7280" text-anchor="middle">${periodLabel(s.period)}</text>`).join('');

  const block = document.createElement('div');
  block.className = 'trend-block';
  block.innerHTML = `<div class="trend-block-title">${isPct ? '比率趋势（%）' : '金额趋势（亿元）'}</div>
    <svg viewBox="0 0 ${W} ${H}" width="100%">
      ${grid}
      <line x1="${pad.l}" y1="${baseY}" x2="${W - pad.r}" y2="${baseY}" stroke="#cbd5e1"/>
      ${marks}${labels}
      ${trendLegend(lines, pad.l)}
      <line class="trend-hover-line" x1="0" y1="${pad.t}" x2="0" y2="${baseY}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="4 4" opacity="0"/>
      <g class="trend-hover-dots" pointer-events="none"></g>
    </svg>`;
  wrap.appendChild(block);

  const svg = block.querySelector('svg');
  const tip = document.createElement('div');
  tip.className = 'chart-tip';
  block.appendChild(tip);
  const hl = svg.querySelector('.trend-hover-line');
  const dots = svg.querySelector('.trend-hover-dots');
  svg.style.cursor = 'crosshair';

  const hide = () => { hl.setAttribute('opacity', '0'); dots.innerHTML = ''; tip.style.display = 'none'; };
  const onMove = (ev) => {
    const r = svg.getBoundingClientRect();
    if (!r.width) return;
    const sx = (ev.clientX - r.left) / r.width * W;
    if (sx < pad.l - 14 || sx > W - pad.r + 14) { hide(); return; }
    const i = Math.max(0, Math.min(series.length - 1, Math.floor((sx - pad.l) / slot)));
    const x = xc(i);
    hl.setAttribute('x1', x); hl.setAttribute('x2', x); hl.setAttribute('opacity', '1');

    let dotSvg = '';
    lines.forEach(d => {
      const raw = series[i][d.key];
      if (raw == null) return;
      const val = isPct ? raw * 100 : raw / 1e8;
      dotSvg += `<circle cx="${x}" cy="${yOf(val)}" r="6" fill="#fff" stroke="${d.color}" stroke-width="3"/>`;
    });
    dots.innerHTML = dotSvg;

    const pstr = String(series[i].period);
    const fullPeriod = pstr.includes('Q') ? pstr : pstr + ' 年';
    let html = `<div class="tip-period">${fullPeriod}<span class="tip-sub">较上一期</span></div>`;
    lines.forEach(d => {
      const raw = series[i][d.key];
      const fmt = raw == null ? '—' : (isPct ? (raw * 100).toFixed(1) + '%' : (raw / 1e8).toFixed(2) + ' 亿元');
      let chg = '<span class="tip-chg flat">—</span>';
      const prevRaw = i > 0 ? series[i - 1][d.key] : null;
      if (raw != null && prevRaw != null) {
        if (isPct) {
          const diff = (raw - prevRaw) * 100;
          const cls = diff > 0.05 ? 'up' : diff < -0.05 ? 'down' : 'flat';
          const arrow = diff > 0.05 ? '▲ +' : diff < -0.05 ? '▼ ' : '';
          chg = `<span class="tip-chg ${cls}">${arrow}${diff.toFixed(1)} pp</span>`;
        } else {
          const ch = (raw - prevRaw) / Math.abs(prevRaw) * 100;
          const cls = ch > 0.05 ? 'up' : ch < -0.05 ? 'down' : 'flat';
          const arrow = ch > 0.05 ? '▲ +' : ch < -0.05 ? '▼ ' : '';
          chg = `<span class="tip-chg ${cls}">${arrow}${ch.toFixed(1)}%</span>`;
        }
      }
      html += `<div class="tip-row"><span class="tip-label"><i class="tip-dot" style="background:${d.color}"></i>${d.label}</span><span class="tip-nums"><b>${fmt}</b>${chg}</span></div>`;
    });
    tip.innerHTML = html;
    tip.style.display = 'block';
    const wr = block.getBoundingClientRect();
    const px = (r.left - wr.left) + (x / W) * r.width;
    const tw = tip.offsetWidth || 230;
    let left = px + 16;
    if (left + tw > wr.width - 6) left = px - tw - 16;
    if (left < 4) left = 4;
    tip.style.left = left + 'px';
    tip.style.top = '28px';
  };
  svg.addEventListener('pointermove', onMove);
  svg.addEventListener('pointerdown', onMove);
  svg.addEventListener('pointerleave', hide);
}

function renderTrendBars(series, bars, pcts) {
  const wrap = $('chartWrap');
  const W = 820, H = 320;
  const pad = { l: 64, r: 24, t: 40, b: 48 };
  const innerW = W - pad.l - pad.r, innerH = H - pad.t - pad.b;
  const baseY = pad.t + innerH;
  const vals = [];
  bars.forEach(d => series.forEach(s => { if (s[d.key] != null) vals.push(s[d.key] / 1e8); }));
  const yMax = trendNiceMax(Math.max(1, ...vals) * 1.12);
  const slot = innerW / series.length;
  const xc = i => pad.l + slot * (i + 0.5);

  let grid = '';
  for (let g = 0; g <= 4; g++) {
    const yy = pad.t + (innerH * g) / 4;
    grid += `<line x1="${pad.l}" y1="${yy}" x2="${W - pad.r}" y2="${yy}" stroke="#eef2f7" ${g === 4 ? 'stroke="#cbd5e1"' : ''}/>`;
    grid += `<text x="${pad.l - 10}" y="${yy + 4}" font-size="10.5" fill="#9ca3af" text-anchor="end">${(yMax * (1 - g / 4)).toFixed(0)}</text>`;
  }

  const n = bars.length;
  const gap = Math.min(10, Math.max(4, slot * 0.06));
  const bw = Math.max(10, Math.min(46, (slot * 0.8 - gap * (n - 1)) / n));
  const dense = slot < 64;
  let marks = '';
  series.forEach((s, i) => {
    const cx = xc(i);
    const groupW = n * bw + (n - 1) * gap;
    bars.forEach((d, k) => {
      const raw = s[d.key];
      if (raw == null) return;
      const v = raw / 1e8;
      const hh = Math.max(1, innerH * (v / yMax));
      const x0 = cx - groupW / 2 + k * (bw + gap);
      const y0 = baseY - hh;
      marks += `<rect x="${x0}" y="${y0}" width="${bw}" height="${hh}" rx="4" fill="${d.color}">
        <title>${d.label} ${s.period}：${v.toFixed(2)} 亿元</title></rect>`;
      const label = v >= 100 ? v.toFixed(0) : v.toFixed(1);
      const lx = x0 + bw / 2, ly = y0 - 6;
      const fs = dense ? 9 : (series.length > 5 ? 9.5 : 10.5);
      marks += dense
        ? `<text x="${lx}" y="${ly}" font-size="${fs}" fill="${d.color}" text-anchor="start" transform="rotate(-42 ${lx} ${ly})">${label}</text>`
        : `<text x="${lx}" y="${ly}" font-size="${fs}" fill="${d.color}" text-anchor="middle">${label}</text>`;
    });
  });
  const labels = series.map((s, i) => `<text x="${xc(i)}" y="${H - 16}" font-size="10.5" fill="#6b7280" text-anchor="middle">${periodLabel(s.period)}</text>`).join('');

  const block = document.createElement('div');
  block.className = 'trend-block';
  block.innerHTML = `<div class="trend-block-title">金额趋势（亿元）· 柱状</div>
    <svg viewBox="0 0 ${W} ${H}" width="100%">
      ${grid}
      <line x1="${pad.l}" y1="${baseY}" x2="${W - pad.r}" y2="${baseY}" stroke="#cbd5e1"/>
      ${marks}${labels}
      ${trendLegend(bars, pad.l)}
    </svg>` + (pcts.length ? '<div class="trend-bar-note">柱状模式仅显示金额指标；比率类指标请切回折线查看。</div>' : '');
  wrap.appendChild(block);
}

/* ---------------- 月度走势（整年 12 个月 / 单季度 3 个月，真实月K） ---------------- */
function renderTrendQuarterSelect() {
  const ys = $('trendYear'), qs = $('trendQuarter');
  if (!ys || !qs) return;
  const ql = (state.periods && state.periods.quarterly) || [];
  const years = Array.from(new Set(ql.map(p => p.slice(0, 4)))).sort().reverse();
  const cur = state.trendRange || '';
  let curYear = '';
  if (cur.includes('Q')) curYear = cur.slice(0, 4);
  else if (/^\d{4}$/.test(cur)) curYear = cur;

  ys.innerHTML = '<option value="">多期趋势</option>' +
    years.map(y => `<option value="${y}"${y === curYear ? ' selected' : ''}>${y} 年</option>`).join('');
  if (!curYear) {
    qs.innerHTML = '<option value="">先选年份</option>';
    qs.disabled = true;
    return;
  }
  const qsOfYear = ql.filter(p => p.startsWith(curYear));
  qs.disabled = false;
  qs.innerHTML = '<option value=""' + (cur === curYear ? ' selected' : '') + '>全年（12 个月）</option>' +
    qsOfYear.map(p => `<option value="${p}"${p === cur ? ' selected' : ''}>${p.slice(4)}（3 个月）</option>`).join('');
}

async function renderTrendMonthly(range) {
  if ($('trendChips')) $('trendChips').style.display = 'none';
  if ($('trendMode')) $('trendMode').style.display = 'none';
  $('chartWrap').innerHTML = '<div class="chart-hint"><span class="spinner"></span>加载月度行情…</div>';
  try {
    const d = await api(`/companies/${state.current.code}/monthly?period=${encodeURIComponent(range)}`);
    drawMonthlyChart(d);
  } catch (e) {
    $('chartWrap').innerHTML = '<div class="chart-hint">' + e.message + '</div>';
  }
}

function drawMonthlyChart(d) {
  const pts = d.points || [];
  if (!pts.length) { $('chartWrap').innerHTML = '<div class="chart-hint">该区间暂无月度行情</div>'; return; }
  const many = pts.length > 4;
  const W = 820, H = many ? 340 : 330;
  const pad = { l: 76, r: 76, t: 50, b: 60 };
  const innerW = W - pad.l - pad.r, innerH = H - pad.t - pad.b;

  const closes = pts.map(p => p.close);
  const lo = Math.min(...closes), hi = Math.max(...closes);
  const span = Math.max(hi - lo, hi * 0.02, 1);
  const yMin = lo - span * 0.15, yMax = hi + span * 0.15;
  const y = v => pad.t + innerH * (1 - (v - yMin) / (yMax - yMin));
  const slot = innerW / pts.length;
  const xc = i => pad.l + slot * (i + 0.5);

  const moms = pts.map(p => (p.mom == null ? null : p.mom * 100));
  const maxAbs = Math.max(1, ...moms.filter(v => v != null).map(Math.abs));
  const pMax = Math.max(2, Math.ceil(maxAbs / 2) * 2);
  const yP = v => pad.t + innerH * (1 - (v + pMax) / (2 * pMax));

  let grid = '';
  for (let g = 0; g <= 4; g++) {
    const yy = pad.t + (innerH * g) / 4;
    const val = yMax - ((yMax - yMin) * g) / 4;
    const pv = pMax - (2 * pMax * g) / 4;
    grid += `<line x1="${pad.l}" y1="${yy}" x2="${W - pad.r}" y2="${yy}" stroke="#eef2f7" ${g === 4 ? 'stroke="#cbd5e1"' : ''}/>`;
    grid += `<text x="${pad.l - 10}" y="${yy + 4}" font-size="10.5" fill="#9ca3af" text-anchor="end">${val.toFixed(2)}</text>`;
    grid += `<text x="${W - pad.r + 10}" y="${yy + 4}" font-size="10.5" fill="#9ca3af">${pv > 0 ? '+' : ''}${pv.toFixed(0)}%</text>`;
  }
  if (moms.some(v => v != null)) {
    const y0 = yP(0);
    grid += `<line x1="${pad.l}" y1="${y0}" x2="${W - pad.r}" y2="${y0}" stroke="#fde68a" stroke-dasharray="4 4"/>`;
  }

  let marks = '';
  const line = pts.map((p, i) => `${xc(i)},${y(p.close)}`).join(' ');
  marks += `<polyline points="${line}" fill="none" stroke="#2563eb" stroke-width="2.4" stroke-linejoin="round"/>`;

  const momPts = [];
  pts.forEach((p, i) => {
    if (p.mom == null) return;
    momPts.push({ x: xc(i), y: yP(p.mom * 100), v: p.mom * 100, p });
  });
  if (momPts.length) {
    marks += `<polyline points="${momPts.map(m => `${m.x},${m.y}`).join(' ')}" fill="none" stroke="#f59e0b" stroke-width="2" stroke-dasharray="6 4"/>`;
    momPts.forEach(m => {
      marks += `<circle cx="${m.x}" cy="${m.y}" r="${many ? 3 : 4}" fill="#fff" stroke="#f59e0b" stroke-width="2"/>`;
      if (!many) {
        const color = m.v >= 0 ? '#dc2626' : '#16a34a';
        const upward = m.v >= 0 ? '▲' : '▼';
        marks += `<text x="${m.x + 8}" y="${m.y - 8}" font-size="10.5" fill="${color}" text-anchor="start">${upward} ${m.v >= 0 ? '+' : ''}${m.v.toFixed(2)}%</text>`;
      }
    });
  }

  pts.forEach((p, i) => {
    const px = xc(i), py = y(p.close);
    marks += `<circle cx="${px}" cy="${py}" r="${many ? 3.5 : 4.5}" fill="#fff" stroke="#2563eb" stroke-width="2.2"/>`;
    marks += `<text x="${px}" y="${py + (many ? 14 : 17)}" font-size="${many ? 8.5 : 11}" fill="#1d4ed8" text-anchor="middle">${p.close.toFixed(2)}</text>`;
    marks += `<text x="${px}" y="${H - 30}" font-size="${many ? 9.5 : 11.5}" fill="#4b5563" text-anchor="middle">${p.label}</text>`;
  });

  const pLabel = (d.mode === 'year')
    ? `${d.period} 年 · 全年 ` + pts.length + ' 个月'
    : `${d.period} · 季度内月度`;
  const legend = `<rect x="${pad.l}" y="${pad.t - 34}" width="10" height="10" rx="2" fill="#2563eb"/>
    <text x="${pad.l + 15}" y="${pad.t - 25}" font-size="10.5" fill="#4b5563">收盘价（元）· ${pLabel}</text>
    <rect x="${pad.l + 260}" y="${pad.t - 34}" width="10" height="10" rx="2" fill="#f59e0b"/>
    <text x="${pad.l + 275}" y="${pad.t - 25}" font-size="10.5" fill="#4b5563">环比（较上月）%</text>`;

  const last = pts[pts.length - 1];
  const summary = last && last.mom != null
    ? `<div class="mom-summary">最新月度（${last.label}）较上月 ${last.mom >= 0 ? '上涨' : '下跌'} <b style="color:${last.mom >= 0 ? '#dc2626' : '#16a34a'}">${(Math.abs(last.mom) * 100).toFixed(2)}%</b></div>`
    : '';

  $('chartWrap').innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" width="100%">
      ${grid}${marks}${legend}
      <line class="month-hover-line" x1="0" y1="${pad.t}" x2="0" y2="${pad.t + innerH}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="4 4" opacity="0"/>
      <g class="month-hover-dots" pointer-events="none"></g>
      <text x="${pad.l - 10}" y="${pad.t - 10}" font-size="10" fill="#9ca3af" text-anchor="end">元</text>
      <text x="${W - pad.r + 10}" y="${pad.t - 10}" font-size="10" fill="#9ca3af">环比</text>
      <text x="${W - pad.r}" y="${H - 8}" font-size="10" fill="#9ca3af" text-anchor="end">数据来源：${d.source || '腾讯证券月K'}</text>
    </svg>` + summary;

  // ---- 月度走势悬停：竖线 + 高亮点 + 收盘 / 环比 / 区间涨跌 tooltip ----
  const msvg = $('chartWrap').querySelector('svg');
  const mtip = document.createElement('div');
  mtip.className = 'chart-tip';
  $('chartWrap').appendChild(mtip);
  const mhl = msvg.querySelector('.month-hover-line');
  const mhd = msvg.querySelector('.month-hover-dots');
  msvg.style.cursor = 'crosshair';
  const mhide = () => { mhl.setAttribute('opacity', '0'); mhd.innerHTML = ''; mtip.style.display = 'none'; };
  const mon = (ev) => {
    const r = msvg.getBoundingClientRect();
    if (!r.width) return;
    const sx = (ev.clientX - r.left) / r.width * W;
    if (sx < pad.l - 10 || sx > W - pad.r + 10) { mhide(); return; }
    const i = Math.max(0, Math.min(pts.length - 1, Math.floor((sx - pad.l) / slot)));
    const p = pts[i];
    const x = xc(i);
    mhl.setAttribute('x1', x); mhl.setAttribute('x2', x); mhl.setAttribute('opacity', '1');
    mhd.innerHTML = `<circle cx="${x}" cy="${y(p.close)}" r="6.5" fill="#fff" stroke="#2563eb" stroke-width="3"/>`;
    const momCls = p.mom == null || Math.abs(p.mom) < 0.00005 ? 'flat' : (p.mom > 0 ? 'up' : 'down');
    const momTxt = p.mom == null ? '—' : ((p.mom > 0 ? '▲ +' : p.mom < 0 ? '▼ ' : '') + (p.mom * 100).toFixed(2) + '%');
    const chg = (p.close / pts[0].close - 1) * 100;
    const chgCls = Math.abs(chg) < 0.005 ? 'flat' : (chg > 0 ? 'up' : 'down');
    const chgTxt = (chg > 0 ? '▲ +' : chg < 0 ? '▼ ' : '') + chg.toFixed(2) + '%';
    const parts = String(p.month).split('-');
    mtip.innerHTML = `<div class="tip-period">${parts[0]} 年 ${parseInt(parts[1], 10)} 月<span class="tip-sub">${p.date || ''}</span></div>
      <div class="tip-row"><span class="tip-label"><i class="tip-dot" style="background:#2563eb"></i>收盘价</span><span class="tip-nums"><b>${p.close.toFixed(2)} 元</b></span></div>
      <div class="tip-row"><span class="tip-label"><i class="tip-dot" style="background:#f59e0b"></i>环比（较上月）</span><span class="tip-nums"><b class="tip-chg ${momCls}">${momTxt}</b></span></div>
      <div class="tip-row"><span class="tip-label"><i class="tip-dot" style="background:#94a3b8"></i>区间涨跌（自首月）</span><span class="tip-nums"><b class="tip-chg ${chgCls}">${chgTxt}</b></span></div>`;
    mtip.style.display = 'block';
    const wr = $('chartWrap').getBoundingClientRect();
    const px = (r.left - wr.left) + (x / W) * r.width;
    const tw = mtip.offsetWidth || 240;
    let left = px + 16;
    if (left + tw > wr.width - 6) left = px - tw - 16;
    if (left < 4) left = 4;
    mtip.style.left = left + 'px';
    mtip.style.top = '18px';
  };
  msvg.addEventListener('pointermove', mon);
  msvg.addEventListener('pointerdown', mon);
  msvg.addEventListener('pointerleave', mhide);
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
      toast('已保存，指标与估值重新计算');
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
    box.innerHTML = '<div class="empty">季度不生成解读，切换到「年度」查看。</div>';
    return;
  }
  if (!ins || !ins.sections || !ins.sections.length) {
    badge.textContent = '未生成';
    box.innerHTML = '<div class="empty">还没有研究解读，点右上角「生成投资结论」会一并生成。</div>';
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

/* ---------------- 研报导出 ---------------- */
async function exportBrief() {
  if (!state.current) return toast('请先选择公司');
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
    a.download = `${state.current.code}_${state.period}_投研简报.pdf`;
    a.click();
    URL.revokeObjectURL(url);
    toast('研报已导出');
  } catch (e) {
    toast(e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = '导出研报';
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
        loadRecommendations();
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




/* ---------------- 推荐公司（基础 + 社区精选） ---------------- */
function pctText(v) { return v == null ? '—' : (v * 100).toFixed(1) + '%'; }

function recoCard(c, community) {
  return `
      <div class="reco-card${community ? ' community' : ''}" data-code="${c.code}" data-period="${c.period}">
        <div class="reco-name">${c.name}<span>${c.code}</span></div>
        <div class="reco-ind">${c.industry || '—'} · ${c.period} 年报${community ? ' · ' + c.uploader + ' 上传' : ''}</div>
        <div class="reco-reason">${c.reason}</div>
        <div class="reco-metrics">ROE ${pctText(c.roe)} · 净利率 ${pctText(c.net_margin)}${c.pe ? ' · PE ' + c.pe + '×' : ''}</div>
        <div class="reco-price">${c.price ? c.price.toFixed(2) + ' 元' : '—'}</div>
      </div>`;
}

function bindRecoCards(selector) {
  document.querySelectorAll(selector).forEach(el => {
    el.addEventListener('click', async () => {
      await selectCompany(el.dataset.code, el.dataset.period);
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });
  });
}

async function loadRecommendations() {
  try {
    const data = await api('/me/recommendations');
    $('recoPanel').style.display = '';
    const isNew = !!data.is_new;
    $('recoTag').textContent = '为你推荐';
    $('recoSub').textContent = isNew
      ? '点击卡片即可开始分析'
      : '点击卡片查看；你也可以上传年报，通过质量校验后会进入「社区精选」供其他用户查看';
    $('recoGrid').innerHTML = (data.items || []).map(c => recoCard(c, false)).join('');
    bindRecoCards('#recoGrid .reco-card');
    const community = data.community || [];
    $('recoCommunityWrap').style.display = community.length ? '' : 'none';
    $('recoCommunity').innerHTML = community.map(c => recoCard(c, true)).join('');
    bindRecoCards('#recoCommunity .reco-card');
  } catch (e) { /* 推荐失败不影响主流程 */ }
}

/* ---------------- 共享报告库 ---------------- */
let libScope = 'all';

function libStatusTag(status) {
  if (status === 'success') return '<span class="pill">已解析</span>';
  if (status === 'failed') return '<span class="pill low">失败</span>';
  return '<span class="pill low">处理中</span>';
}

async function openLibrary(scope = 'all') {
  libScope = scope;
  $('libModal').classList.add('show');
  document.querySelectorAll('#libScope button').forEach(b => b.classList.toggle('active', b.dataset.scope === scope));
  $('libBody').innerHTML = '<div class="lib-empty">加载中…</div>';
  try {
    const data = await api(`/filings?scope=${scope}&size=200`);
    const list = data.items || [];
    if (!list.length) {
      $('libBody').innerHTML = '<div class="lib-empty">' + (scope === 'mine' ? '你还没有上传过报告。' : '暂无报告。') + '</div>';
      return;
    }
    const rows = list.map(f => `
      <tr class="${f.mine ? 'mine' : ''}">
        <td>${f.company_name}（${f.company_code}）</td>
        <td>${f.period}</td>
        <td>${f.uploader}${f.mine ? ' <span class="tag">我上传的</span>' : ''}${f.uploader === '系统预置' ? ' <span class="tag seed">预置</span>' : ''}</td>
        <td>${libStatusTag(f.status)}</td>
        <td class="num">${f.items}</td>
        <td>${(f.created_at || '').slice(0, 16).replace('T', ' ')}</td>
        <td><button class="ghost small" data-code="${f.company_code}" data-period="${f.period}">查看</button></td>
      </tr>`).join('');
    $('libBody').innerHTML = `
      <div class="hint" style="margin-bottom:6px">共 ${data.total} 份报告，续显示最近 ${list.length} 份</div>
      <table class="libtbl">
        <thead><tr><th>公司</th><th>报告期</th><th>上传者</th><th>状态</th><th>科目数</th><th>上传时间</th><th></th></tr></thead>
        <tbody>${rows}</tbody>
      </table>`;
    document.querySelectorAll('#libBody button[data-code]').forEach(btn => {
      btn.addEventListener('click', async () => {
        const code = btn.dataset.code;
        const period = btn.dataset.period;
        $('libModal').classList.remove('show');
        await selectCompany(code, period);
      });
    });
  } catch (e) {
    $('libBody').innerHTML = '<div class="lib-empty">' + e.message + '</div>';
  }
}

if ($('libBtn')) {
  $('libBtn').addEventListener('click', () => openLibrary('all'));
  $('libClose').addEventListener('click', () => $('libModal').classList.remove('show'));
  $('libModal').addEventListener('click', (e) => {
    if (e.target === $('libModal')) $('libModal').classList.remove('show');
  });
  document.querySelectorAll('#libScope button').forEach(b => {
    b.addEventListener('click', () => openLibrary(b.dataset.scope));
  });
}

/* ---------------- 个人中心 ---------------- */
function fmtTime(t) {
  return t ? String(t).slice(0, 16).replace('T', ' ') : '—';
}

async function openProfile() {
  $('profileModal').classList.add('show');
  $('profileFilings').innerHTML = '<div class="empty">加载中…</div>';
  try {
    const p = await api('/me/profile');
    const u = p.user || {};
    $('profileAvatar').textContent = (u.username || '?').slice(0, 1).toUpperCase();
    $('profileName').textContent = u.username || '—';
    $('profileRole').textContent = '标准用户 · 注册于 ' + fmtTime(u.created_at) + ' · ID ' + (u.id || '—');
    const s = p.stats || {};
    $('profileStats').innerHTML = `
      <div class="profile-stat"><div class="k">我上传的报告</div><div class="v">${p.upload_count || 0}</div></div>
      <div class="profile-stat"><div class="k">系统公司数</div><div class="v">${s.companies || 0}</div></div>
      <div class="profile-stat"><div class="k">系统报告数</div><div class="v">${s.filings || 0}</div></div>
      <div class="profile-stat"><div class="k">财务科目数</div><div class="v">${s.items || 0}</div></div>`;
    const list = p.my_filings || [];
    if (!list.length) {
      $('profileFilings').innerHTML = '<div class="empty">还没有上传记录，在左侧上传一份年报后会出现在这里。</div>';
    } else {
      $('profileFilings').innerHTML = list.map(f => `
        <div class="profile-filing">
          <span>${f.company_name}（${f.company_code}）· ${f.period} 年报</span>
          <span class="fname">${f.file_name || '—'}</span>
          <span class="ftime">${fmtTime(f.created_at)}</span>
        </div>`).join('');
    }
  } catch (e) {
    $('profileFilings').innerHTML = '<div class="empty">' + e.message + '</div>';
  }
}

if ($('profileBtn')) {
  $('profileBtn').addEventListener('click', openProfile);
  $('profileClose').addEventListener('click', () => $('profileModal').classList.remove('show'));
  $('profileModal').addEventListener('click', (e) => {
    if (e.target === $('profileModal')) $('profileModal').classList.remove('show');
  });
}


/* ---------------- AI 投研助手 ---------------- */
function chatEscape(t) {
  return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function renderChat() {
  const box = $('chatMsgs');
  if (!state.chat || !state.chat.length) { box.innerHTML = ''; return; }
  box.innerHTML = state.chat.map(m => `
    <div class="chat-msg ${m.role}">
      ${m.role === 'assistant' ? '<div class="chat-avatar">AI</div>' : ''}
      <div class="chat-bubble">${chatEscape(m.content)}${m.role === 'assistant'
        ? (m.citations || []).map(c => `<span class="cite" data-page="${c.page}" data-quote="${escapeAttr(c.quote)}">第 ${c.page} 页 · 引用</span>`).join('')
          + (m.sources || []).map(x => `<span class="kb-tag">知识库 · ${x.title}</span>`).join('')
        : ''}</div>
    </div>`).join('') + (state.chatTyping ? '<div class="chat-typing">AI 正在思考…</div>' : '');
  box.querySelectorAll('.cite').forEach(el => {
    el.addEventListener('click', () => {
      $('modalQuote').textContent = el.dataset.quote;
      $('modalPage').textContent = '来源：第 ' + el.dataset.page + ' 页';
      $('modal').classList.add('show');
    });
  });
  box.scrollTop = box.scrollHeight;
}

function resetChat() {
  state.chat = [];
  state.chatTyping = false;
  if (!$('chatMsgs')) return;
  if (state.current) {
    state.chat.push({
      role: 'assistant',
      content: `已加载 ${state.current.name}（${state.current.code}）${state.period} 的数据，可以问我关于这份报告的问题：估值贵不贵、主要风险、现金流质量、成长性等。`,
      citations: [],
    });
  }
  renderChat();
}

async function sendChat(text) {
  const question = (text || '').trim();
  if (!question || !state.current || !state.period) return;
  if (state.chatTyping) return;
  state.chat.push({ role: 'user', content: question, citations: [] });
  state.chatTyping = true;
  renderChat();
  $('chatInput').value = '';
  try {
    const history = state.chat.slice(-6).map(m => ({ role: m.role, content: m.content }));
    const data = await api(`/companies/${state.current.code}/chat`, {
      method: 'POST',
      body: { period: state.period, question, history },
    });
    state.chatTyping = false;
    state.chat.push({ role: 'assistant', content: data.answer, citations: data.citations || [], sources: data.sources || [], model: data.model });
    renderChat();
  } catch (e) {
    state.chatTyping = false;
    state.chat.push({ role: 'assistant', content: '抱歉，回答失败：' + e.message, citations: [] });
    renderChat();
  }
}

if ($('chatSend')) {
  $('chatSend').addEventListener('click', () => sendChat($('chatInput').value));
  $('chatInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); sendChat($('chatInput').value); }
  });
  document.querySelectorAll('#chatQuick button').forEach(b => {
    b.addEventListener('click', () => sendChat(b.dataset.q));
  });
}


/* ---------------- 自选股 ---------------- */
async function loadWatchlist() {
  try {
    const d = await api('/me/watchlist');
    state.watchlist = d.items || [];
  } catch (e) { state.watchlist = []; }
  renderWatchlist();
  updateWatchButton();
}

function renderWatchlist() {
  const box = $('watchList');
  if (!box) return;
  const list = state.watchlist || [];
  $('watchCount').textContent = String(list.length);
  box.innerHTML = list.length ? list.map(w => `
    <div class="watch-item" data-code="${w.code}">${w.name}<span>${w.code}</span></div>`).join('')
    : '<div class="hint">点击公司名称右侧 ☆ 加入自选</div>';
  box.querySelectorAll('.watch-item').forEach(el => {
    el.addEventListener('click', () => selectCompany(el.dataset.code));
  });
}

function updateWatchButton() {
  const btn = $('watchBtn');
  if (!btn) return;
  const code = state.current ? state.current.code : '';
  const inList = (state.watchlist || []).some(w => w.code === code);
  btn.textContent = inList ? '★ 已自选' : '☆ 自选';
  btn.classList.toggle('active', inList);
}

async function toggleWatch() {
  if (!state.current) return;
  const btn = $('watchBtn');
  const code = state.current.code;
  const inList = (state.watchlist || []).some(w => w.code === code);
  if (btn) btn.disabled = true;
  try {
    if (inList) await api('/me/watchlist/' + code, { method: 'DELETE' });
    else await api('/me/watchlist', { method: 'POST', body: { code } });
    await loadWatchlist();
    toast(inList ? '已移出自选' : '已加入自选');
  } catch (e) {
    toast(e.message);
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* ---------------- 杜邦分析 + 风险信号 ---------------- */
async function loadAnalysis() {
  if (!state.current || !state.period) return;
  const code = state.current.code, period = state.period;
  try {
    const d = await api(`/companies/${code}/analysis?period=${period}`);
    if (!state.current || state.current.code !== code || state.period !== period) return;
    renderAnalysis(d);
  } catch (e) {
    if (state.current && state.current.code === code && state.period === period && $('analysisRow')) $('analysisRow').innerHTML = '';
  }
}

function renderAnalysis(d) {
  const box = $('analysisRow');
  if (!box) return;
  const parts = [];
  const dp = d.dupont || {};
  if (dp.available) {
    const f = {};
    (dp.factors || []).forEach(x => { f[x.code] = x; });
    const fmt = (x) => x ? (x.unit === '%' ? (x.value * 100).toFixed(1) + '%' : Number(x.value).toFixed(2) + ' ' + x.unit) : '—';
    parts.push(`<div class="dupont-line">ROE 拆解：净利率 ${fmt(f.net_margin)} × 总资产周转率 ${fmt(f.asset_turnover)} × 权益乘数 ${fmt(f.equity_multiplier)} = <b>ROE ${(dp.roe * 100).toFixed(1)}%</b>（${dp.basis}）</div>`);
  } else {
    parts.push(`<div class="dupont-line">${dp.message || '暂无杜邦拆解'}</div>`);
  }
  const risks = d.risks || [];
  if (risks.length) {
    parts.push('<div class="risk-flags">' + risks.map(r => {
      const val = r.code === 'high_debt_ratio' ? (r.value * 100).toFixed(1) + '%'
        : (r.value != null ? Number(r.value).toFixed(2) + ' 倍' : '');
      const lbl = r.code === 'receivables_pressure' || r.code === 'inventory_pressure' ? (r.value * 100).toFixed(1) + '%' : val;
      return `<span class="risk-flag ${r.level}" title="${r.evidence}">⚠ ${r.title}（${lbl}）</span>`;
    }).join('') + '</div>');
  } else {
    parts.push('<div class="risk-ok">✓ 未触发风险阈值</div>');
  }
  box.innerHTML = parts.join('');
}

/* ---------------- 导出 CSV ---------------- */
function exportCsv() {
  if (!state.current || !state.financials) return;
  const rows = [['类型', '名称', '数值', '单位', '页码 / 公式']];
  (state.metrics.metrics || []).forEach(m => {
    rows.push(['指标', m.name, m.value, m.unit, m.formula || '']);
  });
  (state.financials.statements || []).forEach(st => {
    (st.items || []).forEach(it => {
      rows.push([st.title, it.name, (it.value / 1e8).toFixed(2), '亿元', '第 ' + (it.page || '—') + ' 页']);
    });
  });
  const csv = '\ufeff' + rows.map(r => r.map(x => '"' + String(x == null ? '' : x).replace(/"/g, '""') + '"').join(',')).join('\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${state.current.code}_${state.period}_财务数据.csv`;
  a.click();
  URL.revokeObjectURL(url);
  toast('已导出 CSV');
}


/* ---------------- 全局 AI 投研顾问 ---------------- */
function aiEsc(t) {
  return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function renderAi() {
  const box = $('aiMsgs');
  if (!box) return;
  const msgs = state.aiChat || [];
  box.innerHTML = msgs.map(m => `
    <div class="chat-msg ${m.role}">
      ${m.role === 'assistant' ? '<div class="chat-avatar">AI</div>' : ''}
      <div class="chat-bubble">${aiEsc(m.content)}${m.role === 'assistant'
        ? (m.sources || []).map(x => `<span class="ai-src-tag">数据 · ${x.name}</span>`).join('')
          + (m.knowledge || []).map(x => `<span class="kb-tag">知识库 · ${x.title}</span>`).join('')
        : ''}</div>
    </div>`).join('') + (state.aiTyping ? '<div class="chat-typing">AI 正在思考…</div>' : '');
  box.scrollTop = box.scrollHeight;
}

function openAi() {
  $('aiPanel').classList.add('open');
  if (!state.aiChat || !state.aiChat.length) {
    state.aiChat = [{
      role: 'assistant',
      content: '我是全局 AI 投研顾问，掌握系统里全部公司的最新数据。可以让我推荐、筛选、对比公司，或看看你的自选股；也可以问财务概念（如 WACC、杜邦分析）。',
      sources: [], knowledge: [],
    }];
  }
  renderAi();
}

async function sendAi(text) {
  const question = (text || '').trim();
  if (!question || state.aiTyping) return;
  state.aiChat.push({ role: 'user', content: question, sources: [], knowledge: [] });
  state.aiTyping = true;
  renderAi();
  $('aiInput').value = '';
  try {
    const history = state.aiChat.slice(-6).map(m => ({ role: m.role, content: m.content }));
    const data = await api('/ai/chat', { method: 'POST', body: { question, history } });
    state.aiTyping = false;
    state.aiChat.push({ role: 'assistant', content: data.answer,
      sources: data.sources || [], knowledge: data.knowledge || [], model: data.model });
    renderAi();
  } catch (e) {
    state.aiTyping = false;
    state.aiChat.push({ role: 'assistant', content: '抱歉，回答失败：' + e.message, sources: [], knowledge: [] });
    renderAi();
  }
}

if ($('aiFab')) {
  $('aiFab').addEventListener('click', openAi);
  $('aiClose').addEventListener('click', () => $('aiPanel').classList.remove('open'));
  if ($('aiTopBtn')) $('aiTopBtn').addEventListener('click', openAi);
  $('aiSend').addEventListener('click', () => sendAi($('aiInput').value));
  $('aiInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); sendAi($('aiInput').value); }
  });
  document.querySelectorAll('#aiQuick button').forEach(b => {
    b.addEventListener('click', () => sendAi(b.dataset.q));
  });
}

/* ---------------- 绑定 ---------------- */
$('loginForm').addEventListener('submit', (e) => {
  e.preventDefault();
  login($('username').value.trim(), $('password').value);
});
$('registerForm').addEventListener('submit', (e) => {
  e.preventDefault();
  register($('regUsername').value.trim(), $('regPassword').value, $('regConfirm').value);
});
document.querySelectorAll('.login-tabs button').forEach(b => {
  b.addEventListener('click', () => {
    document.querySelectorAll('.login-tabs button').forEach(x => x.classList.toggle('active', x === b));
    const isLogin = b.dataset.tab === 'login';
    $('loginForm').style.display = isLogin ? '' : 'none';
    $('registerForm').style.display = isLogin ? 'none' : '';
    $('loginError').textContent = '';
    $('regError').textContent = '';
  });
});
if ($('pwdBtn')) $('pwdBtn').addEventListener('click', () => {
  $('pwdError').textContent = '';
  $('oldPwd').value = ''; $('newPwd').value = ''; $('newPwd2').value = '';
  $('pwdModal').classList.add('show');
});
$('pwdCancel').addEventListener('click', () => $('pwdModal').classList.remove('show'));
$('pwdSubmit').addEventListener('click', async () => {
  const err = $('pwdError');
  err.textContent = '';
  const oldPwd = $('oldPwd').value;
  const newPwd = $('newPwd').value;
  const newPwd2 = $('newPwd2').value;
  if (!oldPwd || !newPwd) { err.textContent = '请填写原密码和新密码'; return; }
  if (newPwd.length < 6) { err.textContent = '新密码至少 6 位'; return; }
  if (newPwd !== newPwd2) { err.textContent = '两次输入的新密码不一致'; return; }
  const btn = $('pwdSubmit');
  btn.disabled = true;
  try {
    await api('/auth/change-password', { method: 'POST', body: { old_password: oldPwd, new_password: newPwd } });
    toast('密码已修改');
    $('pwdModal').classList.remove('show');
  } catch (e) {
    err.textContent = e.message;
  } finally {
    btn.disabled = false;
  }
});
if ($('trendQuarter')) {
  $('trendQuarter').addEventListener('change', (e) => {
    const q = e.target.value || '';
    const y = $('trendYear') ? $('trendYear').value : '';
    state.trendQuarter = q;
    state.trendRange = q || y || '';
    renderTrendQuarterSelect();
    renderTrend();
  });
}
if ($('trendYear')) {
  $('trendYear').addEventListener('change', (e) => {
    const y = e.target.value || '';
    state.trendQuarter = '';
    state.trendRange = y;
    renderTrendQuarterSelect();
    renderTrend();
  });
}
if ($('companySearch')) {
  $('companySearch').addEventListener('input', (e) => {
    const v = e.target.value;
    clearTimeout(state.companySearchTimer);
    state.companySearchTimer = setTimeout(() => doCompanySearch(v), 220);
  });
}
if ($('watchBtn')) $('watchBtn').addEventListener('click', toggleWatch);
if ($('exportBtn')) $('exportBtn').addEventListener('click', exportCsv);
$('fillDemo').addEventListener('click', () => {
  $('username').value = 'researcher';
  $('password').value = 'demo1234';
});
$('logoutBtn').addEventListener('click', logout);
$('thesisBtn').addEventListener('click', generateThesis);
$('briefBtn').addEventListener('click', exportBrief);
$('uploadBtn').addEventListener('click', uploadPdf);
$('recalcBtn').addEventListener('click', recalcValuation);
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
      const me = await api('/auth/me');
      state.user = me;
      const remember = !!localStorage.getItem('fr_token');
      localStorage.setItem('fr_user', JSON.stringify(me));
      if (!remember) sessionStorage.setItem('fr_user', JSON.stringify(me));
      await enterApp();
      return;
    } catch (e) { logout(); }
  }
  if (demo) await login('researcher', 'demo1234');
})();

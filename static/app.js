/* FinResearch 前端：原生 JS，无构建步骤 */
const API = '/api/v1';

const state = {
  token: sessionStorage.getItem('fr_token') || '',
  user: JSON.parse(sessionStorage.getItem('fr_user') || 'null'),
  companies: [],
  current: null,
  period: '',
  metrics: null,
  financials: null,
  insight: null,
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
  await loadCompanyData();
}

async function loadCompanyData() {
  if (!state.current) return;
  const code = state.current.code;
  try {
    const fin = await api(`/companies/${code}/financials`);
    state.financials = fin;
    state.period = fin.period;
    renderFinancials();

    const met = await api(`/companies/${code}/metrics?period=${fin.period}&years=3`);
    state.metrics = met;
    renderMetrics();
    renderChart();

    try {
      const ins = await api(`/companies/${code}/insights/${fin.period}`);
      state.insight = ins;
      renderInsight(ins);
    } catch (e) {
      renderInsight(null);
    }
  } catch (e) {
    state.financials = null;
    state.metrics = null;
    $('companyTitle').textContent = state.current.name;
    $('companySub').textContent = e.message;
    $('metricCards').innerHTML = '<div class="empty">暂无数据</div>';
    $('finTable').innerHTML = '<div class="empty">暂无数据，请在左侧上传年报 PDF</div>';
    $('chartWrap').innerHTML = '';
    $('periodBadge').textContent = '—';
  }
}

/* ---------------- 渲染：公司头 ---------------- */
function renderHead() {
  const c = state.current || {};
  $('companyTitle').textContent = c.name || '请选择一家公司';
  $('companySub').textContent = c.code ? `${c.code} · ${c.industry || '—'} · ${c.market || ''}` : '';
  $('periodBadge').textContent = state.period ? state.period + ' 年' : '—';
}

/* ---------------- 渲染：指标 ---------------- */
function fmtMetric(m) {
  if (m.unit === '%') return (m.value * 100).toFixed(1) + '<small>%</small>';
  return m.value.toFixed(2) + `<small>${m.unit}</small>`;
}

function renderMetrics() {
  renderHead();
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

function renderChart() {
  const series = (state.metrics && state.metrics.series) || [];
  if (series.length < 2) {
    $('chartWrap').innerHTML = '';
    return;
  }
  const W = 640, H = 190, pad = 44;
  const vals = series.map(s => s.revenue / 1e8);
  const max = Math.max(...vals) * 1.12;
  const min = Math.min(...vals) * 0.85;
  const x = i => pad + i * (W - pad * 1.6) / (vals.length - 1);
  const y = v => H - 34 - ((v - min) / (max - min || 1)) * (H - 70);
  const pts = vals.map((v, i) => `${x(i)},${y(v)}`).join(' ');
  const dots = vals.map((v, i) => `<circle cx="${x(i)}" cy="${y(v)}" r="3.5" fill="#2563eb"/>`).join('');
  const labels = series.map((s, i) => `<text x="${x(i)}" y="${H - 12}" font-size="11" fill="#6b7280" text-anchor="middle">${s.period}</text>`).join('');
  const values = vals.map((v, i) => `<text x="${x(i)}" y="${y(v) - 10}" font-size="11" fill="#1f2937" text-anchor="middle">${v.toFixed(0)}</text>`).join('');
  $('chartWrap').innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}">
      <polyline points="${pts}" fill="none" stroke="#2563eb" stroke-width="2"/>
      ${dots}${labels}${values}
      <text x="${pad}" y="14" font-size="11" fill="#6b7280">营业收入（亿元）</text>
    </svg>`;
}

/* ---------------- 渲染：三表 ---------------- */
function fmtMoney(v) {
  if (v == null) return '—';
  return (v / 1e8).toFixed(2);
}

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
    const yi = parseFloat(input.value);
    if (isNaN(yi) || yi < 0) { toast('请输入非负数字'); el.textContent = old; return; }
    try {
      await api(`/financials/${itemId}`, { method: 'PATCH', body: { value: yi * 1e8 } });
      toast('已保存，指标重新计算');
      await loadCompanyData();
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

/* ---------------- 渲染：解读 ---------------- */
function renderInsight(ins) {
  const box = $('insightBox');
  const badge = $('insightBadge');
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

/* ---------------- 动作：生成解读 / 导出简报 ---------------- */
async function generateInsight() {
  if (!state.current) return toast('请先选择公司');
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
        await selectCompany(state.companies.find(c => c.code === $('codeInput').value.trim())?.code || state.current.code);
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

/* 启动：已登录直接进入；带 ?demo=1 自动登录（演示用） */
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

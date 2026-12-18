# -*- coding: utf-8 -*-
"""FastAPI 应用：12 个业务接口 + 健康检查 + 静态前端。"""
import json
import time
import os
import pathlib
import uuid
from datetime import datetime

from fastapi import BackgroundTasks, Body, Depends, FastAPI, File, Form, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .auth import create_token, current_user
from .brief import build_brief
from .config import BRIEF_DIR, DEMO_PASSWORD, DEMO_USER, UPLOAD_DIR, TOKEN_TTL, REMEMBER_TTL
from .db import conn, hash_password, init_db, now
from .errors import ApiError
from .extract import extract_pdf
from .insight import build_insight
from .metrics import compute
from .valuation import build_valuation, build_thesis
from . import market
from .research import dupont, risk_flags

import urllib.request

_MONTHLY_CACHE = {}


def _monthly_prices(code: str):
    """腾讯证券月K线（前复权），返回 [{date, close, volume}, ...]，带 1 小时缓存。"""
    now_ts = time.time()
    cached = _MONTHLY_CACHE.get(code)
    if cached and now_ts - cached[0] < 3600:
        return cached[1]
    prefix = "sh" if code.startswith("6") else "sz"
    url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=%s%s,month,,,48,qfq"
           % (prefix, code))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    raw = urllib.request.urlopen(req, timeout=15).read().decode("utf-8", "ignore")
    data = json.loads(raw).get("data", {}).get(prefix + code, {})
    rows = data.get("qfqmonth") or data.get("month") or []
    out = []
    for r in rows:
        try:
            out.append({"date": r[0], "close": float(r[2]), "volume": float(r[5])})
        except (ValueError, IndexError):
            continue
    _MONTHLY_CACHE[code] = (now_ts, out)
    return out

app = FastAPI(title="FinResearch API", version="0.1.0")


@app.middleware("http")
async def no_store_headers(request, call_next):
    """HTML / JS / CSS 不缓存，避免刷新后拿到旧页面导致按钮失效。"""
    resp = await call_next(request)
    path = request.url.path
    if path in ("/", "/index.html") or path.endswith((".js", ".css")):
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
    return resp


# ---------------------------------------------------------------- 基础工具
def ok(data=None, message="ok"):
    return {"code": 0, "message": message, "data": data, "trace_id": uuid.uuid4().hex[:8]}


@app.exception_handler(ApiError)
def on_api_error(request, exc: ApiError):
    return JSONResponse(status_code=200, content={
        "code": exc.code, "message": exc.message, "data": None, "trace_id": uuid.uuid4().hex[:8]})


@app.exception_handler(RequestValidationError)
def on_validation_error(request, exc):
    return JSONResponse(status_code=200, content={
        "code": 1001, "message": "参数缺失或格式错误", "data": None, "trace_id": uuid.uuid4().hex[:8]})


def ensure_market_prices():
    """每天第一次访问时抓一次行情写入数据库；当天不再变动，除非盘中暴跌 ≥7%。"""
    today = market.today()
    now_ts = time.time()
    st = market._STATE
    if st["date"] == today and now_ts - st["last_check"] < 600:
        return
    c = conn()
    rows = [dict(r) for r in c.execute("SELECT code, price, price_date FROM companies")]
    if not rows:
        c.close()
        return
    quotes = {}
    try:
        quotes = market.fetch_quotes([r["code"] for r in rows])
    except Exception:
        quotes = {}
    if not quotes:
        c.close()
        return
    for r in rows:
        q = quotes.get(r["code"])
        if not q or not q.get("price"):
            continue
        if r["price_date"] != today:
            c.execute("UPDATE companies SET price=?, prev_close=?, price_date=? WHERE code=?",
                      (q["price"], q["prev_close"], today, r["code"]))
        elif r["price"] and q["price"] <= r["price"] * (1 - market.CRASH_DROP):
            # 迅速崩盘：立即刷新当日快照
            c.execute("UPDATE companies SET price=?, prev_close=?, price_date=? WHERE code=?",
                      (q["price"], q["prev_close"], today, r["code"]))
    c.commit()
    c.close()
    st.update({"date": today, "last_check": now_ts})


def ensure_wacc(company: dict) -> dict:
    """每天算一次 WACC（CAPM：无风险利率 + β × 风险溢价，按股/债权重加权）。"""
    today = market.today()
    if company.get("wacc") and company.get("wacc_date") == today:
        return company
    code = company["code"]
    period = latest_period(code)
    items = items_map(code, period) if period else {}
    det = market.wacc_detail(company, items)
    try:
        c = conn()
        c.execute("UPDATE companies SET wacc=?, wacc_date=?, beta=?, rf=? WHERE code=?",
                  (det["wacc"], today, det["beta"], det["rf"], code))
        c.commit()
        c.close()
    except Exception:
        pass
    company.update({"wacc": det["wacc"], "wacc_date": today, "beta": det["beta"], "rf": det["rf"]})
    return company


def ensure_company(code: str) -> dict:
    """上传时如果公司还不存在，自动建档（行业未分类），后续可由 PDF 内容补全名称。"""
    c = conn()
    row = c.execute("SELECT * FROM companies WHERE code = ?", (code,)).fetchone()
    if row:
        c.close()
        return dict(row)
    market = "SH" if code.startswith("6") else "SZ"
    c.execute("INSERT INTO companies(code, name, industry, market, listed_date, shares, price)"
              " VALUES (?,?,?,?,?,?,?)", (code, code, "未分类", market, "", None, None))
    c.commit()
    row = c.execute("SELECT * FROM companies WHERE code = ?", (code,)).fetchone()
    c.close()
    return dict(row)


def get_company(code: str) -> dict:
    c = conn()
    row = c.execute("SELECT * FROM companies WHERE code = ?", (code,)).fetchone()
    c.close()
    if not row:
        raise ApiError(3001, "公司不存在")
    company = dict(row)
    try:
        ensure_market_prices()
        c = conn()
        row = c.execute("SELECT * FROM companies WHERE code = ?", (code,)).fetchone()
        c.close()
        if row:
            company = dict(row)
        company = ensure_wacc(company)
    except Exception:
        pass
    return company


def period_key(p: str):
    """年度 '2024' 视为 Q0，季度 '2024Q2' 按 (年, 季) 排序。"""
    if "Q" in p:
        y, q = p.split("Q")
        return (int(y), int(q))
    return (int(p), 0)


def all_periods(code: str):
    c = conn()
    rows = c.execute("SELECT DISTINCT period FROM financial_items WHERE company_code = ?", (code,)).fetchall()
    c.close()
    return sorted([r["period"] for r in rows], key=period_key, reverse=True)


def periods_by_type(code: str, ptype: str = "annual", limit: int = 99):
    ps = all_periods(code)
    if ptype == "quarter":
        ps = [p for p in ps if "Q" in p]
    else:
        ps = [p for p in ps if "Q" not in p]
    return ps[:limit]


def latest_period(code: str):
    ps = periods_by_type(code, "annual", 1)
    return ps[0] if ps else None


def items_map(code: str, period: str) -> dict:
    c = conn()
    rows = c.execute(
        "SELECT item_code, value FROM financial_items WHERE company_code = ? AND period = ?", (code, period)).fetchall()
    c.close()
    return {r["item_code"]: r["value"] for r in rows}


def annual_basis(code: str, period: str):
    """季度估值统一用该年（或最近）年报数据，避免用单季利润估值。"""
    if "Q" not in period:
        return period
    year = period.split("Q")[0]
    ps = periods_by_type(code, "annual", 20)
    if year in ps:
        return year
    earlier = [p for p in ps if p <= year]
    return earlier[0] if earlier else (ps[0] if ps else period)


def revenue_cagr(code: str, basis: str, years: int = 3):
    """近 N 年营业收入复合增速，用于估值默认增长率。"""
    ps = periods_by_type(code, "annual", years + 1)
    if len(ps) < 2 or basis not in ps:
        return None
    first = ps[-1]
    r0 = items_map(code, first).get("revenue")
    r1 = items_map(code, basis).get("revenue")
    n = int(basis) - int(first)
    if not r0 or not r1 or n <= 0:
        return None
    try:
        return (r1 / r0) ** (1.0 / n) - 1
    except Exception:
        return None


def prev_period(code: str, period: str):
    """同年比较：季度找上一季，年度找上一年；跨年不比较（避免季度与年度混算）。"""
    ps = all_periods(code)
    if "Q" in period:
        y, q = period.split("Q")
        if int(q) == 1:
            return None
        cand = "%sQ%d" % (y, int(q) - 1)
        return cand if cand in ps else None
    cand = str(int(period) - 1)
    return cand if cand in ps else None


# ---------------------------------------------------------------- 启动
@app.on_event("startup")
def startup():
    init_db()


@app.get("/api/v1/health")
@app.get("/health")
def health():
    try:
        c = conn()
        c.execute("SELECT 1")
        c.close()
        return {"status": "ok", "version": "0.1.0",
                "time": datetime.now().strftime("%Y-%m-%dT%H:%M:%S+08:00"), "db": "ok"}
    except Exception as e:
        return JSONResponse(status_code=503, content={"status": "error", "db": str(e)})


# ---------------------------------------------------------------- 1. 登录
@app.post("/api/v1/auth/login")
def login(payload: dict = Body(...)):
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
    if not username or not password:
        raise ApiError(1001, "用户名和密码不能为空")
    c = conn()
    row = c.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    c.close()
    if not row or row["password_hash"] != hash_password(password):
        raise ApiError(2002, "账号或密码错误")
    remember = bool(payload.get("remember"))
    ttl = REMEMBER_TTL if remember else TOKEN_TTL
    return ok({
        "token": create_token(row["id"], ttl),
        "token_type": "Bearer",
        "expires_in": ttl,
        "remember": remember,
        "user": {"id": row["id"], "username": row["username"], "role": row["role"]},
    })




@app.post("/api/v1/auth/register")
def register(payload: dict = Body(...)):
    import re
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
    if not re.fullmatch(r"[A-Za-z0-9_\u4e00-\u9fa5]{2,20}", username):
        raise ApiError(1001, "用户名需为 2-20 位字母、数字、下划线或中文")
    if len(password) < 6:
        raise ApiError(1001, "密码至少 6 位")
    c = conn()
    if c.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        c.close()
        raise ApiError(1002, "用户名已被注册，换一个试试")
    uid = "u_" + uuid.uuid4().hex[:10]
    c.execute("INSERT INTO users(id, username, password_hash, role, created_at) VALUES (?,?,?,?,?)",
              (uid, username, hash_password(password), "researcher", now()))
    c.commit()
    row = c.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    c.close()
    remember = bool(payload.get("remember"))
    ttl = REMEMBER_TTL if remember else TOKEN_TTL
    return ok({
        "token": create_token(row["id"], ttl),
        "token_type": "Bearer",
        "expires_in": ttl,
        "remember": remember,
        "user": {"id": row["id"], "username": row["username"], "role": row["role"]},
    })


@app.get("/api/v1/auth/me")
def me(uid: str = Depends(current_user)):
    c = conn()
    row = c.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    c.close()
    if not row:
        raise ApiError(2001, "用户不存在或已失效")
    return ok({"id": row["id"], "username": row["username"], "role": row["role"]})



@app.post("/api/v1/auth/change-password")
def change_password(payload: dict = Body(...), uid: str = Depends(current_user)):
    old = payload.get("old_password") or ""
    new = payload.get("new_password") or ""
    if not old or not new:
        raise ApiError(1001, "请填写原密码和新密码")
    if len(new) < 6:
        raise ApiError(1001, "新密码至少 6 位")
    if old == new:
        raise ApiError(1001, "新密码不能与原密码相同")
    c = conn()
    row = c.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not row:
        c.close()
        raise ApiError(2001, "用户不存在")
    if row["password_hash"] != hash_password(old):
        c.close()
        raise ApiError(2002, "原密码不正确")
    c.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new), uid))
    c.commit()
    c.close()
    return ok({"changed": True})



@app.get("/api/v1/me/profile")
def my_profile(uid: str = Depends(current_user)):
    c = conn()
    user = c.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not user:
        c.close()
        raise ApiError(2001, "用户不存在")
    my_filings = [dict(r) for r in c.execute(
        "SELECT f.filing_id, f.company_code, f.period, f.file_name, f.status, f.created_at,"
        " COALESCE(c.name, f.company_code) AS company_name"
        " FROM filings f LEFT JOIN companies c ON c.code = f.company_code"
        " WHERE f.uploaded_by = ? ORDER BY f.created_at DESC LIMIT 30", (uid,))]
    upload_count = c.execute("SELECT COUNT(*) AS n FROM filings WHERE uploaded_by = ?", (uid,)).fetchone()["n"]
    stats = {
        "companies": c.execute("SELECT COUNT(*) AS n FROM companies").fetchone()["n"],
        "filings": c.execute("SELECT COUNT(*) AS n FROM filings").fetchone()["n"],
        "items": c.execute("SELECT COUNT(*) AS n FROM financial_items").fetchone()["n"],
        "briefs": c.execute("SELECT COUNT(*) AS n FROM briefs").fetchone()["n"],
    }
    c.close()
    return ok({
        "user": {
            "id": user["id"], "username": user["username"], "role": user["role"],
            "created_at": user["created_at"],
        },
        "upload_count": upload_count,
        "my_filings": my_filings,
        "stats": stats,
    })



# 推荐：行业龙头（基础）+ 社区精选（用户上传且通过质量校验）
RECOMMENDED = [
    ("600519", "白酒龙头，高 ROE 与强现金流"),
    ("300750", "动力电池龙头，成长性强"),
    ("000333", "家电龙头，估值相对稳健"),
    ("600276", "创新药龙头，研发驱动"),
    ("600887", "乳制品龙头，防御属性"),
]

CORE_ITEMS = ("revenue", "cost", "net_profit", "total_assets", "total_liabilities",
              "equity", "ocf", "cash", "receivables", "inventory")


def report_quality(code: str, period: str):
    """判断一份报告是否「有价值」：10 项科目齐全、金额合理、三表勾稽通过。"""
    it = items_map(code, period)
    have = sum(1 for k in CORE_ITEMS if it.get(k) is not None)
    if have < len(CORE_ITEMS):
        return False, "科目不全（%d/10）" % have
    rev = it.get("revenue") or 0
    assets = it.get("total_assets") or 0
    liab = it.get("total_liabilities") or 0
    eq = it.get("equity") or 0
    if rev <= 0 or assets <= 0:
        return False, "金额异常"
    if abs(assets - (liab + eq)) / assets > 0.1:
        return False, "三表勾稽偏差过大"
    return True, "10 项科目齐全，三表勾稽通过"


def _reco_metrics(company: dict, code: str, period: str):
    it = items_map(code, period)
    prev = items_map(code, prev_period(code, period)) if prev_period(code, period) else {}
    mv = {x["code"]: x["value"] for x in compute(it, prev)}
    shares = (company.get("shares") or 1) * 1e8
    eps = (it.get("net_profit") or 0) / shares
    price = company.get("price") or 0
    pe = price / eps if eps > 0 and price else None
    return {
        "price": price, "pe": round(pe, 1) if pe else None,
        "roe": mv.get("roe"), "net_margin": mv.get("net_margin"),
        "revenue_growth": mv.get("revenue_growth"),
    }


def _peer_comparison(code: str, period: str, company: dict):
    """把上传报告的公司与同行业公司比较（ROE、净利率、营收增速），决定是否推荐。"""
    basis = annual_basis(code, period)
    use_period = basis if items_map(code, basis) else period

    def metrics_for(cc, per):
        it = items_map(cc, per)
        if not it:
            return None
        prev = items_map(cc, prev_period(cc, per)) if prev_period(cc, per) else {}
        return {x["code"]: x["value"] for x in compute(it, prev)}

    self_m = metrics_for(code, use_period)
    if not self_m:
        return {"recommended": False, "score": 0.0, "peer_count": 0, "reason": "暂无指标数据", "pcts": {}}

    c = conn()
    peers = [dict(r) for r in c.execute(
        "SELECT code, name FROM companies WHERE industry=? AND code<>? ORDER BY code", (company.get("industry"), code))]
    c.close()
    peer_metrics = []
    for r in peers:
        per = use_period if items_map(r["code"], use_period) else latest_period(r["code"])
        if not per:
            continue
        m = metrics_for(r["code"], per)
        if m:
            peer_metrics.append((r, m))

    metrics = [("roe", "ROE"), ("net_margin", "净利率"), ("revenue_growth", "营收增速")]
    pcts, parts = {}, []
    for field, label in metrics:
        mv = self_m.get(field)
        if mv is None:
            continue
        vals = [mv]
        for _, pm in peer_metrics:
            if pm.get(field) is not None:
                vals.append(pm[field])
        if len(vals) < 2:
            continue
        pct = sum(1 for v in vals if v < mv) / (len(vals) - 1)
        pcts[label] = round(pct, 2)
        rank = 1 + sum(1 for v in vals if v > mv)
        parts.append("%s %s（%d/%d）" % (label, ("%.1f%%" % (mv * 100)) if field != "roe" and field != "net_margin" and field != "revenue_growth" else ("%.1f%%" % (mv * 100)), rank, len(vals)))

    score = sum(pcts.values()) / len(pcts) if pcts else 0.5
    recommended = score >= 0.5 if pcts else True
    reason = "同业对比：" + "、".join(parts) if parts else "同业样本不足，按数据完整性入选"
    return {"recommended": recommended, "score": round(score, 2),
            "peer_count": len(peer_metrics), "reason": reason, "pcts": pcts}


@app.get("/api/v1/me/recommendations")
def my_recommendations(uid: str = Depends(current_user)):
    """所有用户都返回推荐：基础龙头 + 用户上传的社区精选（其他用户也能看到）。"""
    ensure_market_prices()
    c = conn()
    upload_count = c.execute("SELECT COUNT(*) AS n FROM filings WHERE uploaded_by = ?", (uid,)).fetchone()["n"]
    uploaded = [dict(r) for r in c.execute(
        "SELECT f.company_code, f.period, f.created_at, COALESCE(c.name, f.company_code) AS company_name,"
        " COALESCE(c.industry, '') AS industry, COALESCE(u.username, '用户') AS uploader"
        " FROM filings f LEFT JOIN companies c ON c.code = f.company_code"
        " LEFT JOIN users u ON u.id = f.uploaded_by"
        " WHERE f.uploaded_by IS NOT NULL AND f.status = 'success'"
        " ORDER BY f.created_at DESC LIMIT 60")]
    c.close()

    items = []
    for code, reason in RECOMMENDED:
        try:
            company = get_company(code)
        except ApiError:
            continue
        period = latest_period(code)
        if not period:
            continue
        row = {"code": company["code"], "name": company["name"], "industry": company["industry"],
               "period": period, "reason": reason, **(_reco_metrics(company, code, period))}
        items.append(row)

    community, seen = [], set()
    for f in uploaded:
        if f["company_code"] in seen:
            continue
        passed, why = report_quality(f["company_code"], f["period"])
        if not passed:
            continue
        try:
            company = get_company(f["company_code"])
        except ApiError:
            continue
        cmp = _peer_comparison(f["company_code"], f["period"], company)
        if not cmp["recommended"]:
            continue
        seen.add(f["company_code"])
        community.append({
            "code": company["code"], "name": company["name"], "industry": company["industry"],
            "period": f["period"], "uploader": f["uploader"], "created_at": f["created_at"],
            "reason": cmp["reason"], "peer_score": cmp["score"], "peer_count": cmp["peer_count"],
            **(_reco_metrics(company, company["code"], f["period"])),
        })
        if len(community) >= 5:
            break

    return ok({"is_new": upload_count == 0, "upload_count": upload_count,
               "items": items, "community": community})




@app.get("/api/v1/companies/{code}/monthly")
def monthly_prices(code: str, period: str = "", uid: str = Depends(current_user)):
    """某个季度内按月展示的行情（收盘价，来自腾讯月K）。period 形如 2026Q3。"""
    get_company(code)
    if not period:
        raise ApiError(1001, "period 需为季度（如 2026Q3）或年份（如 2025）")
    try:
        rows = _monthly_prices(code)
    except Exception:
        raise ApiError(5003, "行情数据获取失败，请稍后重试")
    if "Q" in period:
        year, q = period.split("Q")
        start = (int(q) - 1) * 3 + 1
        prefixes = ["%s-%02d" % (year, start + i) for i in range(3)]
        mode = "quarter"
    else:
        year = period[:4]
        if not year.isdigit():
            raise ApiError(1001, "period 格式不正确，应为 2026Q3 或 2025")
        prefixes = ["%s-%02d" % (year, m) for m in range(1, 13)]
        mode = "year"

    def prev_month(pfx):
        y, m = int(pfx[:4]), int(pfx[5:7])
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        return "%04d-%02d" % (y, m)

    points = []
    for pfx in prefixes:
        hit = next((r for r in rows if r["date"][:7] == pfx), None)
        if not hit:
            continue
        prev = next((r for r in rows if r["date"][:7] == prev_month(pfx)), None)
        mom = round(hit["close"] / prev["close"] - 1, 4) if prev and prev["close"] else None
        points.append({"month": pfx, "label": "%d月" % int(pfx[5:7]),
                       "close": round(hit["close"], 2), "date": hit["date"],
                       "mom": mom, "prev_close": round(prev["close"], 2) if prev else None})
    if not points:
        raise ApiError(5004, "该季度暂无行情数据（最多可查最近 48 个月）")
    return ok({"period": period, "mode": mode, "code": code, "points": points,
               "source": "腾讯证券月K（前复权）"})



@app.post("/api/v1/companies/{code}/chat")
def chat_api(code: str, payload: dict = Body(...), uid: str = Depends(current_user)):
    """AI 投研助手：针对当前报告期数据与解读回答用户提问。"""
    from .chat import chat_answer
    company = get_company(code)
    period = payload.get("period") or latest_period(code)
    question = (payload.get("question") or "").strip()
    if not question:
        raise ApiError(1001, "请输入问题")
    if len(question) > 300:
        question = question[:300]
    history = payload.get("history") or []

    items = items_map(code, period)
    if not items:
        raise ApiError(3003, "当前报告期还没有数据，请先上传或选择年报")
    prev = items_map(code, prev_period(code, period)) if prev_period(code, period) else {}
    met = compute(items, prev)

    basis = annual_basis(code, period)
    b_items = items_map(code, basis) or items
    b_prev = items_map(code, prev_period(code, basis)) if prev_period(code, basis) else {}
    b_met = compute(b_items, b_prev)
    growth = revenue_cagr(code, basis)
    if growth is None:
        rg = next((x["value"] for x in b_met if x["code"] == "revenue_growth"), None)
        growth = rg if rg is not None else 0.10
    growth = max(-0.05, min(growth, 0.40))
    det = market.wacc_detail(company, b_items)
    val = build_valuation(b_items, company.get("shares") or 1, company.get("price") or 0,
                          wacc=max(0.03, min(det["wacc"], 0.20)), growth=growth)

    c = conn()
    trow = c.execute("SELECT * FROM theses WHERE company_code=? AND period=?", (code, period)).fetchone()
    irow = c.execute("SELECT * FROM insights WHERE company_code=? AND period=?", (code, period)).fetchone()
    qrows = c.execute("SELECT page, text FROM quotes WHERE company_code=? AND period=? ORDER BY page LIMIT 10",
                      (code, period)).fetchall()
    c.close()

    thesis = None
    if trow:
        thesis = {"rating": trow["rating"], "target": trow["target"], "upside": trow["upside"],
                  "logic": json.loads(trow["logic"] or "[]"), "risks": json.loads(trow["risks"] or "[]"),
                  "summary": trow["summary"]}
    sections = []
    if irow and irow["status"] == "success":
        sections = json.loads(irow["sections"] or "{}").get("sections", [])
    quotes = [{"page": q["page"], "quote": q["text"]} for q in qrows]

    data = chat_answer(company, period, question, items, met, val, thesis, sections, quotes, history)
    return ok({"answer": data["answer"], "citations": data.get("citations", []),
               "sources": data.get("sources", []),
               "model": data["model"], "period": period})




# ---------------------------------------------------------------- 自选股
@app.get("/api/v1/me/watchlist")
def get_watchlist(uid: str = Depends(current_user)):
    ensure_market_prices()
    c = conn()
    rows = c.execute(
        "SELECT w.company_code AS code, w.created_at, COALESCE(c.name, w.company_code) AS name,"
        " COALESCE(c.industry, '') AS industry, c.price"
        " FROM watchlist w LEFT JOIN companies c ON c.code = w.company_code"
        " WHERE w.user_id = ? ORDER BY w.created_at DESC", (uid,)).fetchall()
    c.close()
    return ok({"items": [dict(r) for r in rows]})


@app.post("/api/v1/me/watchlist")
def add_watchlist(payload: dict = Body(...), uid: str = Depends(current_user)):
    code = (payload.get("code") or "").strip()
    if not code:
        raise ApiError(1001, "缺少公司代码")
    get_company(code)
    c = conn()
    c.execute("INSERT OR IGNORE INTO watchlist(user_id, company_code, created_at) VALUES (?,?,?)",
              (uid, code, now()))
    c.commit()
    c.close()
    return ok({"code": code, "in_watchlist": True})


@app.delete("/api/v1/me/watchlist/{code}")
def remove_watchlist(code: str, uid: str = Depends(current_user)):
    c = conn()
    c.execute("DELETE FROM watchlist WHERE user_id=? AND company_code=?", (uid, code))
    c.commit()
    c.close()
    return ok({"code": code, "in_watchlist": False})


# ---------------------------------------------------------------- 杜邦分析与风险信号
@app.get("/api/v1/companies/{code}/analysis")
def company_analysis(code: str, period: str = "", uid: str = Depends(current_user)):
    get_company(code)
    period = period or latest_period(code)
    if not period:
        raise ApiError(3003, "数据未就绪")
    items = items_map(code, period)
    if not items:
        raise ApiError(3003, "数据未就绪")
    prev = items_map(code, prev_period(code, period)) if prev_period(code, period) else {}
    return ok({"period": period, "dupont": dupont(items, prev), "risks": risk_flags(items)})




_UNIVERSE_CACHE = {"ts": 0, "data": []}


def _build_universe():
    """汇总全部公司最新年报的关键指标、估值与评级（5 分钟缓存）。"""
    now_ts = time.time()
    if _UNIVERSE_CACHE["data"] and now_ts - _UNIVERSE_CACHE["ts"] < 300:
        return _UNIVERSE_CACHE["data"]
    ensure_market_prices()
    c = conn()
    comps = [dict(r) for r in c.execute(
        "SELECT * FROM companies ORDER BY (code='600519') DESC, code")]
    c.close()
    out = []
    for company in comps:
        code = company["code"]
        period = latest_period(code)
        if not period:
            continue
        items = items_map(code, period)
        if not items:
            continue
        prev = items_map(code, prev_period(code, period)) if prev_period(code, period) else {}
        met = {x["code"]: x["value"] for x in compute(items, prev)}
        try:
            company = ensure_wacc(company)
        except Exception:
            pass
        det = market.wacc_detail(company, items)
        growth = revenue_cagr(code, period)
        if growth is None:
            growth = met.get("revenue_growth") if met.get("revenue_growth") is not None else 0.10
        growth = max(-0.05, min(growth, 0.40))
        val = build_valuation(items, company.get("shares") or 1, company.get("price") or 0,
                              wacc=max(0.03, min(det["wacc"], 0.20)), growth=growth)
        shares = (company.get("shares") or 1) * 1e8
        eps = (items.get("net_profit") or 0) / shares
        price = company.get("price") or 0
        pe = price / eps if eps > 0 and price else None

        c = conn()
        trow = c.execute("SELECT * FROM theses WHERE company_code=? AND period=?", (code, period)).fetchone()
        c.close()
        rating, target, upside, logic, risks = val.get("rating"), val.get("target"), val.get("upside"), [], []
        if trow:
            rating = trow["rating"] or rating
            target = trow["target"] if trow["target"] is not None else target
            upside = trow["upside"] if trow["upside"] is not None else upside
            try:
                logic = json.loads(trow["logic"] or "[]")
                risks = json.loads(trow["risks"] or "[]")
            except Exception:
                pass

        out.append({
            "code": code, "name": company["name"], "industry": company.get("industry") or "—",
            "period": period, "price": price, "pe": round(pe, 1) if pe else None,
            "roe": met.get("roe"), "net_margin": met.get("net_margin"),
            "revenue_growth": met.get("revenue_growth"), "debt_ratio": met.get("debt_ratio"),
            "ocf_to_profit": met.get("ocf_to_profit"), "rating": rating, "target": target,
            "upside": upside, "logic": logic, "risks": risks,
        })
    _UNIVERSE_CACHE.update({"ts": now_ts, "data": out})
    return out


@app.post("/api/v1/ai/chat")
def global_ai_chat(payload: dict = Body(...), uid: str = Depends(current_user)):
    """全局 AI 投研顾问：掌握全部公司的数据，按用户需求筛选 / 对比 / 给建议。"""
    from .ai_global import global_answer
    question = (payload.get("question") or "").strip()
    if not question:
        raise ApiError(1001, "请输入问题")
    if len(question) > 300:
        question = question[:300]
    history = payload.get("history") or []
    universe = _build_universe()
    c = conn()
    watch = [r["company_code"] for r in c.execute(
        "SELECT company_code FROM watchlist WHERE user_id=?", (uid,))]
    c.close()
    res = global_answer(question, universe, watch, history)
    name_map = {u["code"]: u["name"] for u in universe}
    sources = [{"code": code, "name": name_map.get(code, code)} for code in res.get("sources", [])]
    return ok({"answer": res["answer"], "sources": sources,
               "knowledge": res.get("knowledge", []), "model": res.get("model", "rule-engine-v1")})


# ---------------------------------------------------------------- 2. 公司列表
@app.get("/api/v1/companies")
def list_companies(keyword: str = "", page: int = 1, size: int = 20, uid: str = Depends(current_user)):
    try:
        ensure_market_prices()
    except Exception:
        pass
    size = max(1, min(size, 100))
    page = max(1, page)
    c = conn()
    where, args = "", []
    if keyword:
        where = "WHERE code LIKE ? OR name LIKE ?"
        args = ["%" + keyword + "%", "%" + keyword + "%"]
    total = c.execute("SELECT COUNT(*) AS n FROM companies " + where, args).fetchone()["n"]
    rows = c.execute("SELECT * FROM companies " + where + " ORDER BY (code='600519') DESC, code LIMIT ? OFFSET ?",
                     args + [size, (page - 1) * size]).fetchall()
    c.close()
    return ok({"items": [dict(r) for r in rows], "page": page, "size": size, "total": total})


_SEARCH_SNAP = {}


def _search_metric_rows(companies):
    """给搜索用的轻量财务快照：ROE / 净利率 / 毛利率 / 负债率 / 增速 / 现金流 / PE。"""
    out = []
    for comp in companies:
        code = comp["code"]
        period = latest_period(code)
        if not period:
            continue
        items = items_map(code, period)
        if not items:
            continue
        prev = items_map(code, prev_period(code, period)) if prev_period(code, period) else {}
        met = {x["code"]: x["value"] for x in compute(items, prev)}
        shares = (comp.get("shares") or 0) * 1e8
        npf = items.get("net_profit")
        price = comp.get("price")
        pe = None
        if shares and npf and npf > 0 and price:
            pe = round(price / (npf / shares), 1)
        out.append({
            "code": code, "name": comp["name"], "industry": comp.get("industry") or "",
            "roe": met.get("roe"), "net_margin": met.get("net_margin"), "gross_margin": met.get("gross_margin"),
            "revenue_growth": met.get("revenue_growth"), "debt_ratio": met.get("debt_ratio"),
            "ocf_to_profit": met.get("ocf_to_profit"), "pe": pe,
        })
    return out


@app.get("/api/v1/companies/search")
def search_companies_api(q: str = "", uid: str = Depends(current_user)):
    """智能公司搜索：名称 / 代码 / 拼音（同音、错别字）/ 业务标签 / 财务指标。"""
    from .search import search_companies as do_search
    c = conn()
    rows = [dict(r) for r in c.execute(
        "SELECT * FROM companies ORDER BY (code='600519') DESC, code")]
    c.close()
    from .search import looks_like_metric_query
    try:
        if looks_like_metric_query(q):
            snap = _SEARCH_SNAP
            now_ts = time.time()
            if snap.get("data") and now_ts - snap.get("ts", 0) < 300:
                universe = snap["data"]
            else:
                universe = _search_metric_rows(rows)
                snap["ts"] = now_ts
                snap["data"] = universe
        else:
            universe = []
    except Exception:
        universe = []
    items = do_search(q, rows, universe)
    return ok({"query": q, "items": items, "total": len(items)})


@app.get("/api/v1/companies/{code}/periods")
def company_periods(code: str, uid: str = Depends(current_user)):
    get_company(code)
    annual = periods_by_type(code, "annual", 10)
    quarterly = periods_by_type(code, "quarter", 12)
    return ok({"annual": annual, "quarterly": quarterly, "latest_annual": latest_period(code)})


# ---------------------------------------------------------------- 3. 上传年报
def process_filing(filing_id: str, path: str, code: str, period: str):
    c = conn()
    try:
        c.execute("UPDATE filings SET status='running', progress=20, stage='parse' WHERE filing_id=?", (filing_id,))
        c.commit()
        result = extract_pdf(path)
        c.execute("UPDATE filings SET progress=60, stage='extract', pages=? WHERE filing_id=?",
                  (result["pages"], filing_id))
        c.commit()

        c.execute("DELETE FROM financial_items WHERE filing_id=?", (filing_id,))
        for item in result["items"]:
            c.execute(
                "INSERT INTO financial_items(item_id, filing_id, company_code, period, statement, item_code, name,"
                " value, unit, page, confidence, source, editable) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uuid.uuid4().hex[:12], filing_id, code, period, item["statement"], item["item_code"],
                 item["name"], item["value"], "元", item["page"], item["confidence"], "rule", 1))

        # 如果公司名还是代码，尝试从 PDF 里找"公司简称/证券简称"补全
        try:
            new_name = None
            for s_ in result.get("sentences", []):
                m_ = re.search(r"(?:公司简称|证券简称)[：:]\s*([\u4e00-\u9fa5A-Za-z0-9]{2,12})", s_.get("quote", ""))
                if m_:
                    new_name = m_.group(1)
                    break
            if new_name:
                c.execute("UPDATE companies SET name=? WHERE code=? AND name=?", (new_name, code, code))
        except Exception:
            pass

        c.execute("DELETE FROM quotes WHERE company_code=? AND period=?", (code, period))
        for s in result["sentences"]:
            c.execute("INSERT INTO quotes(company_code, period, page, text) VALUES (?,?,?,?)",
                      (code, period, s["page"], s["quote"]))

        c.execute("UPDATE filings SET status='success', progress=100, stage='done', error=NULL WHERE filing_id=?",
                  (filing_id,))
        c.commit()
    except ApiError as e:
        c.execute("UPDATE filings SET status='failed', error=?, stage='failed' WHERE filing_id=?", (e.message, filing_id))
        c.commit()
    except Exception as e:  # 兜底，避免任务线程静默失败
        c.execute("UPDATE filings SET status='failed', error=?, stage='failed' WHERE filing_id=?", (str(e), filing_id))
        c.commit()
    finally:
        c.close()


@app.post("/api/v1/filings")
async def upload_filing(background: BackgroundTasks, file: UploadFile = File(...),
                        company_code: str = Form(...), period: str = Form(...),
                        uid: str = Depends(current_user)):
    ensure_company(company_code)
    if not file.filename.lower().endswith(".pdf"):
        raise ApiError(1003, "文件类型不支持，仅支持 PDF")
    raw = await file.read()
    if len(raw) > 50 * 1024 * 1024:
        raise ApiError(1002, "文件超过 50MB，请压缩后再上传")

    c = conn()
    exists = c.execute("SELECT * FROM filings WHERE company_code=? AND period=? AND status='success'",
                       (company_code, period)).fetchone()
    if exists:
        c.close()
        return ok({"filing_id": exists["filing_id"], "status": "success", "duplicate": True},
                  "该报告期已存在，已返回已有记录")

    filing_id = "f_%s_%s_%s" % (period, company_code, uuid.uuid4().hex[:6])
    safe_name = "%s_%s.pdf" % (company_code, period)
    path = UPLOAD_DIR / safe_name
    path.write_bytes(raw)

    c.execute("INSERT INTO filings(filing_id, company_code, period, file_name, file_path, pages, status, progress,"
              " stage, error, created_at, uploaded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              (filing_id, company_code, period, file.filename, str(path), 0, "pending", 0, "upload", None, now(), uid))
    c.commit()
    c.close()

    background.add_task(process_filing, filing_id, str(path), company_code, period)
    return ok({"filing_id": filing_id, "status": "pending", "duplicate": False})


# ---------------------------------------------------------------- 4. 解析进度
@app.get("/api/v1/filings")
def list_filings(scope: str = "all", page: int = 1, size: int = 100, uid: str = Depends(current_user)):
    """共享报告库：所有用户上传的公司财报都在这一个库里。scope=all 全部 / mine 我上传的。"""
    size = max(1, min(size, 200))
    page = max(1, page)
    where, args = "", []
    if scope == "mine":
        where = "WHERE f.uploaded_by = ?"
        args = [uid]
    c = conn()
    rows = c.execute(
        "SELECT f.filing_id, f.company_code, f.period, f.file_name, f.status, f.created_at,"
        " f.uploaded_by, COALESCE(c.name, f.company_code) AS company_name,"
        " COALESCE(u.username, '系统预置') AS uploader,"
        " (SELECT COUNT(*) FROM financial_items i WHERE i.filing_id = f.filing_id) AS items"
        " FROM filings f"
        " LEFT JOIN companies c ON c.code = f.company_code"
        " LEFT JOIN users u ON u.id = f.uploaded_by"
        " " + where + " ORDER BY f.created_at DESC, f.filing_id DESC LIMIT ? OFFSET ?",
        args + [size, (page - 1) * size]).fetchall()
    total = c.execute("SELECT COUNT(*) AS n FROM filings f " + where, args).fetchone()["n"]
    c.close()
    items = []
    for r in rows:
        it = dict(r)
        it["mine"] = it.pop("uploaded_by") == uid
        items.append(it)
    return ok({"total": total, "page": page, "size": size, "items": items})


@app.get("/api/v1/filings/{filing_id}")
def filing_status(filing_id: str, uid: str = Depends(current_user)):
    c = conn()
    row = c.execute("SELECT * FROM filings WHERE filing_id=?", (filing_id,)).fetchone()
    count = c.execute("SELECT COUNT(*) AS n FROM financial_items WHERE filing_id=?", (filing_id,)).fetchone()["n"]
    c.close()
    if not row:
        raise ApiError(3001, "文件不存在")
    return ok({
        "filing_id": row["filing_id"], "status": row["status"], "progress": row["progress"],
        "stage": row["stage"], "items_count": count, "error": row["error"],
    })


# ---------------------------------------------------------------- 5. 三表科目
@app.get("/api/v1/companies/{code}/financials")
def financials(code: str, period: str = "", uid: str = Depends(current_user)):
    company = get_company(code)
    period = period or latest_period(code)
    if not period:
        raise ApiError(3003, "该公司还没有解析结果")
    c = conn()
    rows = c.execute(
        "SELECT * FROM financial_items WHERE company_code=? AND period=? ORDER BY statement, item_code",
        (code, period)).fetchall()
    filing = c.execute("SELECT filing_id, status FROM filings WHERE company_code=? AND period=? ORDER BY created_at DESC LIMIT 1",
                       (code, period)).fetchone()
    c.close()
    if not rows:
        raise ApiError(3003, "数据未就绪，请先上传并解析年报")

    groups = {}
    for r in rows:
        groups.setdefault(r["statement"], []).append({
            "item_id": r["item_id"], "item_code": r["item_code"], "name": r["name"],
            "value": r["value"], "unit": r["unit"], "page": r["page"],
            "confidence": r["confidence"], "source": r["source"], "editable": bool(r["editable"]),
        })
    order = [("income", "利润表"), ("balance", "资产负债表"), ("cashflow", "现金流量表")]
    statements = [{"statement": k, "title": title, "items": groups[k]} for k, title in order if k in groups]

    return ok({
        "company": {"code": company["code"], "name": company["name"], "industry": company["industry"]},
        "period": period,
        "filing_id": filing["filing_id"] if filing else None,
        "statements": statements,
    })


# ---------------------------------------------------------------- 6. 校对科目
@app.patch("/api/v1/financials/{item_id}")
def patch_item(item_id: str, payload: dict = Body(...), uid: str = Depends(current_user)):
    value = payload.get("value")
    if not isinstance(value, (int, float)) or value < 0:
        raise ApiError(1001, "金额必须是大于等于 0 的数字")
    c = conn()
    row = c.execute("SELECT * FROM financial_items WHERE item_id=?", (item_id,)).fetchone()
    if not row:
        c.close()
        raise ApiError(3001, "科目不存在")
    c.execute("UPDATE financial_items SET value=?, source='manual' WHERE item_id=?", (float(value), item_id))
    c.commit()
    c.close()
    return ok({"item_id": item_id, "item_code": row["item_code"], "value": float(value),
               "source": "manual", "metrics_stale": True})


# ---------------------------------------------------------------- 7. 指标
@app.get("/api/v1/companies/{code}/metrics")
def metrics(code: str, period: str = "", years: int = 4, uid: str = Depends(current_user)):
    get_company(code)
    period = period or latest_period(code)
    if not period:
        raise ApiError(3003, "数据未就绪，请先上传并解析年报")
    cur = items_map(code, period)
    if not cur:
        raise ApiError(3003, "数据未就绪，请先上传并解析年报")
    prev = items_map(code, prev_period(code, period)) if prev_period(code, period) else {}

    ptype = "quarter" if "Q" in period else "annual"
    limit = 8 if ptype == "quarter" else max(1, min(years, 5))
    series = []
    for p in periods_by_type(code, ptype, limit)[::-1]:
        it = items_map(code, p)
        mv = {m["code"]: m["value"] for m in compute(it, {})}
        series.append({
            "period": p, "revenue": it.get("revenue"), "cost": it.get("cost"),
            "net_profit": it.get("net_profit"), "roe": mv.get("roe"),
            "net_margin": mv.get("net_margin"), "gross_margin": mv.get("gross_margin"),
            "debt_ratio": mv.get("debt_ratio"), "ocf_to_profit": mv.get("ocf_to_profit"),
            "total_assets": it.get("total_assets"), "total_liabilities": it.get("total_liabilities"),
            "equity": it.get("equity"), "ocf": it.get("ocf"),
        })

    return ok({"company_code": code, "period": period, "metrics": compute(cur, prev), "series": series})


# ---------------------------------------------------------------- 8. 生成解读
@app.post("/api/v1/companies/{code}/insights")
def create_insight(code: str, payload: dict = Body(...), uid: str = Depends(current_user)):
    company = get_company(code)
    period = payload.get("period") or latest_period(code)
    force = bool(payload.get("force"))
    if not period:
        raise ApiError(3003, "数据未就绪，请先上传并解析年报")

    items = items_map(code, period)
    if not items:
        raise ApiError(3003, "指标未就绪，请先完成解析")
    prev = items_map(code, prev_period(code, period)) if prev_period(code, period) else {}
    metric_list = compute(items, prev)

    c = conn()
    row = c.execute("SELECT * FROM insights WHERE company_code=? AND period=?", (code, period)).fetchone()
    if row and not force and row["status"] == "success":
        c.close()
        return ok({"insight_id": row["insight_id"], "status": "success", "cached": True})

    quotes = [dict(q) for q in c.execute(
        "SELECT page, text FROM quotes WHERE company_code=? AND period=? ORDER BY page LIMIT 8",
        (code, period)).fetchall()]
    quotes = [{"page": q["page"], "quote": q["text"]} for q in quotes]

    company_ctx = dict(company)
    company_ctx["_revenue"] = items.get("revenue")
    sections, model = build_insight(company_ctx, period, metric_list, quotes)

    insight_id = "in_%s_%s" % (period, code)
    payload_json = json.dumps({"sections": sections}, ensure_ascii=False)
    if row:
        c.execute("UPDATE insights SET status='success', model=?, generated_at=?, sections=? WHERE insight_id=?",
                  (model, now(), payload_json, insight_id))
    else:
        c.execute("INSERT INTO insights(insight_id, company_code, period, status, model, generated_at, sections)"
                  " VALUES (?,?,?,?,?,?,?)",
                  (insight_id, code, period, "success", model, now(), payload_json))
    c.commit()
    c.close()
    return ok({"insight_id": insight_id, "status": "success", "model": model})


# ---------------------------------------------------------------- 9. 获取解读
@app.get("/api/v1/companies/{code}/insights/{period}")
def get_insight(code: str, period: str, uid: str = Depends(current_user)):
    c = conn()
    row = c.execute("SELECT * FROM insights WHERE company_code=? AND period=?", (code, period)).fetchone()
    c.close()
    if not row:
        raise ApiError(3001, "该报告期还没有生成解读")
    data = json.loads(row["sections"] or "{}")
    return ok({
        "insight_id": row["insight_id"], "status": row["status"], "model": row["model"],
        "generated_at": row["generated_at"], "sections": data.get("sections", []),
    })


# ---------------------------------------------------------------- 10. 生成简报
@app.post("/api/v1/companies/{code}/briefs")
def create_brief(code: str, payload: dict = Body(...), uid: str = Depends(current_user)):
    company = get_company(code)
    period = payload.get("period") or latest_period(code)
    if not period:
        raise ApiError(3003, "数据未就绪")

    c = conn()
    row = c.execute("SELECT * FROM insights WHERE company_code=? AND period=?", (code, period)).fetchone()
    sections = json.loads(row["sections"])["sections"] if (row and row["status"] == "success") else []

    items = items_map(code, period)
    prev = items_map(code, prev_period(code, period)) if prev_period(code, period) else {}
    metric_list = compute(items, prev)

    brief_id = "b_%s_%s" % (period, code)
    path = str(BRIEF_DIR / (brief_id + ".pdf"))
    basis = annual_basis(code, period)
    basis_items = items_map(code, basis) or items
    basis_prev = items_map(code, prev_period(code, basis)) if prev_period(code, basis) else {}
    basis_met = compute(basis_items, basis_prev)
    growth = revenue_cagr(code, basis)
    if growth is None:
        rg = next((mv["value"] for mv in basis_met if mv["code"] == "revenue_growth"), None)
        growth = rg if rg is not None else 0.10
    growth = max(-0.05, min(growth, 0.40))
    val = build_valuation(basis_items, company.get("shares") or 1, company.get("price") or 0,
                          wacc=company.get("wacc") or 0.09, growth=growth)
    thesis = build_thesis(company["name"], period, val, basis_met, basis_items)
    try:
        build_brief(path, company, period, metric_list, sections, items.get("revenue"), val, thesis, basis=basis)
    except Exception as e:
        c.close()
        raise ApiError(5001, "简报生成失败：%s" % e)

    existing = c.execute("SELECT * FROM briefs WHERE brief_id=?", (brief_id,)).fetchone()
    if existing:
        c.execute("UPDATE briefs SET status='success', progress=100, file_path=?, generated_at=? WHERE brief_id=?",
                  (path, now(), brief_id))
    else:
        c.execute("INSERT INTO briefs(brief_id, company_code, period, status, progress, file_path, generated_at)"
                  " VALUES (?,?,?,?,?,?,?)", (brief_id, code, period, "success", 100, path, now()))
    c.commit()
    c.close()
    return ok({"brief_id": brief_id, "status": "success"})


# ---------------------------------------------------------------- 11. 简报状态
@app.get("/api/v1/briefs/{brief_id}")
def brief_status(brief_id: str, uid: str = Depends(current_user)):
    c = conn()
    row = c.execute("SELECT * FROM briefs WHERE brief_id=?", (brief_id,)).fetchone()
    c.close()
    if not row:
        raise ApiError(3001, "简报不存在")
    return ok({
        "brief_id": row["brief_id"], "status": row["status"], "progress": row["progress"],
        "download_url": "/api/v1/briefs/%s/file" % brief_id, "generated_at": row["generated_at"],
    })


# ---------------------------------------------------------------- 12. 下载简报
@app.get("/api/v1/briefs/{brief_id}/file")
def brief_file(brief_id: str, uid: str = Depends(current_user)):
    c = conn()
    row = c.execute("SELECT * FROM briefs WHERE brief_id=?", (brief_id,)).fetchone()
    c.close()
    if not row:
        raise ApiError(3001, "简报不存在")
    if row["status"] != "success" or not row["file_path"] or not os.path.exists(row["file_path"]):
        raise ApiError(3004, "简报尚未生成完成")
    filename = "%s_%s_简报.pdf" % (row["company_code"], row["period"])
    return FileResponse(row["file_path"], media_type="application/pdf", filename=filename)



# ---------------------------------------------------------------- 估值
@app.get("/api/v1/companies/{code}/valuation")
def valuation_api(code: str, period: str = "", wacc: float = 0.09, growth: float = None,
                  uid: str = Depends(current_user)):
    company = get_company(code)
    period = period or latest_period(code)
    if not period:
        raise ApiError(3003, "数据未就绪，请先上传并解析年报")
    basis = annual_basis(code, period)
    items = items_map(code, basis)
    if not items:
        raise ApiError(3003, "数据未就绪")

    prev = items_map(code, prev_period(code, basis)) if prev_period(code, basis) else {}
    growth = revenue_cagr(code, basis)
    if growth is None:
        met0 = compute(items, prev)
        rg = next((mv["value"] for mv in met0 if mv["code"] == "revenue_growth"), None)
        growth = rg if rg is not None else 0.10
    growth = max(-0.05, min(growth, 0.40))

    det = market.wacc_detail(company, items)
    val = build_valuation(items, company.get("shares") or 1, company.get("price") or 0,
                          wacc=max(0.03, min(det["wacc"], 0.20)), growth=growth)
    val["period"] = period
    val["basis"] = basis
    val["market"] = {
        "price_date": company.get("price_date"),
        "prev_close": company.get("prev_close"),
        "wacc": round(det["wacc"], 4), "beta": det["beta"], "rf": det["rf"],
        "ke": round(det["ke"], 4), "erp": det["erp"], "kd": det["kd"], "tax": det["tax"],
        "w_equity": round(det["w_equity"], 4), "w_debt": round(det["w_debt"], 4),
        "crash_drop": market.CRASH_DROP,
    }
    val["growth_source"] = "近 3 年营收复合增速（CAGR）"
    val["company"] = {"code": company["code"], "name": company["name"], "industry": company["industry"]}
    return ok(val)


@app.post("/api/v1/companies/{code}/price")
def update_price(code: str, payload: dict = Body(...), uid: str = Depends(current_user)):
    price = payload.get("price")
    if not isinstance(price, (int, float)) or price <= 0:
        raise ApiError(1001, "现价必须是大于 0 的数字")
    c = conn()
    c.execute("UPDATE companies SET price=? WHERE code=?", (float(price), code))
    c.commit()
    c.close()
    return ok({"code": code, "price": float(price)})


# ---------------------------------------------------------------- 同业对比
@app.get("/api/v1/companies/{code}/peers")
def peers(code: str, period: str = "", uid: str = Depends(current_user)):
    company = get_company(code)
    ensure_market_prices()
    period = period or latest_period(code)
    c = conn()
    rows = [dict(r) for r in c.execute(
        "SELECT * FROM companies WHERE industry=? ORDER BY code", (company["industry"],))]
    c.close()
    if not rows:
        rows = [company]

    out = []
    for r in rows[:8]:
        b = annual_basis(r["code"], period)
        it = items_map(r["code"], b)
        if not it:
            b = latest_period(r["code"])
            it = items_map(r["code"], b) if b else {}
        if not it:
            continue
        prev = items_map(r["code"], prev_period(r["code"], b)) if prev_period(r["code"], b) else {}
        mv = {m["code"]: m["value"] for m in compute(it, prev)}
        eps = (it.get("net_profit") or 0) / ((r.get("shares") or 1) * 1e8)
        pe = (r.get("price") or 0) / eps if eps else None
        out.append({
            "code": r["code"], "name": r["name"], "is_self": r["code"] == code, "basis": b,
            "revenue_growth": mv.get("revenue_growth"),
            "net_margin": mv.get("net_margin"),
            "roe": mv.get("roe"),
            "debt_ratio": mv.get("debt_ratio"),
            "pe": round(pe, 1) if pe else None,
            "price": r.get("price"),
        })
    return ok({"period": period, "basis": annual_basis(code, period), "industry": company["industry"], "items": out})


# ---------------------------------------------------------------- 投资结论
@app.get("/api/v1/companies/{code}/thesis/{period}")
def get_thesis(code: str, period: str, uid: str = Depends(current_user)):
    c = conn()
    row = c.execute("SELECT * FROM theses WHERE company_code=? AND period=?", (code, period)).fetchone()
    c.close()
    if not row:
        raise ApiError(3001, "该报告期还没有投资结论")
    return ok({
        "company_code": code, "period": period, "rating": row["rating"], "target": row["target"],
        "upside": row["upside"], "logic": json.loads(row["logic"] or "[]"),
        "risks": json.loads(row["risks"] or "[]"), "summary": row["summary"],
        "generated_at": row["generated_at"],
    })


@app.post("/api/v1/companies/{code}/thesis")
def make_thesis(code: str, payload: dict = Body(...), uid: str = Depends(current_user)):
    company = get_company(code)
    period = payload.get("period") or latest_period(code)
    if not period:
        raise ApiError(3003, "数据未就绪")
    basis = annual_basis(code, period)
    items = items_map(code, basis)
    if not items:
        raise ApiError(3003, "数据未就绪")
    prev = items_map(code, prev_period(code, basis)) if prev_period(code, basis) else {}
    met = compute(items, prev)
    growth = revenue_cagr(code, basis)
    if growth is None:
        rg = next((mv["value"] for mv in met if mv["code"] == "revenue_growth"), None)
        growth = rg if rg is not None else 0.10
    growth = max(-0.05, min(growth, 0.40))
    val = build_valuation(items, company.get("shares") or 1, company.get("price") or 0,
                          wacc=company.get("wacc") or 0.09, growth=growth)
    thesis = build_thesis(company["name"], period, val, met, items)

    c = conn()
    c.execute(
        "INSERT INTO theses(company_code, period, rating, target, upside, logic, risks, summary, generated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE"
        " rating=VALUES(rating), target=VALUES(target), upside=VALUES(upside), logic=VALUES(logic),"
        " risks=VALUES(risks), summary=VALUES(summary), generated_at=VALUES(generated_at)",
        (code, period, thesis["rating"], thesis["target"], thesis["upside"],
         json.dumps(thesis["logic"], ensure_ascii=False), json.dumps(thesis["risks"], ensure_ascii=False),
         thesis["summary"], now()))
    c.commit()
    c.close()
    thesis.update({"company_code": code, "period": period, "generated_at": now()})
    return ok(thesis)


# ---------------------------------------------------------------- 静态前端
STATIC_DIR = pathlib.Path(__file__).resolve().parent.parent / "static"
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")

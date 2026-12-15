# -*- coding: utf-8 -*-
"""每日市场快照：现价（腾讯行情，每天只取一次）、WACC（CAPM，用市场数据计算）。

规则：
- 每个交易日第一次访问时抓取一次行情并写入数据库，当天不再变动；
- 盘中若相对当日快照价下跌 ≥ CRASH_DROP 视为「迅速崩盘」，立即刷新快照；
- WACC = 股权成本 × 股权占比 + 税后债务成本 × 债务占比；
  股权成本用 CAPM：无风险利率（10 年期国债）+ β × 风险溢价；
  β 用近 250 个交易日个股与沪深 300 的收益率回归得到。
"""
import json
import time
import urllib.request
from datetime import date

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
           "Referer": "https://finance.sina.com.cn"}

CRASH_DROP = 0.07      # 当日跌幅超过 7% 视为崩盘，立即刷新
ERP = 0.06             # 市场风险溢价（假设）
KD_PRE_TAX = 0.04      # 税前债务成本（假设）
TAX = 0.25             # 所得税率
DEFAULT_RF = 0.015     # 无法取得国债收益率时的兜底

_STATE = {"date": None, "last_check": 0}
_BETA_CACHE = {}
_RF_CACHE = {"date": None, "value": None}


def _fetch(url, encoding="utf-8", timeout=15):
    req = urllib.request.Request(url, headers=HEADERS)
    raw = urllib.request.urlopen(req, timeout=timeout).read()
    try:
        return raw.decode(encoding, "ignore")
    except Exception:
        return raw.decode("utf-8", "ignore")


def _prefix(code):
    return "sh" if code.startswith("6") else "sz"


def fetch_quotes(codes):
    """批量取腾讯行情当前价：{code: {price, prev_close}}。"""
    if not codes:
        return {}
    param = ",".join(_prefix(c) + c for c in codes)
    txt = _fetch("https://qt.gtimg.cn/q=" + param, encoding="gbk")
    out = {}
    for line in txt.strip().splitlines():
        if "=" not in line or '"' not in line:
            continue
        head, rest = line.split("=", 1)
        code = head.strip()[-6:]
        parts = rest.split('"')[1].split("~") if '"' in rest else []
        if len(parts) < 5:
            continue
        try:
            out[code] = {"price": float(parts[3]), "prev_close": float(parts[4])}
        except ValueError:
            continue
    return out


def _kline(code, count=250, index=False):
    prefix = _prefix(code) if not index else ""
    p = "sh000300" if index else prefix + code
    url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=%s,day,,,%d,qfq"
           % (p, count))
    try:
        data = json.loads(_fetch(url))["data"][p]
        rows = data.get("qfqday") or data.get("day") or []
        return [(r[0], float(r[2])) for r in rows if len(r) > 2]
    except Exception:
        return []


def compute_beta(code, days=250):
    """个股相对沪深 300 的 β（日收益率回归）。"""
    today = date.today().isoformat()
    if code in _BETA_CACHE and _BETA_CACHE[code][0] == today:
        return _BETA_CACHE[code][1]
    stock = _kline(code, days)
    index = _kline("000300", days, index=True)
    sd = {d: c for d, c in stock}
    idx = {d: c for d, c in index}
    common = sorted(set(sd) & set(idx))[-days:]
    if len(common) < 30:
        return None
    sr, ir = [], []
    for a, b in zip(common, common[1:]):
        if sd[b] and sd[a]:
            sr.append(sd[b] / sd[a] - 1)
            ir.append(idx[b] / idx[a] - 1)
    if len(sr) < 30:
        return None
    mr = sum(ir) / len(ir)
    ms = sum(sr) / len(sr)
    cov = sum((x - ms) * (y - mr) for x, y in zip(sr, ir))
    var = sum((y - mr) ** 2 for y in ir)
    if var <= 0:
        return None
    beta = cov / var
    # 数据质量校验：相关系数太低说明回归不可靠，回退到市场平均 β=1.0
    import math
    sx = math.sqrt(sum((x - ms) ** 2 for x in sr) / len(sr))
    sy = math.sqrt(var / len(ir))
    corr = cov / (len(sr) * sx * sy) if sx > 0 and sy > 0 else 0
    if corr < 0.2:
        beta = 1.0
    beta = max(0.5, min(beta, 2.0))
    beta = round(beta, 2)
    _BETA_CACHE[code] = (today, beta)
    return beta


def risk_free_rate():
    """10 年期中国国债收益率（东方财富数据中心），取不到用兜底值。"""
    today = date.today().isoformat()
    if _RF_CACHE["date"] == today and _RF_CACHE["value"]:
        return _RF_CACHE["value"]
    try:
        url = ("https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPTA_WEB_TREASURYYIELD"
               "&columns=ALL&sortColumns=SOLAR_DATE&sortTypes=-1&pageNumber=1&pageSize=1")
        rows = json.loads(_fetch(url))["result"]["data"]
        val = rows[0].get("EMM00166466")
        if val:
            val = float(val) / 100.0
            if 0 < val < 0.1:
                _RF_CACHE.update({"date": today, "value": val})
                return val
    except Exception:
        pass
    return DEFAULT_RF


def wacc_detail(company, items):
    """返回 WACC 及其构成（假设值写在常量里，会随接口返回给前端展示）。"""
    code = company["code"]
    beta = company.get("beta") or compute_beta(code) or 1.0
    rf = company.get("rf") or risk_free_rate()
    ke = rf + beta * ERP
    equity = float(items.get("equity") or 0)
    debt = float(items.get("total_liabilities") or 0)
    total = equity + debt
    if total <= 0:
        return {"wacc": 0.09, "beta": beta, "rf": rf, "ke": ke,
                "erp": ERP, "kd": KD_PRE_TAX, "tax": TAX, "w_equity": 1.0, "w_debt": 0.0}
    w_e, w_d = equity / total, debt / total
    wacc = w_e * ke + w_d * KD_PRE_TAX * (1 - TAX)
    return {"wacc": wacc, "beta": beta, "rf": rf, "ke": ke,
            "erp": ERP, "kd": KD_PRE_TAX, "tax": TAX, "w_equity": w_e, "w_debt": w_d}


def today():
    return date.today().isoformat()

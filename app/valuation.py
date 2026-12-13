# -*- coding: utf-8 -*-
"""估值与评级：DCF（简化）、相对估值（PE/PB 区间）、目标价与评级。"""

RATING_BANDS = [
    (0.15, "买入"),
    (0.05, "增持"),
    (-0.05, "中性"),
    (-9.99, "减持"),
]


def _num(v, default=0.0):
    return float(v) if v is not None else default


def dcf_value(fcf, wacc, g1, g2=0.025, years=5):
    """五年显式增长 + 永续增长，返回每股价值（元）。fcf 为基期自由现金流（元，用净利润近似）。"""
    if wacc <= g2 or fcf <= 0:
        return None
    pv = 0.0
    cur = fcf
    for t in range(1, years + 1):
        cur = cur * (1 + g1)
        pv += cur / ((1 + wacc) ** t)
    tv = cur * (1 + g2) / (wacc - g2)
    pv += tv / ((1 + wacc) ** years)
    return pv


def build_valuation(items, shares_yi, price, wacc=0.09, g2=0.025, growth=None):
    """items: {item_code: 元}；shares_yi：亿股；price：现价（元）。"""
    shares = max(_num(shares_yi), 0.01) * 1e8
    np_ = _num(items.get("net_profit"))
    rev = _num(items.get("revenue"))
    equity = _num(items.get("equity"))
    ocf = _num(items.get("ocf"))

    eps = np_ / shares if shares else 0
    bps = equity / shares if shares else 0

    g1 = growth if growth is not None else 0.10
    g1 = max(-0.05, min(g1, 0.40))

    # DCF：用净利润近似自由现金流（简化假设，页面会标注）
    fcf = np_ if np_ > 0 else max(ocf, 0)
    v_dcf = dcf_value(fcf, wacc, g1, g2)
    dcf_ps = (v_dcf / shares) if v_dcf else None

    # 相对估值区间：PE 15/20/25 倍，PB 2/2.5/3 倍（默认带，可按行业调整）
    pe_band = (20, 25, 30)
    pb_band = (3.0, 4.0, 5.0)
    pe_vals = [eps * m for m in pe_band]
    pb_vals = [bps * m for m in pb_band]
    pe_mid = eps * pe_band[1]
    pb_mid = bps * pb_band[1]

    candidates = [v for v in (dcf_ps, pe_mid) if v and v > 0]
    target = sum(candidates) / len(candidates) if candidates else None
    vals = [v for v in (dcf_ps, pe_vals[0]) if v] or [0]
    highs = [v for v in (dcf_ps, pe_vals[2]) if v] or [0]

    upside = (target / price - 1) if (target and price and price > 0) else None
    rating = "暂无评级"
    if upside is not None:
        for threshold, label in RATING_BANDS:
            if upside >= threshold:
                rating = label
                break

    return {
        "shares": round(shares_yi, 2),
        "price": round(price, 2) if price else None,
        "market_cap": round(shares_yi * price, 2) if price else None,
        "eps": round(eps, 3),
        "bps": round(bps, 3),
        "dcf": {
            "value": round(dcf_ps, 2) if dcf_ps else None,
            "wacc": wacc, "g1": round(g1, 4), "g2": g2,
            "fcf_base": round(fcf / 1e8, 2),
        },
        "pe": {"band": list(pe_band), "values": [round(v, 2) for v in pe_vals], "mid": round(pe_mid, 2)},
        "pb": {"band": list(pb_band), "values": [round(v, 2) for v in pb_vals], "mid": round(pb_mid, 2)},
        "range": {"low": round(min(vals), 2), "high": round(max(highs), 2)},
        "target": round(target, 2) if target else None,
        "upside": round(upside, 4) if upside is not None else None,
        "rating": rating,
        "assumptions": [
            "DCF 以净利润近似自由现金流，未扣除资本开支",
            "显式增长期 5 年，永续增长率 %.1f%%" % (g2 * 100),
            "相对估值采用 PE %d–%d 倍；PB 倍数仅作参考，不计入目标价" % (pe_band[0], pe_band[2]),
        ],
    }


def build_thesis(company_name, period, valuation, metrics, items):
    """根据估值与指标生成投资逻辑 / 风险 / 评级（规则版，可人工修改）。"""
    m = {x["code"]: x["value"] for x in metrics}
    target = valuation.get("target")
    upside = valuation.get("upside")
    rating = valuation.get("rating")
    price = valuation.get("price")

    def pct(v):
        return "%.1f%%" % (v * 100) if v is not None else "—"

    logic = []
    if m.get("revenue_growth") is not None:
        logic.append("营收增速 %s，%s。" % (
            pct(m["revenue_growth"]),
            "增长主要来自产品结构与渠道扩张" if m["revenue_growth"] > 0.1 else "增长相对平稳，需关注需求端变化"))
    if m.get("net_margin") is not None:
        logic.append("净利率 %s、毛利率 %s，盈利质量%s。" % (
            pct(m["net_margin"]), pct(m.get("gross_margin")),
            "处于行业较高水平" if m["net_margin"] > 0.2 else "处于行业中等水平"))
    if m.get("roe") is not None:
        logic.append("ROE %s、资产负债率 %s，资本回报与杠杆结构%s。" % (
            pct(m["roe"]), pct(m.get("debt_ratio")),
            "稳健" if (m.get("debt_ratio") or 0) < 0.5 else "偏高，需关注偿债压力"))
    if rating and rating != "暂无评级":
        logic.append("按当前假设测算，目标价 %.2f 元，较现价 %s，给予「%s」评级。" % (
            target or 0, pct(upside) if upside is not None else "—", rating))

    risks = []
    if m.get("revenue_growth") is not None and m["revenue_growth"] < 0.05:
        risks.append("营收增速低于 5%，若需求走弱，盈利预测存在下修风险。")
    else:
        risks.append("增长依赖渠道扩张与产品结构升级，若动销不及预期，增速可能回落。")
    if m.get("debt_ratio") is not None and m["debt_ratio"] > 0.5:
        risks.append("资产负债率较高，利率或融资环境变化会放大财务压力。")
    else:
        risks.append("估值假设（WACC、永续增长率）偏乐观时，目标价可能高估。")
    if valuation.get("price") and valuation.get("pe", {}).get("mid"):
        pe_implied = valuation["pe"]["mid"]
        risks.append("相对估值给出的中间价 %.2f 元，若市场风险偏好下降，估值中枢可能下移。" % pe_implied)
    else:
        risks.append("缺少现价时无法计算上行空间，评级仅供参考。")

    summary = "%s %s：%s，目标价 %s 元。" % (
        company_name, period, rating or "暂无评级",
        ("%.2f" % target) if target else "—")

    return {"rating": rating, "target": target, "upside": upside, "price": price,
            "logic": logic[:4], "risks": risks[:3], "summary": summary}

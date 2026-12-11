# -*- coding: utf-8 -*-
"""8 个财务指标的计算。输入是 {科目编码: 金额(元)}。"""

METRIC_DEFS = [
    ("revenue_growth", "营收增速", "%", "(本期营业收入 - 上期营业收入) / 上期营业收入"),
    ("np_growth", "净利润增速", "%", "(本期净利润 - 上期净利润) / 上期净利润"),
    ("net_margin", "净利率", "%", "净利润 / 营业收入"),
    ("gross_margin", "毛利率", "%", "(营业收入 - 营业成本) / 营业收入"),
    ("roe", "净资产收益率", "%", "净利润 / 所有者权益合计"),
    ("debt_ratio", "资产负债率", "%", "负债合计 / 资产总计"),
    ("ocf_to_profit", "经营现金流/净利润", "倍", "经营活动现金流量净额 / 净利润"),
    ("ar_turnover", "应收账款周转率", "次", "营业收入 / 应收账款"),
]


def _growth(cur, prev):
    if cur is None or prev in (None, 0):
        return None
    return (cur - prev) / abs(prev)


def compute(items: dict, prev: dict) -> list:
    """返回指标列表；数据不足的指标直接跳过。"""
    rev = items.get("revenue")
    cost = items.get("cost")
    np_ = items.get("net_profit")
    assets = items.get("total_assets")
    liab = items.get("total_liabilities")
    equity = items.get("equity")
    ocf = items.get("ocf")
    ar = items.get("receivables")

    values = {
        "revenue_growth": _growth(rev, prev.get("revenue")),
        "np_growth": _growth(np_, prev.get("net_profit")),
        "net_margin": (np_ / rev) if (np_ is not None and rev) else None,
        "gross_margin": ((rev - cost) / rev) if (rev and cost is not None) else None,
        "roe": (np_ / equity) if (np_ is not None and equity) else None,
        "debt_ratio": (liab / assets) if (liab is not None and assets) else None,
        "ocf_to_profit": (ocf / np_) if (ocf is not None and np_) else None,
        "ar_turnover": (rev / ar) if (rev and ar) else None,
    }

    result = []
    for code, name, unit, formula in METRIC_DEFS:
        v = values.get(code)
        if v is None:
            continue
        result.append({
            "code": code,
            "name": name,
            "value": round(float(v), 4),
            "unit": unit,
            "formula": formula,
        })
    return result

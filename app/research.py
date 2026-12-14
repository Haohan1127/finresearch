# -*- coding: utf-8 -*-
"""轻量投研分析：杜邦拆解、可解释风险规则、证据检索与图谱数据。"""
import re


def dupont(items: dict, previous: dict | None = None) -> dict:
    """三因素杜邦；有上期数据时使用平均资产/权益，否则注明使用期末值。"""
    previous = previous or {}
    revenue = items.get("revenue")
    profit = items.get("net_profit")
    assets = items.get("total_assets")
    equity = items.get("equity")
    avg_assets = ((assets + previous["total_assets"]) / 2) if assets and previous.get("total_assets") else assets
    avg_equity = ((equity + previous["equity"]) / 2) if equity and previous.get("equity") else equity
    if not (revenue and profit is not None and avg_assets and avg_equity):
        return {"available": False, "message": "缺少营业收入、净利润、资产或权益，无法完成杜邦拆解", "factors": []}
    margin = profit / revenue
    turnover = revenue / avg_assets
    multiplier = avg_assets / avg_equity
    return {
        "available": True,
        "roe": round(margin * turnover * multiplier, 6),
        "formula": "净利率 × 总资产周转率 × 权益乘数",
        "basis": "平均资产/平均权益" if previous.get("total_assets") and previous.get("equity") else "期末资产/期末权益（缺少上期数据）",
        "factors": [
            {"code": "net_margin", "name": "净利率", "value": round(margin, 6), "unit": "%"},
            {"code": "asset_turnover", "name": "总资产周转率", "value": round(turnover, 6), "unit": "次"},
            {"code": "equity_multiplier", "name": "权益乘数", "value": round(multiplier, 6), "unit": "倍"},
        ],
    }


def risk_flags(items: dict) -> list[dict]:
    """课堂演示用阈值规则；每条规则返回可追溯的数值依据。"""
    flags = []
    assets, liabilities = items.get("total_assets"), items.get("total_liabilities")
    profit, ocf = items.get("net_profit"), items.get("ocf")
    revenue, receivables, inventory = items.get("revenue"), items.get("receivables"), items.get("inventory")
    if assets and liabilities is not None:
        ratio = liabilities / assets
        if ratio >= 0.70:
            flags.append({"code": "high_debt_ratio", "level": "high", "title": "资产负债率偏高", "value": round(ratio, 4), "threshold": 0.70, "evidence": "负债合计 / 资产总计"})
    if profit and ocf is not None and profit > 0:
        ratio = ocf / profit
        if ratio < 0.80:
            flags.append({"code": "weak_cash_conversion", "level": "medium", "title": "经营现金流低于净利润", "value": round(ratio, 4), "threshold": 0.80, "evidence": "经营活动现金流量净额 / 净利润"})
    if revenue and receivables is not None and receivables / revenue >= 0.30:
        ratio = receivables / revenue
        flags.append({"code": "receivables_pressure", "level": "medium", "title": "应收账款占收入比例较高", "value": round(ratio, 4), "threshold": 0.30, "evidence": "应收账款 / 营业收入"})
    if revenue and inventory is not None and inventory / revenue >= 0.50:
        ratio = inventory / revenue
        flags.append({"code": "inventory_pressure", "level": "medium", "title": "存货占收入比例较高", "value": round(ratio, 4), "threshold": 0.50, "evidence": "存货 / 营业收入"})
    return flags


def _bigrams(text: str) -> set[str]:
    words = re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]+", (text or "").lower())
    terms = set()
    for word in words:
        if re.fullmatch(r"[\u4e00-\u9fff]+", word):
            terms.update(word[i:i + 2] for i in range(len(word) - 1))
            if len(word) == 1:
                terms.add(word)
        else:
            terms.add(word)
    return terms


def retrieve_evidence(query: str, quotes: list[dict], limit: int = 5) -> dict:
    """基于字符二元组的轻量检索；没有足够匹配时明确拒答。"""
    qterms = _bigrams(query)
    if not qterms:
        return {"status": "refused", "answer": "问题为空，无法检索年报证据。", "evidence": []}
    ranked = []
    for quote in quotes:
        text = quote.get("quote") or quote.get("text") or ""
        overlap = qterms & _bigrams(text)
        score = len(overlap) / max(1, len(qterms))
        if score > 0:
            ranked.append((score, quote, overlap))
    ranked.sort(key=lambda row: (row[0], len(row[2])), reverse=True)
    evidence = [
        {"page": row[1].get("page"), "quote": row[1].get("quote") or row[1].get("text"), "score": round(row[0], 4)}
        for row in ranked[:limit] if row[0] >= 0.12
    ]
    if not evidence:
        return {"status": "refused", "answer": "当前报告片段中没有找到足够相关的证据，暂不生成结论。", "evidence": []}
    return {"status": "evidence_found", "answer": "检索到以下年报片段，可据此核对；本接口不对片段之外的事实作推断。", "evidence": evidence}


def build_graph(company: dict, period: str, items: dict, provenance: dict | None = None) -> dict:
    """从结构化财务数据构造可追溯的知识图谱三元组。"""
    provenance = provenance or {}
    nodes = {}
    edges = []

    def add_node(node_id: str, label: str, kind: str, **extra):
        nodes[node_id] = {"id": node_id, "label": label, "kind": kind, **extra}

    company_id = "company:" + str(company.get("code", "unknown"))
    add_node(company_id, company.get("name") or company.get("code", "公司"), "company", code=company.get("code"))
    industry = company.get("industry")
    if industry:
        industry_id = "industry:" + industry
        add_node(industry_id, industry, "industry")
        edges.append({"source": company_id, "relation": "belongs_to", "target": industry_id, "evidence": "公司基础信息中的行业字段", "source_type": "company_metadata", "page": None, "confidence": 1.0})

    display = {
        "revenue": "营业收入", "cost": "营业成本", "net_profit": "净利润",
        "total_assets": "资产总计", "total_liabilities": "负债合计", "equity": "所有者权益合计",
        "ocf": "经营活动现金流量净额", "cash": "货币资金", "receivables": "应收账款", "inventory": "存货",
    }
    for code, value in items.items():
        if code not in display or value is None:
            continue
        fact_id = f"fact:{company.get('code')}:{period}:{code}"
        fact_label = f"{display[code]}：{value / 1e8:.2f} 亿元"
        add_node(fact_id, fact_label, "financial_fact", value=value, unit="元", period=str(period))
        source = provenance.get(code, {})
        edges.append({"source": company_id, "relation": "reports", "target": fact_id, "evidence": source.get("snippet", f"{period} 年报结构化科目"), "source_type": source.get("source", "financial_items"), "page": source.get("page"), "confidence": source.get("confidence", 1.0)})
    return {"nodes": list(nodes.values()), "edges": edges, "supply_chain_edges": 0, "note": "当前图谱包含公司行业归属和有来源的财务事实；样例中未标注可核验的供应商/客户实体关系，因此不虚构产业链边。"}


def dcf_value(fcf: float, growth: float, discount: float, terminal_growth: float, years: int = 5, net_debt: float = 0.0, shares: float = 1.0) -> dict:
    """简化 DCF：FCF 为用户输入的最近年度自由现金流，返回股权价值及每股估值。"""
    if not (0 <= growth <= 1 and -0.5 <= terminal_growth < discount <= 1 and 1 <= years <= 10 and shares > 0):
        raise ValueError("估值参数范围不合法：需满足终值增长率 < 折现率、年限 1–10 年、股数大于 0")
    forecast = [fcf * (1 + growth) ** year for year in range(1, years + 1)]
    pv_forecast = sum(value / (1 + discount) ** year for year, value in enumerate(forecast, 1))
    terminal_value = forecast[-1] * (1 + terminal_growth) / (discount - terminal_growth)
    enterprise_value = pv_forecast + terminal_value / (1 + discount) ** years
    equity_value = enterprise_value - net_debt
    return {"method": "DCF", "enterprise_value": round(enterprise_value, 2), "equity_value": round(equity_value, 2), "value_per_share": round(equity_value / shares, 4), "assumptions": {"fcf": fcf, "growth": growth, "discount": discount, "terminal_growth": terminal_growth, "years": years, "net_debt": net_debt, "shares": shares}}


def pe_value(eps: float, pe_multiple: float) -> dict:
    if eps < 0 or pe_multiple <= 0:
        raise ValueError("相对估值参数需满足 EPS 不小于 0、市盈率倍数大于 0")
    return {"method": "PE", "value_per_share": round(eps * pe_multiple, 4), "assumptions": {"eps": eps, "pe_multiple": pe_multiple}}

# -*- coding: utf-8 -*-
"""AI 投研助手：基于当前报告的数据、估值、结论与原文引用回答用户提问。"""
import json
import re
import urllib.request

from .config import DEEPSEEK_API_KEY, DEEPSEEK_URL, MODEL_NAME
from .research import retrieve_evidence
from . import knowledge


def _pct(v):
    return ("%.1f%%" % (v * 100)) if v is not None else "—"


def _yi(v):
    return ("%.2f 亿元" % (v / 1e8)) if v else "—"


def build_context(company, period, items, metrics, valuation, thesis, insight_sections, quotes, kb=None):
    """把当前公司/报告期能拿到的信息拼成上下文（给大模型用）。"""
    lines = []
    lines.append("公司：%s（%s），行业：%s，报告期：%s"
                 % (company.get("name"), company.get("code"), company.get("industry") or "—", period))
    lines.append("核心科目：" + "；".join(
        "%s %s" % (k, _yi(items.get(c))) for k, c in (
            ("营业收入", "revenue"), ("营业成本", "cost"), ("净利润", "net_profit"),
            ("资产总计", "total_assets"), ("负债合计", "total_liabilities"),
            ("所有者权益", "equity"), ("经营现金流", "ocf"), ("货币资金", "cash"),
            ("应收账款", "receivables"), ("存货", "inventory"))))
    lines.append("指标：" + "；".join(
        "%s=%s" % (m["name"], ("%.1f%%" % (m["value"] * 100)) if m["unit"] == "%" else "%.2f%s" % (m["value"], m["unit"]))
        for m in metrics))
    if valuation:
        lines.append("估值：现价 %.2f 元；DCF 每股 %.2f 元；PE 法 %.2f–%.2f 元；综合目标价 %.2f 元；上行空间 %s；评级 %s；WACC %.2f%%"
                     % (valuation.get("price") or 0, (valuation.get("dcf") or {}).get("value") or 0,
                        ((valuation.get("pe") or {}).get("values") or [0, 0, 0])[0],
                        ((valuation.get("pe") or {}).get("values") or [0, 0, 0])[2],
                        valuation.get("target") or 0,
                        _pct(valuation.get("upside")), valuation.get("rating") or "—",
                        ((valuation.get("dcf") or {}).get("wacc") or 0) * 100))
    if thesis:
        lines.append("投资结论：评级 %s，目标价 %.2f 元" % (thesis.get("rating") or "—", thesis.get("target") or 0))
        for x in (thesis.get("logic") or []):
            lines.append("逻辑：" + x)
        for x in (thesis.get("risks") or []):
            lines.append("风险：" + x)
    if insight_sections:
        for sec in insight_sections:
            lines.append("解读·%s：%s" % (sec.get("title"), sec.get("text")))
    if kb:
        lines.append("知识库参考（可用于解释概念）：")
        for i, k in enumerate(kb):
            lines.append("[K%d]《%s》%s：%s" % (i, k["category"], k["title"], k["content"]))
    lines.append("原文片段（编号从 0 开始）：")
    for i, q in enumerate(quotes or []):
        lines.append("[%d] 第 %s 页：%s" % (i, q.get("page"), q.get("quote")))
    return "\n".join(lines)


def _llm_answer(company, period, question, context, quotes, history):
    prompt = (
        "你是资深券商研究员，正在和用户讨论 %s（%s）%s 的年报。\n"
        "只能依据下面给定的信息回答，不要编造；不确定就直说缺少该数据。\n"
        "回答简洁（120 字以内），如果用到原文片段请在 citation_ids 里给出编号。\n"
        "只输出 JSON：{\"answer\":\"...\",\"citation_ids\":[0,1]}\n\n%s\n\n用户问题：%s"
        % (company.get("name"), company.get("code"), period, context, question)
    )
    messages = []
    for h in (history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            messages.append({"role": h["role"], "content": h["content"][:800]})
    messages.append({"role": "user", "content": prompt})
    body = json.dumps({"model": MODEL_NAME, "messages": messages, "temperature": 0.2,
                       "response_format": {"type": "json_object"}}).encode("utf-8")
    req = urllib.request.Request(DEEPSEEK_URL, data=body,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + DEEPSEEK_API_KEY}, method="POST")
    with urllib.request.urlopen(req, timeout=45) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    data = json.loads(payload["choices"][0]["message"]["content"])
    answer = (data.get("answer") or "").strip()
    if not answer:
        raise ValueError("空回答")
    cits = []
    for i in data.get("citation_ids") or []:
        if isinstance(i, int) and 0 <= i < len(quotes or []):
            cits.append({"page": quotes[i]["page"], "quote": quotes[i]["quote"]})
    return answer, cits


def _cits_for(question, quotes):
    res = retrieve_evidence(question, quotes or [], limit=2)
    return [{"page": e["page"], "quote": e["quote"]} for e in res.get("evidence", [])]


def _rule_answer(company, period, question, items, metrics, valuation, thesis, quotes, kb=None):
    """没有配置大模型时的规则引擎：按问题关键词组织有出处的回答。"""
    q = question
    m = {x["code"]: x["value"] for x in metrics or []}
    name = company.get("name") or company.get("code")
    cits = _cits_for(question, quotes)
    val = valuation or {}
    pe_vals = (val.get("pe") or {}).get("values") or [None, None, None]

    def ans(text):
        return {"answer": text, "citations": cits, "sources": []}

    # 概念类问题：优先用知识库解释（如 WACC 是什么、ROE 怎么拆解）
    # 只有明确提到估值/财务概念术语时才走概念解释；"主要风险是什么" 之类仍按当前公司数据回答
    _CONCEPT_TERMS = ("WACC", "CAPM", "DCF", "PE", "PB", "ROE", "ROA", "杜邦", "市盈率", "市净率",
                      "自由现金流", "永续增长", "终值", "安全边际", "净利率", "毛利率", "周转率",
                      "权益乘数", "资产负债率", "目标价", "折现", "贴现")
    if kb and knowledge.is_concept_question(question) and any(t in question for t in _CONCEPT_TERMS):
        top = kb[0]
        return {"answer": top["content"], "citations": [],
                "sources": [{"title": top["title"], "category": top["category"]}]}

    # 估值 / 评级
    if any(k in q for k in ("估值", "目标价", "评级", "贵不贵", "便宜", "市盈率", "pe", "PE", "dcf", "DCF", "买入", "增持", "中性", "空间")):
        upside = val.get("upside")
        return ans("%s 当前目标价 %.2f 元（现价 %.2f 元，上行空间 %s，评级 %s）。DCF 每股 %.2f 元，PE 法 %.2f–%.2f 元；"
                   "WACC 约 %.2f%%。" % (
                       name, val.get("target") or 0, val.get("price") or 0,
                       _pct(upside), val.get("rating") or "—",
                       (val.get("dcf") or {}).get("value") or 0, pe_vals[0] or 0, pe_vals[2] or 0,
                       ((val.get("dcf") or {}).get("wacc") or 0) * 100))

    # 风险
    if any(k in q for k in ("风险", "隐患", "担心", "下行", "不利", "问题")):
        risks = (thesis or {}).get("risks") or []
        if risks:
            return ans("主要风险：%s" % "；".join(risks[:3]))
        parts = []
        if m.get("debt_ratio") is not None:
            parts.append("资产负债率 %s" % _pct(m.get("debt_ratio")))
        if m.get("ocf_to_profit") is not None:
            parts.append("经营现金流/净利润 %s 倍" % ("%.2f" % m["ocf_to_profit"]))
        if m.get("revenue_growth") is not None:
            parts.append("营收增速 %s" % _pct(m.get("revenue_growth")))
        return ans("风险提示：%s。需结合行业景气与回款节奏持续跟踪。" % "，".join(parts or ["暂无足够数据"]))

    # 现金流
    if any(k in q for k in ("现金流", "回款", "现金", "造血")):
        return ans("经营活动现金流量净额 %s，经营现金流/净利润为 %s 倍，货币资金 %s。" % (
            _yi(items.get("ocf")), ("%.2f" % m["ocf_to_profit"]) if m.get("ocf_to_profit") is not None else "—",
            _yi(items.get("cash"))))

    # 盈利
    if any(k in q for k in ("利润", "盈利", "净利率", "毛利率", "roe", "ROE", "赚钱", "赚钱能力")):
        return ans("净利润 %s，净利率 %s，毛利率 %s，ROE %s。" % (
            _yi(items.get("net_profit")), _pct(m.get("net_margin")),
            _pct(m.get("gross_margin")), _pct(m.get("roe"))))

    # 增长
    if any(k in q for k in ("增长", "营收", "收入", "增速", "成长")):
        return ans("营业收入 %s，营收增速 %s，净利润增速 %s。" % (
            _yi(items.get("revenue")), _pct(m.get("revenue_growth")), _pct(m.get("np_growth"))))

    # 负债
    if any(k in q for k in ("负债", "杠杆", "偿债", "债务")):
        return ans("资产负债率 %s，负债合计 %s，所有者权益 %s。" % (
            _pct(m.get("debt_ratio")), _yi(items.get("total_liabilities")), _yi(items.get("equity"))))

    # 存货 / 应收
    if any(k in q for k in ("存货", "应收", "周转")):
        return ans("应收账款 %s，存货 %s，应收账款周转率 %s 次。" % (
            _yi(items.get("receivables")), _yi(items.get("inventory")),
            ("%.2f" % m["ar_turnover"]) if m.get("ar_turnover") is not None else "—"))

    # 解读 / 总结
    if any(k in q for k in ("怎么样", "总结", "分析", "解读", "看法", "值不值得", "怎么样")):
        return ans("%s %s：营收增速 %s、净利率 %s、ROE %s。当前评级 %s，目标价 %.2f 元（上行空间 %s）。" % (
            name, period, _pct(m.get("revenue_growth")), _pct(m.get("net_margin")), _pct(m.get("roe")),
            val.get("rating") or "—", val.get("target") or 0, _pct(val.get("upside"))))

    # 数据口径类问题（行情/现价/数据来源/规则说明）直接走知识库
    if kb and any(k in q for k in ("现价", "行情", "会变", "更新规则", "数据来源", "数据来自", "口径", "免责", "预告", "快报")):
        if kb[0].get("score", 0) >= 0.4:
            top = kb[0]
            return {"answer": top["content"], "citations": [],
                    "sources": [{"title": top["title"], "category": top["category"]}]}

    # 知识库强匹配（行业框架、概念等）且前面规则都没命中时，直接用知识库内容回答
    if kb and kb[0].get("score", 0) >= 1.0:
        top = kb[0]
        return {"answer": top["content"], "citations": [],
                "sources": [{"title": top["title"], "category": top["category"]}]}

    # 兜底：检索原文
    res = retrieve_evidence(question, quotes or [], limit=2)
    if res.get("evidence"):
        ev = res["evidence"]
        return {"answer": "在年报里找到相关表述：%s" % "；".join(e["quote"] for e in ev),
                "citations": [{"page": e["page"], "quote": e["quote"]} for e in ev], "sources": []}
    return {"answer": "这个问题在当前报告中缺少直接数据。可以问我：估值贵不贵、主要风险、现金流质量、成长性、盈利与负债，也可以问财务概念（如 WACC、PE、杜邦分析）。",
            "citations": [], "sources": []}


def chat_answer(company, period, question, items, metrics, valuation, thesis, insight_sections, quotes, history=None):
    """返回 {answer, citations, sources, model}。优先大模型，失败/未配置时用规则引擎。"""
    kb = knowledge.retrieve(question, limit=3)
    context = build_context(company, period, items, metrics, valuation, thesis, insight_sections, quotes, kb)
    if DEEPSEEK_API_KEY:
        try:
            answer, cits = _llm_answer(company, period, question, context, quotes, history or [])
            return {"answer": answer, "citations": cits,
                    "sources": [{"title": k["title"], "category": k["category"]} for k in kb],
                    "model": MODEL_NAME}
        except Exception:
            pass
    res = _rule_answer(company, period, question, items, metrics, valuation, thesis, quotes, kb)
    return {"answer": res["answer"], "citations": res["citations"],
            "sources": res.get("sources", []), "model": "rule-engine-v1"}

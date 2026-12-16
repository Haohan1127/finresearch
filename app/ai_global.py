# -*- coding: utf-8 -*-
"""全局 AI 投研顾问：掌握全部公司/报告期的数据，按用户需求给出筛选、对比与建议。

优先调用 DeepSeek（把全部公司的最新指标 + 知识库片段放进上下文），
未配置或失败时用规则引擎按问题意图回答：推荐、筛选、对比、自选、行业、概览。
"""
import json
import urllib.request

from .config import DEEPSEEK_API_KEY, DEEPSEEK_URL, MODEL_NAME
from . import knowledge

# 业务标签：用于把"白酒 / 新能源 / 医药"等口语映射到公司
TAGS = {
    "600519": ["白酒", "高端白酒", "茅台"],
    "000858": ["白酒", "五粮液"],
    "600809": ["白酒", "汾酒", "清香"],
    "000568": ["白酒", "老窖", "浓香"],
    "600887": ["乳制品", "牛奶", "奶粉"],
    "603288": ["调味品", "酱油", "蚝油"],
    "000333": ["家电", "空调", "白色家电"],
    "600690": ["家电", "冰洗", "白色家电"],
    "600276": ["医药", "创新药", "仿制药"],
    "300750": ["新能源", "电池", "锂电", "动力电池"],
}

DISCLAIMER = "（以上为模型基于公开数据的计算结果，不构成投资建议；投资需结合自身风险承受能力。）"

CRITERIA = {
    "cheap": (["便宜", "低估值", "低估", "市盈率低", "pe低", "PE低", "性价比", "估值低"], "PE 从低到高", "pe", False),
    "roe": (["roe", "ROE", "赚钱", "盈利", "回报", "净资产收益", "质量"], "ROE 从高到低", "roe", True),
    "growth": (["成长", "增速", "增长", "高增长", "快"], "营收增速从高到低", "revenue_growth", True),
    "stable": (["稳健", "低负债", "安全", "风险低", "保守"], "资产负债率从低到高", "debt_ratio", False),
    "cash": (["现金流", "现金", "回款"], "现金流/净利润从高到低", "ocf_to_profit", True),
}
RECO_WORDS = ("推荐", "买什么", "选股", "值得买", "哪些好", "哪家好", "建议", "看好", "优选", "配置")
COMPARE_WORDS = ("对比", "比较", "相比", "哪个好", "哪个更", "选哪")
OVERVIEW_WORDS = ("概览", "全部", "所有公司", "名单", "市场", "一览", "总览")


def _pct(v):
    return ("%.1f%%" % (v * 100)) if v is not None else "—"


def _num(v, d=1):
    return ("%.*f" % (d, v)) if v is not None else "—"


def _company_in_question(q, u):
    text = q.lower()
    if u["name"] and u["name"].lower() in text:
        return True
    return u["code"] in text


def _tag_match(q, u):
    tags = TAGS.get(u["code"], [])
    return any(t.lower() in q.lower() for t in tags)


def _fmt_row(u):
    return "%s（%s）PE %s、ROE %s、净利率 %s、营收增速 %s、负债率 %s" % (
        u["name"], u["code"], _num(u["pe"]) + "×" if u["pe"] else "—", _pct(u["roe"]),
        _pct(u["net_margin"]), _pct(u["revenue_growth"]), _pct(u["debt_ratio"]))


def _rank(universe, key, reverse, n=3):
    rows = [u for u in universe if u.get(key) is not None]
    rows.sort(key=lambda x: x[key], reverse=reverse)
    return rows[:n]


def _join_names(rows, key=None, fmt=_pct):
    return "、".join("%s（%s）" % (r["name"], fmt(r[key]) if key else r["reason_short"]) for r in rows)


def _composite(universe):
    """综合评分：ROE、成长、净利率越高越好，PE、负债率越低越好。"""
    def ranks(key, reverse=True):
        vals = [(u.get(key), u["code"]) for u in universe if u.get(key) is not None]
        vals.sort(key=lambda x: x[0], reverse=reverse)
        n = len(vals)
        return {code: (n - i) / n for i, (_, code) in enumerate(vals)}

    r_roe = ranks("roe", True)
    r_g = ranks("revenue_growth", True)
    r_m = ranks("net_margin", True)
    r_pe = ranks("pe", False)
    r_debt = ranks("debt_ratio", False)
    scored = []
    for u in universe:
        code = u["code"]
        score = (0.3 * r_roe.get(code, 0.3) + 0.25 * r_g.get(code, 0.3) + 0.2 * r_m.get(code, 0.3)
                 + 0.15 * r_pe.get(code, 0.3) + 0.1 * r_debt.get(code, 0.3))
        scored.append((score, u))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored


def _rule_answer(question, universe, watchlist):
    q = question.strip()
    Q = q.lower()
    if not universe:
        return {"answer": "系统还没有任何公司的数据，请先上传一份年报。", "sources": [], "model": "rule-engine-v1"}

    # 1) 自选
    if any(w in q for w in ("自选", "关注", "自选股")):
        if not watchlist:
            return {"answer": "你还没有自选股。可以在公司页面右上角点「☆ 自选」添加，或直接问我「给我推荐三只股票」。",
                    "sources": [], "model": "rule-engine-v1"}
        rows = [u for u in universe if u["code"] in watchlist]
        rows.sort(key=lambda u: -(u.get("roe") or 0))
        text = "你的自选股表现（按 ROE 从高到低）：\n" + "\n".join(
            "· " + _fmt_row(u) + ("，评级 " + u["rating"] if u.get("rating") else "") for u in rows[:6])
        return {"answer": text + "\n" + DISCLAIMER, "sources": [r["code"] for r in rows[:4]], "model": "rule-engine-v1"}

    # 2) 指定行业 / 公司
    mention = [u for u in universe if _company_in_question(q, u)]
    industry = [u for u in universe if _tag_match(q, u)]
    pool = industry if (industry and not mention) else universe

    # 2a) 对比
    if any(w in q for w in COMPARE_WORDS) and len(mention) >= 2:
        pick = mention[:3]
        text = "对比（同口径最新年报）：\n" + "\n".join("· " + _fmt_row(u) for u in pick)
        best_roe = max(pick, key=lambda u: u.get("roe") or -1)
        best_pe = min(pick, key=lambda u: u.get("pe") or 1e9)
        text += "\n结论：%s 的 ROE 最高（%s），%s 的 PE 最低（%s×）。" % (
            best_roe["name"], _pct(best_roe.get("roe")), best_pe["name"], _num(best_pe.get("pe")))
        text += "\n" + DISCLAIMER
        return {"answer": text, "sources": [u["code"] for u in pick], "model": "rule-engine-v1"}

    # 2b) 单公司建议
    if len(mention) == 1 and any(w in q for w in RECO_WORDS + ("怎么样", "值得", "分析", "看法", "买")):
        u = mention[0]
        text = "%s（%s）\n· 指标：%s\n· 估值：现价 %s 元，目标价 %s 元，上行空间 %s，评级 %s" % (
            u["name"], u["code"], _fmt_row(u), _num(u.get("price")), _num(u.get("target")),
            _pct(u.get("upside")), u.get("rating") or "—")
        if u.get("logic"):
            text += "\n· 核心逻辑：" + "；".join(u["logic"][:2])
        if u.get("risks"):
            text += "\n· 风险提示：" + "；".join(u["risks"][:2])
        text += "\n" + DISCLAIMER
        return {"answer": text, "sources": [u["code"]], "model": "rule-engine-v1"}

    # 3) 按条件筛选（行业限定或全市场）
    for key, (words, desc, field, reverse) in CRITERIA.items():
        if any(w in q for w in words):
            rows = _rank(pool, field, reverse, 3)
            if not rows:
                break
            label = {"pe": "×", "debt_ratio": "", "ocf_to_profit": " 倍"}.get(field, "")
            vals = "、".join("%s %s%s" % (u["name"], _num(u.get(field)) if field != "revenue_growth" else _pct(u.get(field)),
                                         label if field not in ("roe", "revenue_growth", "debt_ratio") else "")
                             for u in rows)
            if field == "debt_ratio":
                vals = "、".join("%s %s" % (u["name"], _pct(u.get(field))) for u in rows)
            if field == "roe":
                vals = "、".join("%s %s" % (u["name"], _pct(u.get(field))) for u in rows)
            if field == "revenue_growth":
                vals = "、".join("%s %s" % (u["name"], _pct(u.get(field))) for u in rows)
            if field == "ocf_to_profit":
                vals = "、".join("%s %s 倍" % (u["name"], _num(u.get(field), 2)) for u in rows)
            scope = "该行业" if industry and not mention else "全部公司"
            text = "%s中%s：\n%s\n%s" % (scope, desc, vals, DISCLAIMER)
            return {"answer": text, "sources": [u["code"] for u in rows], "model": "rule-engine-v1"}

    # 4) 推荐 / 选股
    if any(w in q for w in RECO_WORDS):
        scored = _composite(pool)
        top = [u for _, u in scored[:3]]
        text = ("综合评分（ROE 30%、成长 25%、净利率 20%、低估值 15%、低负债 10%）排名靠前：\n"
                + "\n".join("· " + _fmt_row(u) + (("，评级 " + u["rating"]) if u.get("rating") else "") for u in top)
                + "\n" + DISCLAIMER)
        return {"answer": text, "sources": [u["code"] for u in top], "model": "rule-engine-v1"}

    # 5) 概览
    if any(w in q for w in OVERVIEW_WORDS) or len(universe) and len(q) <= 2:
        rows = sorted(universe, key=lambda u: -(u.get("roe") or 0))[:6]
        text = "全部公司概览（按 ROE 排序，前 6）：\n" + "\n".join("· " + _fmt_row(u) for u in rows)
        return {"answer": text + "\n" + DISCLAIMER, "sources": [u["code"] for u in rows], "model": "rule-engine-v1"}

    # 6) 行业提到但没匹配到条件词：列出该行业
    if industry:
        text = "该行业公司：\n" + "\n".join("· " + _fmt_row(u) for u in sorted(industry, key=lambda u: -(u.get("roe") or 0)))
        return {"answer": text + "\n" + DISCLAIMER, "sources": [u["code"] for u in industry[:4]], "model": "rule-engine-v1"}

    # 7) 知识库概念题
    kb = knowledge.retrieve(q, limit=2)
    if kb:
        return {"answer": kb[0]["content"], "sources": [], "model": "rule-engine-v1",
                "knowledge": [{"title": kb[0]["title"], "category": kb[0]["category"]}]}

    text = ("我可以帮你做这些事：\n"
            "· 推荐：给我推荐三只股票 / 白酒股哪家好\n"
            "· 筛选：估值最便宜的公司 / ROE 最高的公司 / 现金流最好的\n"
            "· 对比：对比贵州茅台和五粮液\n"
            "· 自选：我的自选股怎么样\n"
            "· 概览：全部公司概览\n"
            "· 概念：WACC 是什么 / 杜邦分析怎么拆")
    return {"answer": text, "sources": [], "model": "rule-engine-v1"}


def _llm_answer(question, universe, watchlist, kb, history):
    lines = ["公司数据（最新年报，金额单位：亿元）："]
    for u in universe:
        lines.append("%s %s [%s] 营收增速 %s 净利率 %s ROE %s 负债率 %s PE %s 评级 %s 目标价 %s 现价 %s 逻辑 %s 风险 %s" % (
            u["name"], u["code"], u.get("industry") or "—", _pct(u.get("revenue_growth")), _pct(u.get("net_margin")),
            _pct(u.get("roe")), _pct(u.get("debt_ratio")), _num(u.get("pe")), u.get("rating") or "—",
            _num(u.get("target")), _num(u.get("price")), "；".join(u.get("logic") or [])[:120],
            "；".join(u.get("risks") or [])[:120]))
    lines.append("用户自选股：" + (",".join(watchlist) if watchlist else "无"))
    if kb:
        lines.append("知识库参考：")
        for k in kb:
            lines.append("《%s》%s：%s" % (k["category"], k["title"], k["content"]))
    context = "\n".join(lines)
    prompt = (
        "你是资深券商投研顾问。基于下面的全部公司数据回答用户问题，可以按用户要求筛选、对比、给出方向性建议，"
        "但必须写清假设与风险，不能编造数据。回答用中文、分点、简洁。只输出 JSON："
        "{\"answer\":\"...\",\"sources\":[\"公司代码\"]}\n\n%s\n\n用户问题：%s" % (context, question))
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
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    data = json.loads(payload["choices"][0]["message"]["content"])
    return {"answer": (data.get("answer") or "").strip(),
            "sources": [c for c in (data.get("sources") or []) if isinstance(c, str)][:6],
            "model": MODEL_NAME}


def global_answer(question, universe, watchlist, history=None):
    kb = knowledge.retrieve(question, limit=2) if not any(_company_in_question(question, u) for u in universe) else []
    if DEEPSEEK_API_KEY:
        try:
            res = _llm_answer(question, universe, watchlist, kb, history or [])
            if res["answer"]:
                return res
        except Exception:
            pass
    res = _rule_answer(question, universe, watchlist)
    if kb and not res.get("knowledge") and not res.get("sources"):
        res["knowledge"] = [{"title": k["title"], "category": k["category"]} for k in kb]
    res.setdefault("knowledge", [])
    return res

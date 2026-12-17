# -*- coding: utf-8 -*-
"""全局 AI 投研顾问：掌握全部公司/报告期的数据，按用户需求给出筛选、对比与建议。

优先调用 DeepSeek（把全部公司的最新指标 + 知识库片段放进上下文），
未配置或失败时用规则引擎按问题意图回答：推荐、筛选、对比、自选、行业、概览。

规则引擎的意图识别原则：
1) 先识别“能回答的”（公司 / 行业 / 条件筛选 / 推荐 / 概览 / 概念）；
2) 明确不支持的问题（天气、写代码、分红、新闻……）直说做不到，并给出可替代问法；
3) 识别不了就请用户换个说法，绝不把不相关的知识库段落硬塞给用户。
"""
import json
import re
import urllib.request

from .config import DEEPSEEK_API_KEY, DEEPSEEK_URL, MODEL_NAME
from . import knowledge

# 行业 / 主题标签（用于把“白酒 / 新能源 / 家电”等口语映射到公司）
TAGS = {
    "600519": ["白酒", "高端白酒"],
    "000858": ["白酒"],
    "600809": ["白酒", "清香"],
    "000568": ["白酒", "浓香"],
    "600887": ["乳制品", "牛奶", "奶粉"],
    "603288": ["调味品", "酱油", "蚝油"],
    "000333": ["家电", "空调", "白色家电"],
    "600690": ["家电", "冰洗"],
    "600276": ["医药", "创新药", "仿制药"],
    "300750": ["新能源", "电池", "锂电", "动力电池"],
}

# 公司简称 / 别名（用户口语里常说“茅台”“汾酒”“海尔”）
ALIASES = {
    "600519": ["贵州茅台", "茅台"],
    "000858": ["五粮液"],
    "600809": ["山西汾酒", "汾酒"],
    "000568": ["泸州老窖", "老窖"],
    "600887": ["伊利股份", "伊利"],
    "603288": ["海天味业", "海天"],
    "000333": ["美的集团", "美的"],
    "600690": ["海尔智家", "海尔"],
    "600276": ["恒瑞医药", "恒瑞"],
    "300750": ["宁德时代", "宁德", "CATL"],
}

# 口语里的板块叫法（不是数据库里的 industry 字段）
GROUPS = {
    "消费": {"600519", "000858", "600809", "000568", "600887", "603288", "000333", "600690"},
    "大消费": {"600519", "000858", "600809", "000568", "600887", "603288", "000333", "600690"},
    "食品饮料": {"600519", "000858", "600809", "000568", "600887", "603288"},
    "食品": {"600519", "000858", "600809", "000568", "600887", "603288"},
    "饮料": {"600519", "000858", "600809", "000568", "600887", "603288"},
}

# 系统里没有覆盖的行业 / 市场
UNCOVERED = ("银行", "保险", "券商", "证券", "房地产", "地产", "煤炭", "钢铁", "有色", "石油",
             "化工", "汽车", "光伏", "风电", "半导体", "芯片", "军工", "通信", "传媒",
             "软件", "农业", "养殖", "物流", "公用事业")

DISCLAIMER = "（以上为模型基于公开数据的计算结果，不构成投资建议；投资需结合自身风险承受能力。）"

# 条件筛选：key -> (触发词, 排序说明, 字段, 是否越大越好)
CRITERIA = [
    ("cheap", ("便宜", "低估", "性价比", "划算", "pe最低", "pe低", "pe便宜", "市盈率最低", "市盈率低",
               "市净率低", "pb低", "pb最低", "估值最低", "估值低", "估值便宜", "估值最低"),
     "市盈率 PE 从低到高", "pe", False),
    ("roe", ("roe", "净资产收益", "赚钱", "盈利强", "盈利最高", "盈利高", "盈利好", "盈利能力强",
             "盈利最好", "股东回报"), "ROE 从高到低", "roe", True),
    ("growth", ("成长", "增速", "增长快", "增长最快", "高增长", "营收增长", "业绩增长", "增长好",
                "增长最好", "成长性"), "营业收入同比增速从高到低", "revenue_growth", True),
    ("margin", ("净利率最高", "利润率最高", "利润最高", "净利率高", "利润率最高", "盈利能力最高"),
     "净利率从高到低", "net_margin", True),
    ("stable", ("稳健", "低负债", "负债低", "负债最低", "负债率低", "负债率最低", "安全", "保守",
                "抗风险", "偿债", "债务低", "低风险", "风险低", "风险最小", "风险小"), "资产负债率从低到高", "debt_ratio", False),
    ("cash", ("现金流", "现金含量", "现金质量", "回款"), "经营现金流 / 净利润从高到低", "ocf_to_profit", True),
]

RECO_WORDS = ("推荐", "买什么", "能买什么", "可以买什么", "买哪些", "买哪", "选股", "选一只", "选哪", "选哪只",
              "值得买", "值得投", "哪些好", "哪家好", "哪家最好", "哪家强", "哪个好", "哪个最好", "最好", "最强",
              "优秀", "建议", "看好", "优选", "配置", "什么股票", "哪些股票", "好股票", "好股", "值得关注",
              "买点", "投资机会", "机会")
COMPARE_WORDS = ("对比", "比较", "区别", "相比", "哪个好", "哪个更", "谁更好", "更值得", "还是", "vs", "pk")
OVERVIEW_WORDS = ("概览", "全部公司", "所有公司", "公司列表", "名单", "一览", "总览", "有哪些公司",
                  "十家公司", "10家公司")
GREETS = ("你好", "您好", "嗨", "哈喽", "hello", "hi", "在吗", "在不在", "早上好", "上午好", "下午好",
          "晚上好", "hey")
HELP_WORDS = ("你能做什么", "你会什么", "能干什么", "怎么用", "你是谁", "你叫什么", "有什么功能", "帮助", "help")

KB_CHINESE = ("市盈率", "市净率", "杜邦", "毛利率", "净利率", "现金流", "资产负债表", "利润表", "现金流量表",
              "估值", "折现", "贴现", "终值", "永续增长", "安全边际", "权益乘数", "周转率", "自由现金流",
              "加权平均资本成本", "无风险利率", "风险溢价")
KB_ASCII = ("pe", "pb", "dcf", "wacc", "capm", "roe", "roa", "capex", "eps", "bps", "peg")

HELP_TEXT = ("我是 FinResearch 的 AI 投研顾问，掌握系统内 10 家公司的最新财报数据。可以这样问我：\n"
             "· 推荐：给我推荐三只股票 / 白酒股哪家好\n"
             "· 筛选：估值最便宜的公司 / ROE 最高的公司 / 现金流最好的\n"
             "· 对比：对比贵州茅台和五粮液\n"
             "· 单公司：贵州茅台怎么样 / 宁德时代有什么风险\n"
             "· 自选：我的自选股怎么样\n"
             "· 概览：全部公司概览\n"
             "· 概念：WACC 是什么 / 杜邦分析怎么拆")


# ---------------------------------------------------------------- 基础工具
def _pct(v):
    return ("%.1f%%" % (v * 100)) if v is not None else "—"


def _num(v, d=1):
    return ("%.*f" % (d, v)) if v is not None else "—"


def _norm(q):
    """小写 + 去空格（让“PE 最低”“pe最低”都能命中）。"""
    return re.sub(r"\s+", "", (q or "").lower())


def _fmt_metric(field, v):
    if v is None:
        return "—"
    if field == "pe":
        return "%.1f 倍" % v
    if field == "ocf_to_profit":
        return "%.2f 倍" % v
    return "%.1f%%" % (v * 100)


def _metrics_text(u):
    return "PE %s、ROE %s、净利率 %s、营收增速 %s、负债率 %s" % (
        _num(u.get("pe")) + "×" if u.get("pe") else "—", _pct(u.get("roe")), _pct(u.get("net_margin")),
        _pct(u.get("revenue_growth")), _pct(u.get("debt_ratio")))


def _fmt_row(u):
    return "%s（%s）%s" % (u["name"], u["code"], _metrics_text(u))


def _rank(universe, key, reverse, n=3):
    rows = [u for u in universe if u.get(key) is not None]
    rows.sort(key=lambda x: x[key], reverse=reverse)
    return rows[:n]


def _mentioned(q, u):
    text = (q or "").lower()
    if u["name"] and u["name"].lower() in text:
        return True
    if u["code"] in text:
        return True
    return any(a.lower() in text for a in ALIASES.get(u["code"], []))


def _tag_match(qn, u):
    return any(t.lower() in qn for t in TAGS.get(u["code"], []))


def _has_kb_term(qn):
    if any(t in qn for t in KB_CHINESE):
        return True
    for t in KB_ASCII:
        if re.search(r"(?<![a-z])" + t + r"(?![a-z])", qn):
            return True
    return False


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


def _plain(text, sources=None, knowledge_items=None):
    return {"answer": text, "sources": sources or [], "model": "rule-engine-v1",
            "knowledge": knowledge_items or []}


# ---------------------------------------------------------------- 规则回答
def _derived_risks(u):
    """没有预置结论时，按公开指标给出几条演示性风险提示（阈值规则）。"""
    out = []
    if u.get("debt_ratio") is not None and u["debt_ratio"] > 0.45:
        out.append("资产负债率 %s，偏高" % _pct(u["debt_ratio"]))
    if u.get("ocf_to_profit") is not None and u["ocf_to_profit"] < 0.8:
        out.append("经营现金流 / 净利润 %s 倍，利润的现金含量偏低" % _num(u["ocf_to_profit"], 2))
    if u.get("revenue_growth") is not None and u["revenue_growth"] < 0:
        out.append("营业收入同比 %s，需关注需求走弱" % _pct(u["revenue_growth"]))
    if u.get("pe") is not None and u["pe"] > 35:
        out.append("PE %s 倍，估值偏高" % _num(u["pe"]))
    if u.get("roe") is not None and u["roe"] < 0.10:
        out.append("ROE 仅 %s，盈利能力偏弱" % _pct(u["roe"]))
    return out


def _company_answer(u, qn):
    lines = ["%s（%s）· %s 年报 · %s" % (u["name"], u["code"], u.get("period") or "最新", u.get("industry") or "—")]
    lines.append("· 关键指标：营收增速 %s、净利率 %s、ROE %s、负债率 %s、PE %s、经营现金流/净利润 %s" % (
        _pct(u.get("revenue_growth")), _pct(u.get("net_margin")), _pct(u.get("roe")),
        _pct(u.get("debt_ratio")), (_num(u.get("pe")) + " 倍") if u.get("pe") else "—",
        (_num(u.get("ocf_to_profit"), 2) + " 倍") if u.get("ocf_to_profit") is not None else "—"))
    lines.append("· 估值结论：现价 %s 元 → 目标价 %s 元（上行空间 %s，评级 %s）" % (
        _num(u.get("price"), 2), _num(u.get("target"), 2), _pct(u.get("upside")), u.get("rating") or "—"))
    if u.get("logic"):
        lines.append("· 核心逻辑：" + "；".join(u["logic"][:2]))
    if u.get("risks"):
        lines.append("· 风险提示：" + "；".join(u["risks"][:3]))
    else:
        dr = _derived_risks(u)
        lines.append("· 风险提示：" + ("；".join(dr) if dr else "按当前指标未触发明显阈值（负债率 / 现金流 / 增速 / PE / ROE 均正常）"))
        lines.append("· 通用风险：目标价依赖 WACC 与增长率的假设，假设偏乐观时会高估；行业需求与竞争格局变化也会影响业绩。")
        lines.append("· 说明：以上风险由演示性阈值规则按当前指标生成，不构成投资建议；更完整的结论可在公司页面查看研究与解读。")
    if any(k in qn for k in ("为什么", "为啥", "原因", "为何", "怎么跌", "为什么跌", "大跌", "暴跌", "下滑", "怎么下")):
        lines.append("· 原因归因：系统只接入了财务数据，没有公告 / 新闻，无法给出确定的原因；"
                     "以上是当前报告期的数据，可点开公司页面看「研究与解读」的原文引用。")
    lines.append(DISCLAIMER)
    return _plain("\n".join(lines), [u["code"]])


def _compare_answer(pick):
    lines = ["对比（同口径最新年报）："]
    for u in pick:
        lines.append("· " + _fmt_row(u))
    lines.append("· 估值与评级：" + "；".join(
        "%s 目标价 %s 元（上行 %s，%s）" % (u["name"], _num(u.get("target"), 2), _pct(u.get("upside")),
                                       u.get("rating") or "—") for u in pick))
    best_roe = max(pick, key=lambda u: u.get("roe") if u.get("roe") is not None else -1e9)
    best_g = max(pick, key=lambda u: u.get("revenue_growth") if u.get("revenue_growth") is not None else -1e9)
    pes = [u for u in pick if u.get("pe")]
    parts = ["ROE 最高：%s（%s）" % (best_roe["name"], _pct(best_roe.get("roe"))),
             "营收增速最高：%s（%s）" % (best_g["name"], _pct(best_g.get("revenue_growth")))]
    if pes:
        low = min(pes, key=lambda u: u["pe"])
        parts.append("PE 最低：%s（%s 倍）" % (low["name"], _num(low["pe"])))
    lines.append("· 一目了然：" + "；".join(parts) + "。")
    lines.append(DISCLAIMER)
    return _plain("\n".join(lines), [u["code"] for u in pick])


def _criteria_answer(pool, desc, field, reverse, scope):
    rows = _rank(pool, field, reverse, 3)
    if not rows:
        return _plain("目前没有可用于该指标的数据。")
    body = "\n".join("· %s：%s" % (u["name"], _fmt_metric(field, u.get(field))) for u in rows)
    text = "%s按%s排序，前 %d：\n%s\n%s" % (scope, desc, len(rows), body, DISCLAIMER)
    return _plain(text, [u["code"] for u in rows])


def _reco_answer(pool, n=3, longterm=False):
    scored = _composite(pool)
    top = scored[:min(n, len(scored))]
    label = ("长期投资视角（用综合评分近似；长期投资还需要看护城河与现金流可持续性）：\n" if longterm else
             "按综合评分（ROE 30% · 成长 25% · 净利率 20% · 低估值 15% · 低负债 10%）筛选，前 " + str(len(top)) + " 名：\n")
    lines = [label]
    for i, (sc, u) in enumerate(top, 1):
        lines.append("%d. %s（%s）综合分 %.2f：%s%s" % (
            i, u["name"], u["code"], sc, _metrics_text(u),
            ("，评级 " + u["rating"]) if u.get("rating") else ""))
    lines.append("说明：评分只基于财务指标，是课堂演示口径，非实证模型。")
    lines.append(DISCLAIMER)
    return _plain("\n".join(lines), [u["code"] for _, u in top])


def _industry_answer(industry):
    rows = sorted(industry, key=lambda u: -(u.get("roe") if u.get("roe") is not None else -1e9))
    top = max(_composite(industry), key=lambda x: x[0])
    text = ("系统内属于该主题的公司共 %d 家（按 ROE 从高到低）：\n" % len(rows)
            + "\n".join("· " + _fmt_row(u) for u in rows)
            + "\n其中综合评分最高：%s。可以继续问：该行业哪家 ROE 最高 / 哪家估值最便宜 / 哪家增速最快。\n" % top[1]["name"]
            + DISCLAIMER)
    return _plain(text, [u["code"] for u in rows[:4]])


def _rule_answer(question, universe, watchlist, history=None):
    q = (question or "").strip()
    qn = _norm(q)
    if not qn:
        return _plain("请输入你的问题。")
    if not universe:
        return _plain("系统还没有任何公司的数据，请先上传一份年报。")

    # 0) 明确不属于投研范围 / 系统没有接入的数据 —— 直说，不硬答
    if any(k in qn for k in ("天气", "写代码", "写诗", "笑话", "讲故事", "翻译", "编程", "做菜", "菜谱",
                              "旅游", "身高", "几岁")):
        return _plain("抱歉，我是 FinResearch 的投研顾问，只能基于系统内 10 家公司的财报数据回答投研问题，"
                      "这类问题我帮不上忙。\n你可以问我：贵州茅台怎么样 / 对比贵州茅台和五粮液 / ROE 最高的公司。")
    if any(k in qn for k in ("分红", "股息", "派息", "股利", "送转")):
        return _plain("系统目前没有接入分红 / 送转 / 股息率数据，无法回答分红相关的问题。\n"
                      "可以改用已接入的指标：ROE 最高的公司 / 营收增速最快的公司 / 估值最便宜的公司 / 负债率最低的公司。")
    if any(k in qn for k in ("新闻", "公告", "舆情", "利好", "利空", "消息面")):
        return _plain("系统没有接入新闻 / 公告 / 舆情数据，不能对消息面作判断；我只能基于已披露的财务数据回答。"
                      "可以问：贵州茅台有哪些风险 / 对比贵州茅台和五粮液 / ROE 最高的公司。")
    if any(k in qn for k in ("美股", "港股", "纳斯达克")):
        return _plain("系统目前只覆盖 A 股的 10 家公司（食品饮料、家电、医药、新能源电池），没有美股 / 港股数据。")

    # 1) 礼貌用语 / 问候 / 能力
    if qn in ("谢谢", "谢谢你", "谢啦", "感谢", "多谢", "thanks", "thankyou", "manythanks", "thx"):
        return _plain("不客气！如果还想了解哪家公司、哪个指标，或者需要对比 / 筛选，随时问我。")
    if len(qn) <= 10 and any(qn.startswith(g) for g in GREETS):
        return _plain("你好！我是 FinResearch 的 AI 投研顾问，系统里有 10 家公司的最新财报数据。\n"
                      "你可以直接问我：给我推荐三只股票 / 贵州茅台怎么样 / 对比贵州茅台和五粮液 / ROE 最高的公司。")
    if any(k in qn for k in HELP_WORDS):
        return _plain(HELP_TEXT)

    # 2) 自选
    if "自选" in qn or "我的关注" in qn:
        if not watchlist:
            return _plain("你还没有自选股。可以在公司页面右上角点「☆ 自选」添加，或直接问我「给我推荐三只股票」。")
        rows = [u for u in universe if u["code"] in watchlist]
        rows.sort(key=lambda u: -(u.get("roe") if u.get("roe") is not None else -1e9))
        text = "你的自选股（按 ROE 从高到低）：\n" + "\n".join(
            "· " + _fmt_row(u) + ("，评级 " + u["rating"] if u.get("rating") else "") for u in rows[:6])
        return _plain(text + "\n" + DISCLAIMER, [r["code"] for r in rows[:4]])

    # 3) 识别公司 / 行业
    mention = [u for u in universe if _mentioned(q, u)]
    # 代词追问："它怎么样 / 这家公司有什么风险" → 沿用上一轮唯一出现的公司
    if not mention and history and any(k in qn for k in ("它", "这家", "那家", "这只", "该股", "该公司")):
        for h in reversed(history):
            if h.get("role") == "assistant":
                names = [u for u in universe if u["name"] in (h.get("content") or "")]
                if len(names) == 1:
                    mention = names
                break
    industry = [] if mention else [u for u in universe if _tag_match(qn, u)]
    if not mention and not industry:
        for gname, codes in GROUPS.items():
            if gname in qn:
                industry = [u for u in universe if u["code"] in codes]
                break

    # 3a) 常见但系统没有收录的公司：给出明确说明，避免“已读乱回”
    if not mention and not industry:
        if "格力" in qn:
            return _plain("系统未收录格力电器的数据；系统内的家电公司是美的集团（000333）和海尔智家（600690）。\n"
                          "可以问：美的集团怎么样 / 对比美的集团和海尔智家。")
        if "比亚迪" in qn or "byd" in qn:
            return _plain("系统未收录比亚迪的数据；系统内的新能源电池公司是宁德时代（300750）。\n可以问：宁德时代怎么样。")

    # 3b) 多家公司 → 对比
    if len(mention) >= 2:
        return _compare_answer(mention[:3])
    # 3b) 单公司 → 画像 + 建议
    if len(mention) == 1:
        return _company_answer(mention[0], qn)

    # 3c) 系统没覆盖的行业
    if not industry:
        for sec in UNCOVERED:
            if sec in qn:
                return _plain("系统目前只覆盖 10 家 A 股公司（食品饮料、家电、医药、新能源电池），"
                              "没有「%s」行业的公司数据。\n可以问这 10 家公司范围内的：ROE 最高的公司 / 估值最便宜的公司 / 给我推荐三只股票。" % sec)
        for kw in ("大盘", "指数", "A股", "a股", "行情", "市场整体"):
            if kw in qn:
                return _plain("系统展示的是 10 家公司的最新收盘快照（每日更新、当日固定）与月 K 走势，"
                              "不提供大盘指数或实时行情。可以问某家公司：贵州茅台怎么样？或问：给我推荐三只股票。")

    pool = industry if industry else universe
    scope = "该主题内 %d 家公司，" % len(pool) if industry else "系统内 10 家公司，"

    # 4) 条件筛选
    for key, words, desc, field, reverse in CRITERIA:
        if any(w in qn for w in words):
            return _criteria_answer(pool, desc, field, reverse, scope)

    # 5) 推荐 / 选股
    longterm = any(k in qn for k in ("长期投资", "长期持有", "价值投资", "长线", "定投"))
    if longterm or any(w in qn for w in RECO_WORDS) or any(k in qn for k in ("选哪只", "选哪家", "哪只", "哪家")):
        res = _reco_answer(pool, longterm=longterm)
        if industry:
            res["answer"] = "（在该主题 %d 家公司范围内）\n" % len(pool) + res["answer"]
        return res

    # 6) 仅提到行业 → 行业公司列表
    if industry:
        return _industry_answer(industry)

    # 7) 概览
    if any(k in qn for k in OVERVIEW_WORDS):
        rows = sorted(universe, key=lambda u: -(u.get("roe") if u.get("roe") is not None else -1e9))
        text = "系统内 10 家公司（按 ROE 从高到低）：\n" + "\n".join("· " + _fmt_row(u) for u in rows)
        return _plain(text + "\n" + DISCLAIMER, [u["code"] for u in rows[:4]])

    # 8) “怎么看 / 如何分析”类方法论问题
    if any(k in qn for k in ("怎么看", "如何看", "怎么分析", "如何分析", "怎么判断", "怎么看一家", "好不好", "看什么")):
        return _plain("看一家公司可以从四个维度入手：\n"
                      "· 成长性：营业收入 / 净利润增速\n"
                      "· 盈利能力：毛利率、净利率、ROE（可再用杜邦拆成净利率 × 周转率 × 权益乘数）\n"
                      "· 财务结构：资产负债率、经营现金流 / 净利润\n"
                      "· 估值：PE、PB、DCF，和同行业公司比较\n\n"
                      "本系统可以直接帮你筛：哪家增长最快 / ROE 最高的公司 / 稳健的公司 / 估值最便宜的公司；"
                      "或指定一家公司，问“贵州茅台怎么样”。")

    # 9) 概念题：必须是估值 / 财务术语，且检索命中达到阈值，才用知识库
    if _has_kb_term(qn) or knowledge.is_concept_question(q):
        kb = knowledge.retrieve(q, limit=2)
        if kb and kb[0].get("score", 0) >= 0.25:
            top = kb[0]
            return _plain(top["content"], [], [{"title": top["title"], "category": top["category"]}])

    # 10) 兜底：明确说没理解，给示例；不再乱贴知识库内容
    return _plain("这个问题我暂时没法准确回答——我是投研顾问，只基于系统内 10 家公司的财报数据说话。\n"
                  "你可以把公司名或需求说得更具体一些，例如：\n"
                  "· 贵州茅台怎么样？ / 宁德时代有什么风险？\n"
                  "· 对比贵州茅台和五粮液\n"
                  "· ROE 最高的公司 / 估值最便宜的公司\n"
                  "· 给我推荐三只股票 / 我的自选股怎么样\n"
                  "· WACC 是什么？")


# ---------------------------------------------------------------- 大模型路径
def _llm_answer(question, universe, watchlist, kb, history):
    lines = ["公司数据（最新年报）："]
    for u in universe:
        lines.append("%s %s [%s] 营收增速 %s 净利率 %s ROE %s 负债率 %s PE %s 经营现金流/净利润 %s "
                     "评级 %s 目标价 %s 现价 %s 逻辑 %s 风险 %s" % (
                         u["name"], u["code"], u.get("industry") or "—", _pct(u.get("revenue_growth")),
                         _pct(u.get("net_margin")), _pct(u.get("roe")), _pct(u.get("debt_ratio")),
                         _num(u.get("pe")), _num(u.get("ocf_to_profit"), 2), u.get("rating") or "—",
                         _num(u.get("target")), _num(u.get("price")),
                         "；".join(u.get("logic") or [])[:140], "；".join(u.get("risks") or [])[:140]))
    lines.append("用户自选股：" + (",".join(watchlist) if watchlist else "无"))
    if kb:
        lines.append("知识库参考：")
        for k in kb:
            lines.append("《%s》%s：%s" % (k["category"], k["title"], k["content"]))
    context = "\n".join(lines)
    prompt = (
        "你是 FinResearch 的 AI 投研顾问。只能使用下面提供的 10 家公司数据与知识库片段回答问题。\n"
        "硬性要求：\n"
        "1) 不得编造数据；引用的数字必须能在给定数据中找到。资料里没有的（如新闻、公告、分红、股价预测）直接说没有这项数据。\n"
        "2) 必须针对用户问题作答，不要答非所问；与这 10 家公司及财务概念无关的问题，直接说明无法回答。\n"
        "3) 可以按用户需求筛选、对比、给出方向性建议，但要说明依据与局限；不要预测短期涨跌。\n"
        "4) 回答用中文，分点、简洁；只输出 JSON：{\"answer\":\"...\",\"sources\":[\"公司代码\"]}\n\n"
        "%s\n\n用户问题：%s" % (context, question))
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
    codes = {u["code"] for u in universe}
    return {"answer": (data.get("answer") or "").strip(),
            "sources": [c for c in (data.get("sources") or []) if isinstance(c, str) and c in codes][:6],
            "model": MODEL_NAME}


def global_answer(question, universe, watchlist, history=None):
    q = question or ""
    qn = _norm(q)
    mention = any(_mentioned(q, u) for u in universe)
    kb = []
    if not mention and (_has_kb_term(qn) or knowledge.is_concept_question(q)):
        kb = knowledge.retrieve(q, limit=2)
        if kb and kb[0].get("score", 0) < 0.25:
            kb = []
    if DEEPSEEK_API_KEY:
        try:
            res = _llm_answer(question, universe, watchlist, kb, history or [])
            if res["answer"]:
                return res
        except Exception:
            pass
    return _rule_answer(question, universe, watchlist, history or [])

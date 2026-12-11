# -*- coding: utf-8 -*-
"""AI 财报解读：优先调用 DeepSeek，失败或未配置时降级为规则引擎。"""
import json
import os
import urllib.request

from .config import DEEPSEEK_API_KEY, DEEPSEEK_URL, MODEL_NAME

SECTION_META = [
    ("quality", "经营质量"),
    ("risk", "风险点"),
    ("focus", "关注问题"),
]


def _pct(v):
    return "%.1f%%" % (v * 100) if v is not None else "—"


def _yi(v):
    return "%.2f 亿元" % (v / 1e8) if v else "—"


def _pick(quotes, start, count=2):
    """从引用池里循环取 count 条，保证每段至少 2 条（池子够时）。"""
    if not quotes:
        return []
    picked = []
    for i in range(count):
        picked.append(quotes[(start + i) % len(quotes)])
    return picked


def rule_sections(company, period, metrics, quotes):
    m = {x["code"]: x["value"] for x in metrics}

    quality = (
        "%(name)s %(period)s 年营业收入 %(rev)s，营收增速 %(rg)s；净利率 %(nm)s，毛利率 %(gm)s。"
        "整体盈利能力%(judge)s，收入端的增长主要看产品结构与渠道结构的变化。"
    ) % {
        "name": company["name"], "period": period,
        "rev": _yi(company.get("_revenue")), "rg": _pct(m.get("revenue_growth")),
        "nm": _pct(m.get("net_margin")), "gm": _pct(m.get("gross_margin")),
        "judge": "处于较高水平" if (m.get("net_margin") or 0) >= 0.3 else "处于中等水平",
    }

    ocf_ratio = m.get("ocf_to_profit")
    risk = (
        "资产负债率 %(dr)s，经营现金流与净利润的比值为 %(ocf)s，%(note)s。"
        "%(growth_note)s"
    ) % {
        "dr": _pct(m.get("debt_ratio")),
        "ocf": ("%.2f 倍" % ocf_ratio) if ocf_ratio else "—",
        "note": "利润的现金含量较好，回款质量与利润基本匹配" if (ocf_ratio or 0) >= 1
                else "利润的现金含量偏弱，需要关注应收与回款节奏",
        "growth_note": ("净利润增速 %s，高于营收增速，费用率有小幅优化空间。"
                        % _pct(m.get("np_growth"))) if (m.get("np_growth") or 0) > 0 else "",
    }

    focus = (
        "建议重点跟踪三件事：一是渠道结构（直销与经销占比）变化对毛利率的影响；"
        "二是合同负债与预收款的变动，它领先反映渠道打款意愿；"
        "三是季度间收入确认节奏，避免把单季波动当成趋势。"
    )

    sections = []
    for idx, (key, title) in enumerate(SECTION_META):
        text = {"quality": quality, "risk": risk, "focus": focus}[key]
        cits = _pick(quotes, idx * 2 if len(quotes) >= 6 else idx)
        sections.append({
            "key": key, "title": title, "text": text,
            "citations": [{"page": c["page"], "quote": c["quote"], "item_id": None} for c in cits],
        })
    return sections


def _llm_sections(company, period, metrics, quotes):
    lines = ["以下是 %s（%s）%s 年的财务指标：" % (company["name"], company["code"], period)]
    for m in metrics:
        unit = "%" if m["unit"] == "%" else m["unit"]
        value = ("%.1f%%" % (m["value"] * 100)) if m["unit"] == "%" else ("%.2f" % m["value"])
        lines.append("- %s：%s%s" % (m["name"], value, unit))
    lines.append("\n可引用的原文片段（编号从 0 开始）：")
    for i, q in enumerate(quotes):
        lines.append("[%d] 第 %s 页：%s" % (i, q["page"], q["quote"]))

    prompt = (
        "你是券商研究员。基于给定指标与原文片段，写三段解读：经营质量、风险点、关注问题。\n"
        "要求：1) 只能用给定数据，不要编造；2) 每段 60～120 字；3) 每段引用 2 条片段，用 citation_ids 给出编号；"
        "4) 只输出 JSON，格式：{\"sections\":[{\"key\":\"quality\",\"title\":\"经营质量\",\"text\":\"...\",\"citation_ids\":[0,1]}]}。\n\n"
        + "\n".join(lines)
    )

    body = json.dumps({
        "model": MODEL_NAME,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }).encode("utf-8")

    req = urllib.request.Request(
        DEEPSEEK_URL, data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + DEEPSEEK_API_KEY},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    content = payload["choices"][0]["message"]["content"]
    data = json.loads(content)
    sections = []
    for sec in data.get("sections", []):
        ids = [i for i in sec.get("citation_ids", []) if isinstance(i, int) and 0 <= i < len(quotes)]
        if len(ids) < 2:
            continue
        sections.append({
            "key": sec.get("key"),
            "title": sec.get("title"),
            "text": sec.get("text", ""),
            "citations": [{"page": quotes[i]["page"], "quote": quotes[i]["quote"], "item_id": None} for i in ids],
        })
    if len(sections) < 3:
        raise ValueError("模型输出段落不足")
    return sections


def build_insight(company, period, metrics, quotes):
    """返回 (sections, model_name)。"""
    if DEEPSEEK_API_KEY:
        try:
            return _llm_sections(company, period, metrics, quotes), MODEL_NAME
        except Exception:
            pass
    return rule_sections(company, period, metrics, quotes), "rule-engine-v1"

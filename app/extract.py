# -*- coding: utf-8 -*-
"""PDF 文本提取与 10 个核心科目抽取（规则 + 页码溯源）。"""
import re

try:
    import pymupdf as fitz
except ImportError:  # 兼容旧版 PyMuPDF
    import fitz

from .errors import ApiError

ITEM_DEFS = [
    ("revenue", "营业收入", "income", ["营业总收入", "营业收入"]),
    ("cost", "营业成本", "income", ["营业总成本", "营业成本"]),
    ("net_profit", "净利润", "income", ["归属于母公司股东的净利润", "归属于母公司所有者的净利润", "净利润"]),
    ("total_assets", "资产总计", "balance", ["资产总计", "资产合计"]),
    ("total_liabilities", "负债合计", "balance", ["负债合计", "负债总计"]),
    ("equity", "所有者权益合计", "balance", ["所有者权益合计", "股东权益合计", "所有者权益（或股东权益）合计"]),
    ("ocf", "经营活动现金流量净额", "cashflow", ["经营活动产生的现金流量净额"]),
    ("cash", "货币资金", "balance", ["货币资金"]),
    ("receivables", "应收账款", "balance", ["应收账款"]),
    ("inventory", "存货", "balance", ["存货"]),
]

NUM = r"(-?\d{1,3}(?:,\d{3})*(?:\.\d+)?|-?\d+(?:\.\d+)?)"
UNIT_FACTOR = {"亿元": 1e8, "万元": 1e4, "千元": 1e3, "元": 1.0}
UNIT_HINT_RE = re.compile(r"单位[：:\s]*([亿万]?元|千元)")


def _parse_number(text: str):
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


def _page_unit(text: str):
    """识别本页「单位：亿元/万元/元」的标注。"""
    m = UNIT_HINT_RE.search(text.replace("\u3000", " ").replace("\xa0", " "))
    if m:
        unit = m.group(1)
        if unit in UNIT_FACTOR:
            return unit
    return None


def _find_value(page_text: str, labels, default_unit=None):
    """在页文本里找「标签 + 数字 + 单位」，返回 (value, unit, confidence, snippet)。"""
    compact = page_text.replace("\u3000", " ").replace("\xa0", " ")
    for label in labels:
        idx = compact.find(label)
        while idx >= 0:
            window = compact[idx: idx + 120]
            m = re.search(re.escape(label) + r"[^0-9\-]{0,14}?" + NUM + r"\s*(亿元|万元|千元|元)?", window)
            if m:
                num = _parse_number(m.group(1))
                if num is not None and (abs(num) > 1 or "." in m.group(1) or "," in m.group(1)):
                    unit = m.group(2) or ""
                    if not unit:
                        # 数字后没写单位：先看标签前 80 字，再退到本页「单位：」标注
                        ctx = compact[max(0, idx - 80): idx]
                        for u in ("亿元", "万元", "千元", "元"):
                            if ("单位：" + u) in ctx or ("单位:" + u) in ctx:
                                unit = u
                                break
                    if not unit and default_unit:
                        unit = default_unit
                    factor = UNIT_FACTOR.get(unit, 1.0)
                    confidence = 0.96 if unit else 0.72
                    return num * factor, (unit or "元"), confidence, window.strip()[:80]
            idx = compact.find(label, idx + len(label))
    return None


def extract_pdf(path: str) -> dict:
    """返回 {pages, items, sentences}。items 为 10 个科目的结构化结果。"""
    try:
        doc = fitz.open(path)
    except Exception:
        raise ApiError(1004, "PDF 解析失败，请确认文件未加密且格式正确")

    pages = []
    units = []
    ocr_pages = []
    ocr_unavailable = False
    for page_no, page in enumerate(doc, start=1):
        text = page.get_text("text")
        # 文本层为空时，尝试 PyMuPDF 自带 OCR 接口（需要本机安装 Tesseract 与 chi_sim 语言包）。
        if len(text.strip()) < 20:
            try:
                textpage = page.get_textpage_ocr(language="chi_sim+eng", dpi=200)
                ocr_text = page.get_text("text", textpage=textpage)
                if len(ocr_text.strip()) > len(text.strip()):
                    text = ocr_text
                    ocr_pages.append(page_no)
            except Exception:
                ocr_unavailable = True
        pages.append(text)
        units.append(_page_unit(text))
    doc.close()

    if not pages:
        raise ApiError(1004, "PDF 中没有可提取的文本")

    full = "\n".join(pages)
    if len(full.strip()) < 50:
        if ocr_unavailable:
            raise ApiError(1004, "扫描件 OCR 未成功；请在本机安装 Tesseract 和 chi_sim 中文语言包，或上传文本层 PDF")
        raise ApiError(1004, "PDF 中没有可提取的文本（可能是空文档或扫描件）")

    # 文档级默认单位：取前 3 页里出现的第一个「单位：」
    doc_unit = next((u for u in units[:3] if u), None)

    items = []
    for item_code, name, statement, labels in ITEM_DEFS:
        found = None
        for page_no, text in enumerate(pages, start=1):
            got = _find_value(text, labels, units[page_no - 1] or doc_unit)
            if got:
                found = (page_no, got)
                break
        if not found:
            continue
        page_no, (value, unit, confidence, snippet) = found
        items.append({
            "item_code": item_code,
            "name": name,
            "statement": statement,
            "value": value,
            "unit": "元",
            "page": page_no,
            "confidence": confidence,
            "source": "rule",
            "snippet": snippet,
        })

    # 供 AI 解读引用：挑含关键词的句子
    sentences = []
    for page_no, text in enumerate(pages, start=1):
        for sent in re.split(r"[。；\n]", text):
            s = sent.strip()
            if 8 <= len(s) <= 80 and any(k in s for k in ("收入", "净利润", "现金流", "合同负债", "毛利", "销量")):
                sentences.append({"page": page_no, "quote": s})
            if len(sentences) >= 12:
                break
        if len(sentences) >= 12:
            break

    return {"pages": len(pages), "items": items, "sentences": sentences, "ocr_pages": ocr_pages}

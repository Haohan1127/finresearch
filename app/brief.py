# -*- coding: utf-8 -*-
"""投研简报 PDF：投资要点 / 估值结论 / 风险提示 / 财务摘要 / AI 解读。

该文件替换原先的“数据摘要”式版式，按研报结构组织内容。
"""
import os
import time

try:
    import pymupdf as fitz
except ImportError:
    import fitz

from .config import BRIEF_DIR

PAGE_W, PAGE_H = 595, 842
MARGIN = 56
BOTTOM = 780

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\Deng.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]


def _find_font():
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            return p
    return None


class _Writer:
    def __init__(self):
        self.fontfile = _find_font()
        self.font = None
        if self.fontfile:
            try:
                self.font = fitz.Font(fontfile=self.fontfile)
            except Exception:
                self.font = None
                self.fontfile = None
        self.doc = fitz.open()
        self.page = None
        self.y = 0
        self.new_page()

    def new_page(self):
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y = 72

    def _w(self, text, size):
        if self.font is not None:
            try:
                return self.font.text_length(text, fontsize=size)
            except Exception:
                pass
        return sum(size if ord(c) > 255 else size * 0.55 for c in text)

    def _wrap(self, text, size, max_width):
        lines, cur = [], ""
        no_leading = "。，、；：）」』】%！？"
        for ch in text:
            trial = cur + ch
            if cur and self._w(trial, size) > max_width:
                if ch in no_leading and len(cur) > 1:
                    cur += ch
                    lines.append(cur)
                    cur = ""
                else:
                    lines.append(cur)
                    cur = ch
            else:
                cur = trial
        if cur:
            lines.append(cur)
        return lines or [""]

    def line(self, text, size=10.5, color=(0, 0, 0), gap=6, indent=0, align="left"):
        max_width = PAGE_W - 2 * MARGIN - indent
        for piece in self._wrap(text, size, max_width):
            if self.y > BOTTOM:
                self.new_page()
            x = (PAGE_W - self._w(piece, size)) / 2 if align == "center" else MARGIN + indent
            kwargs = {"fontname": "cn", "fontsize": size, "color": color}
            if self.fontfile:
                kwargs["fontfile"] = self.fontfile
            else:
                kwargs["fontname"] = "china-s"
            self.page.insert_text((x, self.y), piece, **kwargs)
            self.y += size * 1.7
        self.y += gap

    def rule(self, gap=10):
        if self.y > BOTTOM:
            self.new_page()
        self.page.draw_line(fitz.Point(MARGIN, self.y), fitz.Point(PAGE_W - MARGIN, self.y),
                            color=(0.75, 0.75, 0.75), width=0.8)
        self.y += gap

    def save(self, path):
        try:
            self.doc.subset_fonts()
        except Exception:
            pass
        self.doc.save(path, deflate=True)
        self.doc.close()


def _fmt_metric(m):
    if m["unit"] == "%":
        return "%.1f%%" % (m["value"] * 100)
    return "%.2f %s" % (m["value"], m["unit"])


def build_brief(path, company, period, metrics, sections, revenue, valuation=None, thesis=None, basis=None):
    w = _Writer()
    valuation = valuation or {}
    thesis = thesis or {}

    w.line("投研简报", size=20, gap=2, align="center")
    w.line("%s（%s）· %s" % (company["name"], company["code"], period), size=11,
           color=(0.35, 0.35, 0.35), gap=6 if basis else 10, align="center")
    if basis and "Q" in period:
        w.line("说明：季度报告，估值部分采用 %s 年报数据测算。" % basis, size=8.5,
               color=(0.45, 0.45, 0.45), gap=8, align="center")
    w.rule()

    # 一、投资要点
    w.line("一、投资要点", size=12.5, gap=4)
    rating = thesis.get("rating") or valuation.get("rating") or "暂无评级"
    target = thesis.get("target") or valuation.get("target")
    price = thesis.get("price") or valuation.get("price")
    upside = thesis.get("upside") if thesis.get("upside") is not None else valuation.get("upside")
    line1 = "评级：%s" % rating
    if target:
        line1 += "　目标价：%.2f 元" % target
    if price:
        line1 += "　现价：%.2f 元" % price
    if upside is not None:
        line1 += "　上行空间：%.1f%%" % (upside * 100)
    w.line(line1, size=11, gap=4)
    for item in (thesis.get("logic") or [])[:4]:
        w.line("· " + item, size=9.5, gap=2, indent=6)
    w.y += 4

    # 二、估值结论
    w.line("二、估值结论", size=12.5, gap=4)
    dcf = valuation.get("dcf") or {}
    pe = valuation.get("pe") or {}
    pb = valuation.get("pb") or {}
    w.line("DCF 每股价值：%s　（WACC %.1f%%，增长 %.1f%%，永续 %.1f%%）" % (
        ("%.2f 元" % dcf["value"]) if dcf.get("value") else "—",
        (dcf.get("wacc") or 0) * 100, (dcf.get("g1") or 0) * 100, (dcf.get("g2") or 0) * 100), size=9.5, gap=2)
    if pe.get("values"):
        w.line("PE 法（%d–%d 倍）：%.2f / %.2f / %.2f 元" % (
            pe["band"][0], pe["band"][2], pe["values"][0], pe["values"][1], pe["values"][2]), size=9.5, gap=2)
    if pb.get("values"):
        w.line("PB 法（参考，%.1f–%.1f 倍）：%.2f / %.2f / %.2f 元" % (
            pb["band"][0], pb["band"][2], pb["values"][0], pb["values"][1], pb["values"][2]), size=9.5, gap=2)
    if valuation.get("target"):
        w.line("综合目标价 %.2f 元，对应估值区间 %.2f–%.2f 元。" % (
            valuation["target"], valuation["range"]["low"], valuation["range"]["high"]), size=9.5, gap=2)
    for a in (valuation.get("assumptions") or [])[:3]:
        w.line("说明：" + a, size=8.5, color=(0.45, 0.45, 0.45), gap=1, indent=6)
    w.y += 4

    # 三、风险提示
    w.line("三、风险提示", size=12.5, gap=4)
    for r in (thesis.get("risks") or [])[:4]:
        w.line("· " + r, size=9.5, gap=2, indent=6)
    w.y += 4

    # 四、财务摘要
    w.line("四、财务摘要", size=12.5, gap=4)
    if revenue:
        w.line("营业收入：%.2f 亿元" % (revenue / 1e8), size=9.5, gap=2)
    for m in metrics[:6]:
        w.line("· %s：%s" % (m["name"], _fmt_metric(m)), size=9.5, gap=1)

    # 五、AI 解读
    if sections:
        w.y += 2
        w.line("五、研究与解读", size=12.5, gap=4)
        for sec in sections:
            w.line("（%s）" % sec.get("title", ""), size=10.5, gap=2)
            w.line(sec.get("text", ""), size=9.5, gap=2)
            cits = sec.get("citations") or []
            for c in cits[:2]:
                w.line("· 第 %s 页：%s" % (c.get("page"), c.get("quote")), size=8.5,
                       color=(0.45, 0.45, 0.45), gap=1, indent=10)
            w.y += 3

    w.rule()
    w.line("免责声明：本简报基于公开披露信息与模型测算生成，仅用于研究参考，不构成任何投资建议。"
           "估值结论依赖假设，实际结果可能显著偏离。", size=8.5, color=(0.5, 0.5, 0.5), gap=1)
    w.line("生成时间：%s　·　数据来源：公司定期报告" % time.strftime("%Y-%m-%d %H:%M"), size=8.5,
           color=(0.5, 0.5, 0.5))

    w.save(path)
    return os.path.getsize(path)

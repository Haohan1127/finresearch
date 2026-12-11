# -*- coding: utf-8 -*-
"""投研简报 PDF 生成：优先使用系统黑体（simhei），没有则退回内置 CJK 字体。"""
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
                    # 标点不出现在行首（简单禁则处理）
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
            if align == "center":
                x = (PAGE_W - self._w(piece, size)) / 2
            else:
                x = MARGIN + indent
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


def build_brief(path, company, period, metrics, sections, revenue):
    w = _Writer()

    w.line("投研简报", size=20, gap=2, align="center")
    w.line("%s（%s）· %s 年报" % (company["name"], company["code"], period), size=11,
           color=(0.35, 0.35, 0.35), gap=12, align="center")
    w.rule()

    w.line("一、公司概况", size=12.5, gap=4)
    w.line("所属行业：%s　　市场：%s　　报告期：%s 年" % (company.get("industry", "—"),
                                                company.get("market", "—"), period), size=10)
    if revenue:
        w.line("营业收入：%.2f 亿元" % (revenue / 1e8), size=10)
    w.y += 6

    w.line("二、关键指标", size=12.5, gap=4)
    for m in metrics:
        w.line("· %s：%s" % (m["name"], _fmt_metric(m)), size=10, gap=1)
        w.line("　计算口径：%s" % m["formula"], size=8.5, color=(0.45, 0.45, 0.45), gap=3, indent=8)
    w.y += 4

    w.line("三、AI 解读", size=12.5, gap=4)
    for sec in sections:
        w.line("（%s）" % sec["title"], size=11, gap=2)
        w.line(sec["text"], size=10, gap=3)
        cits = sec.get("citations") or []
        if cits:
            w.line("依据：", size=8.5, color=(0.45, 0.45, 0.45), gap=1, indent=8)
            for c in cits:
                w.line("· 第 %s 页：%s" % (c["page"], c["quote"]), size=8.5,
                       color=(0.45, 0.45, 0.45), gap=1, indent=12)
        else:
            w.line("本段未检索到可引用原文，仅供参考。", size=8.5, color=(0.6, 0.2, 0.2), gap=1, indent=8)
        w.y += 4

    w.rule()
    w.line("免责声明：本简报由系统基于公开披露信息自动生成，仅用于研究参考，不构成任何投资建议。",
           size=8.5, color=(0.5, 0.5, 0.5), gap=1)
    w.line("生成时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"), size=8.5, color=(0.5, 0.5, 0.5))
    w.line("生成方式：DeepSeek 大模型 / 本地规则引擎（未配置 Key 时自动降级）", size=8.5, color=(0.5, 0.5, 0.5))

    w.save(path)
    return os.path.getsize(path)

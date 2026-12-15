# -*- coding: utf-8 -*-
"""RAG 知识库：加载 knowledge/*.md，按问题做轻量检索（字符二元组 + 标题加权）。"""
import os
import re

from .config import BASE_DIR
from .research import _bigrams

KB_DIR = os.path.join(str(BASE_DIR), "knowledge")
_CACHE = None


def _parse_file(path, category):
    text = open(path, encoding="utf-8").read()
    parts = re.split(r"^##\s+", text, flags=re.M)
    chunks = []
    for idx, part in enumerate(parts):
        if idx == 0:
            continue  # 文件头（标题 + 说明）不作为检索分块
        part = part.strip()
        if not part:
            continue
        lines = part.splitlines()
        title = lines[0].strip().lstrip("#").strip()
        content = "\n".join(lines[1:]).strip()
        if not content:
            continue
        chunks.append({
            "id": "%s-%d" % (category, idx),
            "category": category,
            "title": title,
            "content": content,
        })
    return chunks


def load_chunks():
    """加载并缓存知识库分块（每次进程启动只读一次文件）。"""
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    chunks = []
    if os.path.isdir(KB_DIR):
        for name in sorted(os.listdir(KB_DIR)):
            if name.startswith("_") or not name.lower().endswith(".md"):
                continue
            category = re.sub(r"^\d+[_-]?", "", name[:-3])
            try:
                chunks.extend(_parse_file(os.path.join(KB_DIR, name), category))
            except Exception:
                continue
    _CACHE = chunks
    return chunks


_STOP_PHRASES = ("请问", "帮我", "一下", "是什么", "什么意思", "怎么来的", "怎么来", "是怎么",
                 "怎么算", "怎么计算", "怎么", "如何", "为什么", "什么", "哪些", "哪个", "吗", "呢",
                 "？", "?", "的", "了", "啊", "呀")


def _clean_query(query):
    q = query or ""
    for w in _STOP_PHRASES:
        q = q.replace(w, " ")
    return q.strip()


def retrieve(query, limit=3, min_score=0.08):
    """按问题检索最相关的知识片段；返回 [{id, category, title, content, score}]。"""
    cleaned = _clean_query(query)
    qterms = _bigrams(cleaned) or _bigrams(query)
    if not qterms:
        return []
    ranked = []
    for c in load_chunks():
        text = c["title"] + "\n" + c["content"]
        overlap = qterms & _bigrams(text)
        if not overlap:
            continue
        title_overlap = qterms & _bigrams(c["title"])
        content_ratio = len(overlap) / max(1, len(qterms))
        title_ratio = len(title_overlap) / max(1, len(qterms))
        score = 0.6 * content_ratio + 1.6 * title_ratio + 0.05 * len(title_overlap)
        if score >= min_score:
            ranked.append((score, c))
    ranked.sort(key=lambda x: x[0], reverse=True)
    out = []
    for score, c in ranked[:limit]:
        out.append(dict(c, score=round(score, 3)))
    return out


def is_concept_question(question):
    cues = ("什么是", "是什么", "怎么算", "怎么计算", "怎么算出来", "定义", "含义", "什么意思",
            "如何理解", "区别", "拆解", "怎么得出", "怎么来的", "怎么来", "指什么", "解释一下")
    return any(c in question for c in cues)

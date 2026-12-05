"""由论文字段自动生成 BibTeX。"""
from __future__ import annotations

import re

from sitekit.content import pick

ENTRY_TYPE = {"published": "article", "conference": "inproceedings", "review": "article"}
VENUE_KEY = {"published": "journal", "conference": "booktitle", "review": "journal"}
STOPWORDS = {"a", "an", "the", "on", "of", "for", "and", "in", "with", "to"}


def _first_author_surname(authors: str) -> str:
    first = authors.split(",")[0].strip()
    first = re.sub(r"[†‡*]", "", first)
    parts = [p for p in re.split(r"\s+", first) if p]
    return re.sub(r"[^a-z]", "", (parts[-1] if parts else "anon").lower()) or "anon"


def _first_title_word(title: str) -> str:
    for word in re.findall(r"[A-Za-z]+", title):
        if word.lower() not in STOPWORDS:
            return word.lower()
    return "paper"


def _clean(value: str) -> str:
    """把任意文本压成可安全放进 {…} 的单行值。

    未转义的 `}` 会提前结束字段、`{` 会打开新分组，换行会把一条文献拆成两行——
    三者都会产出非法 BibTeX。这里转义花括号并折叠空白。
    """
    text = " ".join(str(value).split())
    return text.replace("{", "\{").replace("}", "\}")


def bibtex_for(pub: dict) -> str:
    # 手填的 bibtex 优先；link 只是站点跳转用的 URL，不是 BibTeX 字段，故意忽略。
    if str(pub.get("bibtex", "")).strip():
        return str(pub["bibtex"]).strip()

    title = pick(pub.get("title", {}), "en") or pick(pub.get("title", {}), "zh")
    authors = re.sub(r"[†‡*]", "", str(pub.get("authors", "")))
    year = pub.get("year") or ""
    key = f"{_first_author_surname(authors)}{year}{_first_title_word(title)}"
    category = pub.get("category", "published")

    lines = [
        f"@{ENTRY_TYPE.get(category, 'article')}{{{key},",
        f"  title = {{{_clean(title)}}},",
        f"  author = {{{_clean(authors)}}},",
        f"  {VENUE_KEY.get(category, 'journal')} = {{{pick(pub.get('venue', {}), 'en')}}},",
        f"  year = {{{year}}},",
    ]
    if str(pub.get("doi", "")).strip():
        lines.append(f"  doi = {{{_clean(pub['doi'])}}},")
    if str(pub.get("arxiv", "")).strip():
        lines.append(f"  eprint = {{{_clean(pub['arxiv'])}}},")
        # arXiv 条目缺 archivePrefix 时多数文献管理器不会识别为 arXiv 预印本。
        lines.append("  archivePrefix = {arXiv},")
    lines.append("}")
    return "\n".join(lines)

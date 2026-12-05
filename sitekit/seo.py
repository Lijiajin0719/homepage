"""SEO 产物：sitemap、robots、JSON-LD。"""
from __future__ import annotations

import json
from xml.sax.saxutils import escape

from sitekit.content import PAGES, pick


def _pages(content: dict) -> tuple[str, ...]:
    """没有数据支撑的页面不进 sitemap：它们渲染的是空状态，导航里也不出现。"""
    if not content.get("opensource"):
        return tuple(p for p in PAGES if p != "opensource.html")
    return tuple(PAGES)


def _urls(content: dict) -> list[str]:
    base = escape(content["site"]["url"].rstrip("/"))
    pages = _pages(content)
    return [f"{base}/{p}" for p in pages] + [f"{base}/en/{p}" for p in pages]


def sitemap_xml(content: dict) -> str:
    entries = "\n".join(f"  <url><loc>{u}</loc></url>" for u in _urls(content))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"{entries}\n</urlset>\n")


def robots_txt(content: dict) -> str:
    base = content["site"]["url"].rstrip("/")
    return f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n"


def jsonld(content: dict, lang: str) -> str:
    prof = content["profile"]
    person = {
        "@type": "Person",
        "name": pick(prof["name"], lang),
        "jobTitle": pick(prof["title"], lang),
        "affiliation": {"@type": "Organization", "name": pick(prof["affiliation"], lang)},
        "email": prof["email"],
        "url": content["site"]["url"],
        "sameAs": [link["url"] for link in prof["links"]],
        "knowsAbout": [pick(i, lang) for i in content["interests"]],
    }
    papers = []
    for pub in content["publications"]:
        article = {
            "@type": "ScholarlyArticle",
            "headline": pick(pub["title"], lang),
            "author": {"@type": "Person", "name": pub["authors"]},
            "datePublished": str(pub["year"]) if pub.get("year") else "",
        }
        # schema.org 的 publishedIn 期望 PublicationIssue/PublicationVolume 对象，
        # 传字符串不合规；isPartOf + Periodical 才是描述「发表于哪个期刊」的标准写法。
        # venue 为空时输出 {"@type": "Periodical", "name": ""} 是无意义空对象，
        # 所以只在有值时才加 isPartOf。
        venue = pick(pub["venue"], lang)
        if venue:
            article["isPartOf"] = {"@type": "Periodical", "name": venue}
        papers.append(article)
    graph = {"@context": "https://schema.org", "@graph": [person, *papers]}
    # 内联进 <script type="application/ld+json"> 时必须用 JSON 字符串转义封住
    # < > &，否则内容里的 "</script>" 会提前闭合脚本块（XSS）。转义后仍是合法 JSON。
    return (json.dumps(graph, ensure_ascii=False)
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026"))

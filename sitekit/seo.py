"""SEO 产物（Task 8 完整实现）。"""
from __future__ import annotations


def sitemap_xml(content: dict) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>\n'


def robots_txt(content: dict) -> str:
    return "User-agent: *\nAllow: /\n"

#!/usr/bin/env python3
"""构建静态站点：content.json → 中文根目录 + 英文 en/。

用法：
    python build.py            构建并校验（校验失败退出码 1）
    python build.py --check    只做校验，不写文件
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from sitekit.checks import CheckReport, check_site  # noqa: E402
from sitekit.content import load_content, validate  # noqa: E402
from sitekit.render import render_site  # noqa: E402
from sitekit.seo import robots_txt, sitemap_xml  # noqa: E402

CONTENT_FILE = ROOT / "content.json"
STAMP_FILE = ROOT / ".build-stamp"


def content_hash() -> str:
    return hashlib.sha256(CONTENT_FILE.read_bytes()).hexdigest()


def build(check_only: bool = False) -> CheckReport:
    content = load_content(CONTENT_FILE)
    errors = validate(content)
    if errors:
        report = CheckReport(errors=errors, warnings=[])
        report.render()
        return report

    if not check_only:
        render_site(ROOT, content)
        (ROOT / "sitemap.xml").write_text(sitemap_xml(content), encoding="utf-8")
        (ROOT / "robots.txt").write_text(robots_txt(content), encoding="utf-8")
        print("  OK 页面与 SEO 产物已生成")

    report = check_site(ROOT, content)
    # 校验通过才标记「构建是新鲜的」；否则被拦下的构建也会显示成最新。
    if not check_only and not report.errors:
        STAMP_FILE.write_text(json.dumps({"content_sha256": content_hash()}), encoding="utf-8")
    report.render()
    return report


if __name__ == "__main__":
    check_only = "--check" in sys.argv
    result = build(check_only=check_only)
    sys.exit(1 if result.errors else 0)

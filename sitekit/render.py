"""Jinja2 环境与中英两遍渲染。"""
from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

# PAGES 由 sitekit.content 统一定义，在此模块级绑定即构成 re-export：
# `from sitekit.render import PAGES` 保持可用（checks.py 与多个测试依赖这条路径），
# 同时 render 与 sitemap 共用同一份页面清单。
from sitekit.bibtex import bibtex_for
from sitekit.content import PAGES, pick, ui
from sitekit.seo import jsonld

LANG_DIRS = {"zh": "", "en": "en"}

# 仓库自带模板目录：render_site() 的 root 只决定「写到哪里」，
# root 下没有 templates/ 时（测试用的 tmp_path）回退到仓库模板。
REPO_TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


def templates_dir(root: Path) -> Path:
    local = root / "templates"
    return local if local.is_dir() else REPO_TEMPLATES


def make_env(templates_dir: Path) -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.globals["pick"] = pick
    return env


def _context(content: dict, lang: str, page: str) -> dict:
    base = "../" if lang == "en" else ""
    other = "en" if lang == "zh" else "zh"
    other_dir = LANG_DIRS[other]
    return {
        "content": content,
        "lang": lang,
        "base": base,
        "page": page,
        "t": lambda key: ui(content, key, lang),
        "site": content["site"],
        "alt_lang": other,
        # 语言切换链接用相对路径：中文页 → en/<page>，英文页 → ../<page>。
        "alt_url": f"{other_dir}/{page}" if other_dir else f"{base}{page}",
        "jsonld": jsonld(content, lang),
        # 论文页的 BibTeX 面板：模板内逐条调用，不接受用户输入。
        "bibtex": lambda pub: bibtex_for(pub),
    }


def render_site(root: Path, content: dict) -> list[Path]:
    env = make_env(templates_dir(root))
    # 模板需要按「文件是否真的存在」决定是否渲染下载按钮（例如尚不存在的
    # assets/cv.pdf）。以 root 为准判定，渲染到 tmp_path 的测试里同样成立。
    env.globals["asset_exists"] = lambda rel: (root / rel).is_file()
    written: list[Path] = []
    for lang, sub in LANG_DIRS.items():
        out_dir = root / sub if sub else root
        out_dir.mkdir(parents=True, exist_ok=True)
        for page in PAGES:
            html = env.get_template(page).render(**_context(content, lang, page))
            target = out_dir / page
            target.write_text(html, encoding="utf-8")
            written.append(target)
    return written

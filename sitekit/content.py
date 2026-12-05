"""内容加载、校验与双语解析。"""
from __future__ import annotations

import json
import re
from pathlib import Path

LANGS = ("zh", "en")

# 项目约束的 CJK 判定正则（迁移脚本与后续 checks 共用，避免各写一份）。
CJK_RE = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]")

TOP_KEYS = ("site", "ui", "profile", "education", "news", "interests",
            "publications", "research", "achievements", "funding", "opensource")
PUB_CATEGORIES = ("published", "conference", "review")

BILINGUAL_PATHS = (
    "profile.name", "profile.title", "profile.affiliation", "profile.statement",
    "profile.basic", "achievements.patent.title", "achievements.patent.inventors",
    "achievements.conference.desc", "achievements.conference.report",
    "achievements.conference.extra",
)


def load_content(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def pick(field, lang: str) -> str:
    """取指定语言；为空则回退到另一种语言；普通字符串原样返回。"""
    if not isinstance(field, dict):
        return "" if field is None else str(field)
    value = str(field.get(lang, "") or "")
    if value:
        return value
    other = "en" if lang == "zh" else "zh"
    return str(field.get(other, "") or "")


def ui(content: dict, key: str, lang: str) -> str:
    return pick(content.get("ui", {}).get(key, {}), lang) or key


def _is_bilingual(value) -> bool:
    return (isinstance(value, dict)
            and set(value.keys()) <= set(LANGS)
            and all(isinstance(v, str) for v in value.values()))


def validate(content: dict) -> list[str]:
    errors: list[str] = []
    for key in TOP_KEYS:
        if key not in content:
            errors.append(f"缺少顶层字段 {key}")
    if errors:
        return errors

    prof = content["profile"]
    for key in ("name", "title", "affiliation", "avatar", "email"):
        if not prof.get(key):
            errors.append(f"profile.{key} 不能为空")
    for path in BILINGUAL_PATHS:
        node = content
        for part in path.split("."):
            node = node.get(part, {}) if isinstance(node, dict) else {}
        if not _is_bilingual(node):
            errors.append(f"{path} 必须是 {{'zh': str, 'en': str}}")

    seen: set[str] = set()
    for i, pub in enumerate(content["publications"]):
        where = f"publications[{i}]"
        for key in ("id", "category", "title", "authors", "venue"):
            if key not in pub:
                errors.append(f"{where}.{key} 缺失")
        if pub.get("category") not in PUB_CATEGORIES:
            errors.append(f"{where}.category 必须是 {PUB_CATEGORIES} 之一")
        if not isinstance(pub.get("year"), int):
            errors.append(f"{where}.year 必须是整数")
        pid = pub.get("id")
        if pid in seen:
            errors.append(f"{where}.id 重复：{pid}")
        seen.add(pid)

    for i, item in enumerate(content["research"]):
        where = f"research[{i}]"
        for key in ("id", "section", "section_title", "title", "paragraphs"):
            if key not in item:
                errors.append(f"{where}.{key} 缺失")
        if not item.get("paragraphs"):
            errors.append(f"{where}.paragraphs 不能为空")
        rid = item.get("id")
        if rid in seen:
            errors.append(f"{where}.id 重复：{rid}")
        seen.add(rid)

    return errors


def missing_translations(content: dict) -> list[tuple[str, str]]:
    """列出只有一种语言的字段：[(json 路径, 缺失的语言)]。"""
    gaps: list[tuple[str, str]] = []

    def walk(node, path: str) -> None:
        if isinstance(node, dict):
            if _is_bilingual(node) and node:
                for lang in LANGS:
                    if not str(node.get(lang, "")).strip():
                        gaps.append((path, lang))
                return
            for key, value in node.items():
                walk(value, f"{path}.{key}" if path else key)
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{path}[{i}]")

    walk(content, "")
    return gaps

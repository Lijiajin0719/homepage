"""内容加载、校验与双语解析。"""
from __future__ import annotations

import json
import re
from pathlib import Path

LANGS = ("zh", "en")

# 页面清单的唯一来源（渲染、sitemap、产物校验共用）。放在本模块是为了断开
# render ↔ seo 的导入环：两个模块都只依赖 content，谁也不反向依赖对方。
# 本任务不增删页面，清单必须与现有模板一一对应。
PAGES = ("index.html", "publications.html", "research.html",
         "achievements.html", "opensource.html")

# 项目约束的 CJK 判定正则（迁移脚本与后续 checks 共用，避免各写一份）。
CJK_RE = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]")

TOP_KEYS = ("site", "ui", "profile", "education", "news", "interests",
            "publications", "research", "achievements", "funding", "opensource")
PUB_CATEGORIES = ("published", "conference", "review")

BILINGUAL_PATHS = (
    "profile.name", "profile.title", "profile.affiliation", "profile.statement",
    "profile.bio", "profile.basic", "achievements.patent.title",
    "achievements.patent.inventors",
    "achievements.conference.desc", "achievements.conference.report",
    "achievements.conference.extra",
)

# 存储型 XSS 的数据边界：模板把 URL 直接写进 href，Jinja autoescape 只转义
# HTML 字符、不防协议型载荷（javascript: / data: / vbscript:），所以在这里
# 统一把协议白名单卡死。checks.SKIP_PREFIX 放行伪协议是为了不误报「文件不
# 存在」，那是链接存在性校验的合理豁免，与本处的安全校验互不冲突。
URL_SCHEME_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9+.\-]*)\s*:")
ALLOWED_URL_SCHEMES = ("http", "https")
# mailto: 只在个人主页的外链里合法（社交/联系入口），其余字段一律拒绝。
MAILTO_SCHEME = "mailto"


def _check_url(errors: list[str], path: str, value, allow_mailto: bool = False) -> None:
    """校验单个 URL 字段的协议；空串视为「未填」，合法放行。"""
    if value is None:
        return
    if not isinstance(value, str):
        errors.append(f"{path} 必须是字符串，实际是 {type(value).__name__}")
        return
    if not value.strip():
        return
    match = URL_SCHEME_RE.match(value)
    scheme = match.group(1).lower() if match else ""
    allowed = ALLOWED_URL_SCHEMES + ((MAILTO_SCHEME,) if allow_mailto else ())
    if scheme not in allowed:
        errors.append(
            f"{path} 协议不合法：{scheme or '（无协议）'}"
            f"（只允许 {' / '.join(allowed)}）"
        )


# 相对路径字段（publications[].pdf）的专用校验：模板写成
# `<a href="{{ base }}{{ pub.pdf }}">`，中文页 base 为空串，因此这里必须把
# 「能被浏览器还原成协议或绝对地址」的写法全部显式拒掉。
# 注意不能复用 _check_url：它是协议白名单（默认拒绝），会把合法的
# `assets/papers/x.pdf` 判成「协议不合法：（无协议）」。
RELPATH_STRIP_RE = re.compile(r"[\x00-\x20]")
RELPATH_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")


def _check_relpath(errors: list[str], path: str, value) -> None:
    """校验相对路径字段；None / 空串视为「未填」，合法放行。

    与 _check_url 的语义相反：这里默认放行，所以安全完全取决于下面两条
    显式拒绝规则是否覆盖了浏览器实际会接受的全部「非相对」写法。
    """
    if value is None:
        return
    if not isinstance(value, str):
        errors.append(f"{path} 必须是字符串，实际是 {type(value).__name__}")
        return
    if not value.strip():
        return
    # 浏览器解析 URL 前会先剔除 \x00-\x20（控制字符与空白），
    # 不先剔除的话 `java\tscript:alert(1)` 会被还原成 `javascript:alert(1)`。
    cleaned = RELPATH_STRIP_RE.sub("", value)
    if cleaned.startswith(("/", "\\")):
        # 同时覆盖 //evil.com、/\x、\\evil.com；根相对路径在 GitHub Pages 的
        # /homepage/ 子路径部署下必然坏链，所以一并拒绝。
        errors.append(f"{path} 必须是相对路径，不能以 / 或 \\ 开头：{value!r}")
        return
    if RELPATH_SCHEME_RE.match(cleaned):
        errors.append(f"{path} 必须是相对路径，不能带协议或盘符：{value!r}")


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
    # 头像与研究会进 <img src>：不是 href，但同样只接受仓库内相对路径。
    # 不做这步的话，非字符串值会让 check_site 抛 TypeError 变成 500。
    _check_relpath(errors, "profile.avatar", prof.get("avatar"))
    for path in BILINGUAL_PATHS:
        node = content
        for part in path.split("."):
            node = node.get(part, {}) if isinstance(node, dict) else {}
        if not _is_bilingual(node):
            errors.append(f"{path} 必须是 {{'zh': str, 'en': str}}")

    # URL 字段协议白名单（见 URL_SCHEME_RE 上方的说明）。
    site = content.get("site")
    if isinstance(site, dict):
        _check_url(errors, "site.url", site.get("url"))
        if not site.get("url"):
            errors.append("site.url 不能为空：sitemap 与 canonical 都依赖它")
        # 站点字号：首页卡片的标题与正文，范围限制住免得填出离谱的值。
        typo = site.get("typography")
        if isinstance(typo, dict):
            for key, lo, hi in (("cardTitle", 12, 28), ("cardBody", 12, 22),
                                ("newsBody", 12, 20)):
                val = typo.get(key)
                if not isinstance(val, int) or not (lo <= val <= hi):
                    errors.append(f"site.typography.{key} 必须是 {lo}–{hi} 的整数")
        counter = site.get("counter")
        if isinstance(counter, dict):
            endpoint = counter.get("endpoint")
            _check_url(errors, "site.counter.endpoint", endpoint)
            # 计数信标与 /counter/TOTAL.json 都从 endpoint 推导；不以 /count 结尾会
            # 让两者都指向错误地址，而且是静默失败，所以在这里卡住。
            # 只对 http/https 检查：伪协议已经由 _check_url 报错，不再叠一条。
            scheme = URL_SCHEME_RE.match(endpoint) if isinstance(endpoint, str) else None
            if (scheme and scheme.group(1).lower() in ALLOWED_URL_SCHEMES
                    and not endpoint.endswith("/count")):
                errors.append("site.counter.endpoint 必须以 /count 结尾")
            # hits.sh 的路径直接拼进 <img src>，只允许 URL 安全字符。
            hits_path = counter.get("hits_path")
            if hits_path and not re.fullmatch(r"[A-Za-z0-9._/-]+", str(hits_path)):
                errors.append("site.counter.hits_path 只能包含字母、数字与 . _ / -")

    links = prof.get("links")
    if isinstance(links, list):
        for i, link in enumerate(links):
            if isinstance(link, dict):
                _check_url(errors, f"profile.links[{i}].url",
                           link.get("url"), allow_mailto=True)

    opensource = content.get("opensource")
    if isinstance(opensource, list):
        for i, repo in enumerate(opensource):
            if isinstance(repo, dict):
                _check_url(errors, f"opensource[{i}].url", repo.get("url"))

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
        _check_url(errors, f"{where}.code", pub.get("code"))
        _check_url(errors, f"{where}.link", pub.get("link"))
        _check_relpath(errors, f"{where}.pdf", pub.get("pdf"))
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
        _check_relpath(errors, f"{where}.image", item.get("image"))
        rid = item.get("id")
        if rid in seen:
            errors.append(f"{where}.id 重复：{rid}")
        seen.add(rid)

    errors.extend(_research_section_title_errors(content["research"]))

    return errors


def _section_title_signature(value) -> tuple:
    """把 section_title 归一成 (zh, en) 以便逐语言比较。

    非 dict（普通字符串 / None）按「各语言同一个值」展开，这样
    `"S"` 与 `{"zh": "S", "en": "S"}` 渲染结果相同、不会被误判成冲突；
    两条都缺 section_title 时签名相同，也不会重复报（缺失已经报过了）。
    """
    if isinstance(value, dict):
        return tuple(value.get(lang) for lang in LANGS)
    return tuple([value] * len(LANGS))


def _research_section_title_errors(research: list) -> list[str]:
    """Ruling 63：同一 section 下的 section_title 必须逐语言一致。

    research.html 按 section 分组、组标题取组内第一条的 section_title，
    所以组内标题不一致时前台会**静默**显示第一条的标题，没有任何提示。
    """
    errors: list[str] = []
    groups: dict[str, list[int]] = {}
    for i, item in enumerate(research):
        if not isinstance(item, dict):
            continue
        section = item.get("section")
        if isinstance(section, str) and section:
            groups.setdefault(section, []).append(i)

    for section, idxs in groups.items():
        if len(idxs) < 2:  # 只有一条目的 section 不受约束
            continue
        first = idxs[0]
        base = _section_title_signature(research[first].get("section_title"))
        for i in idxs[1:]:
            if _section_title_signature(research[i].get("section_title")) != base:
                errors.append(
                    f"research[{i}].section_title 与 research[{first}] 不一致"
                    f"（同属 section={section}）"
                )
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

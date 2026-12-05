"""构建后校验：产物完整性、英文页 CJK、资源存在性、本地链接、缺失翻译、ui 键完整性。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from sitekit.content import CJK_RE, missing_translations
from sitekit.render import LANG_DIRS, PAGES, templates_dir

# HTML 注释里的引用不是真链接（例如 <!-- <img src="commented-out.png"> -->），
# 解析属性前必须先剥离，否则会误报。
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)

# href/src 的三种写法都要覆盖：双引号、单引号、无引号。
ATTR = re.compile(
    r"""(?:href|src)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""",
    re.IGNORECASE,
)

# 外链与伪协议：不参与本地存在性校验。比较前统一转小写。
SKIP_PREFIX = (
    "http://", "https://", "//",
    "mailto:", "tel:", "sms:",
    "javascript:", "vbscript:", "data:", "about:",
    "#",
)

# 模板里的 t('key') / t("key") 调用
UI_KEY_CALL = re.compile(r"""\bt\(\s*(['"])([^'"]+)\1""")

# 论文 PDF 的体积上限：超过就报错，避免往仓库里塞大文件、拖慢加载。
PDF_MAX_BYTES = 5 * 1024 * 1024

# 顶部导航块。导航链接必须在**本语言目录内**：英文页的 `../index.html`
# 会跳到中文站，用户切到英文后点任意导航又回到中文（曾经就是这样）。
#
# 取**所有** `<nav>` 块，不按 class 过滤：审查者指出，若按 `class="navbar"` 精确匹配，
# 以后给导航加个类（`class="navbar sticky"`）或多加一个导航块，守卫会静默失效，
# 而测试仍然全绿——一条守卫能被无声关掉就等于没有。
NAV_BLOCK = re.compile(r"<nav\b[^>]*>(.*?)</nav>", re.DOTALL | re.IGNORECASE)
# 语言切换按钮是唯一允许跨语言目录的导航链接，先把整个 <a> 剥掉再检查。
# 只认 **class 属性里** 的 lang-toggle token：别的属性里出现这几个字不构成豁免。
LANG_TOGGLE = re.compile(
    r"""<a\b[^>]*\bclass\s*=\s*["'][^"']*\blang-toggle\b[^"']*["'][^>]*>.*?</a>""",
    re.DOTALL | re.IGNORECASE,
)
HREF = re.compile(
    r"""href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""",
    re.IGNORECASE,
)

# 导航里指向这些目录的是资源而不是页面——资源本来就在站点根，跨语言目录是对的
# （例如导航里的「下载 CV」→ ../assets/cv.pdf）。
ASSET_DIRS = ("assets", "css", "js")


def _navbar_hrefs(html: str) -> list[str]:
    body = HTML_COMMENT.sub("", html)
    refs: list[str] = []
    for block in NAV_BLOCK.findall(body):
        for groups in HREF.findall(LANG_TOGGLE.sub("", block)):
            refs.append(next((g for g in groups if g), "").strip())
    return refs


@dataclass
class CheckReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def render(self) -> None:
        for e in self.errors:
            print(f"  ERROR  {e}")
        for w in self.warnings:
            print(f"  WARN   {w}")
        print(f"  校验结果：{len(self.errors)} 个错误，{len(self.warnings)} 个警告")


def _local_refs(html: str) -> list[str]:
    """取出需要校验存在性的本地引用：剥离注释、剔除外链与伪协议。"""
    body = HTML_COMMENT.sub("", html)
    refs: list[str] = []
    for groups in ATTR.findall(body):
        ref = next((g for g in groups if g), "").strip()
        if not ref or ref.lower().startswith(SKIP_PREFIX):
            continue
        refs.append(ref)
    return refs


def _resolve_ref(root: Path, page: Path, ref: str) -> Path | None:
    """把引用解析成磁盘路径；纯锚点/纯查询串返回 None。

    根相对引用（以 `/` 开头）相对**站点根**（check_site 的 root 参数）解析，
    而不是交给 pathlib 当成绝对路径落到盘符根（Windows 上会变成 `E:\\assets\\...`）。
    """
    path = ref.split("#")[0].split("?")[0]
    if not path:
        return None
    if path.startswith("/"):
        return (root / path.lstrip("/")).resolve()
    return (page.parent / path).resolve()


def _allowed_literals(content: dict) -> tuple[str, ...]:
    """英文页上允许出现的 CJK 字面量：content.ui['lang.switch'] 的全部语言值。

    语言切换按钮要显示目标语言名（英文页上的 "中文"），这是唯一合法的
    英文页 CJK 来源。白名单取自数据，不做任何结构化特判（例如跳过
    含 lang-toggle 的行）。
    """
    node = content.get("ui", {}).get("lang.switch", {})
    values = list(node.values()) if isinstance(node, dict) else [node]
    literals = {str(v) for v in values if str(v)}
    return tuple(sorted(literals, key=len, reverse=True))


def check_site(root: Path, content: dict) -> CheckReport:
    report = CheckReport()
    allowed = _allowed_literals(content)

    # 产物完整性守卫：PAGES 的每一页都必须在每个语言目录下存在。
    # 少了这一条，缺失目录（如 en/）会让下面的 glob 空转，整份报告假绿。
    for lang_dir in LANG_DIRS.values():
        base = root / lang_dir if lang_dir else root
        for name in PAGES:
            expected = base / name
            if not expected.is_file():
                rel = expected.relative_to(root).as_posix()
                report.errors.append(f"缺少构建产物：{rel}")

    for lang, lang_dir in LANG_DIRS.items():
        base = root / lang_dir if lang_dir else root
        for page in sorted(base.glob("*.html")):
            html = page.read_text(encoding="utf-8")
            rel = page.relative_to(root).as_posix()

            if lang == "en":
                for i, line in enumerate(html.splitlines(), 1):
                    residue = line
                    for literal in allowed:
                        residue = residue.replace(literal, "")
                    if CJK_RE.search(residue):
                        report.errors.append(f"{rel}:{i} 英文页出现 CJK 字符：{line.strip()[:80]}")

            for ref in _local_refs(html):
                target = _resolve_ref(root, page, ref)
                if target is not None and not target.exists():
                    report.errors.append(f"{rel} 引用了不存在的本地文件：{ref}")

            # 导航链接不得跨语言目录（否则英文页点导航会回到中文）。
            # page.parent 必须先 resolve：_resolve_ref 返回的是 .resolve() 后的路径，
            # 拿它跟未解析的 page.parent 比，在符号链接/junction 检出或 macOS 的
            # /var → /private/var 下会把每一条导航链接都误报成错误。
            here = page.parent.resolve()
            for ref in _navbar_hrefs(html):
                if ref.lower().startswith(SKIP_PREFIX):
                    continue
                # 先按浏览器的规则解码一次（%2f 也算路径分隔符），否则
                # `..%2fpublications.html` 会绕过守卫。
                target = _resolve_ref(root, page, unquote(ref))
                if target is None or target.parent == here:
                    continue
                if any(target.is_relative_to((root / d).resolve()) for d in ASSET_DIRS):
                    continue
                report.errors.append(f"{rel} 的导航链接离开了本语言目录：{ref}")

    for item in content.get("research", []):
        image = item.get("image")
        if image and not (root / image).exists():
            report.errors.append(f"research[{item.get('id')}].image 不存在：{image}")

    # 论文 PDF：路径合法性由 validate() 的 _check_relpath 管，这里管「文件真的在」
    # 与「别把几十兆塞进仓库 / 拖慢首屏」。留空是正常状态（当前 7 篇都没有公开 PDF）。
    for pub in content.get("publications", []):
        pdf = pub.get("pdf")
        if not pdf:
            continue
        target = root / pdf
        if not target.is_file():
            report.errors.append(f"publications[{pub.get('id')}].pdf 不存在：{pdf}")
        elif target.stat().st_size > PDF_MAX_BYTES:
            report.errors.append(
                f"publications[{pub.get('id')}].pdf 超过 5MB：{pdf}")

    avatar = content.get("profile", {}).get("avatar")
    if avatar and not (root / avatar).exists():
        report.errors.append(f"profile.avatar 不存在：{avatar}")

    known_ui = set(content.get("ui", {}))
    for tpl in sorted(templates_dir(root).glob("*.html")):
        for _, key in UI_KEY_CALL.findall(tpl.read_text(encoding="utf-8")):
            if key not in known_ui:
                report.errors.append(f"templates/{tpl.name} 引用了不存在的 ui 键：{key}")

    for path, lang in missing_translations(content):
        report.warnings.append(f"缺失翻译：{path} 缺 {lang}")

    return report

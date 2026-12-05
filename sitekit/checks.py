"""构建后校验：英文页 CJK、资源存在性、本地链接、缺失翻译、ui 键完整性。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from sitekit.content import missing_translations

CJK = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]")
ATTR = re.compile(r'(?:href|src)="([^"]+)"')
SKIP_PREFIX = ("http://", "https://", "mailto:", "tel:", "#", "data:", "//")

# 模板里的 t('key') / t("key") 调用
UI_KEY_CALL = re.compile(r"""\bt\(\s*(['"])([^'"]+)\1""")

# root 下没有 templates/ 时（测试用的 tmp_path）回退到仓库模板。
REPO_TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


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
    return [m for m in ATTR.findall(html) if not m.startswith(SKIP_PREFIX)]


def _templates_dir(root: Path) -> Path:
    local = root / "templates"
    return local if local.is_dir() else REPO_TEMPLATES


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

    for lang_dir, lang in (("", "zh"), ("en", "en")):
        base = root / lang_dir if lang_dir else root
        for page in sorted(base.glob("*.html")):
            html = page.read_text(encoding="utf-8")
            rel = page.relative_to(root).as_posix()

            if lang == "en":
                for i, line in enumerate(html.splitlines(), 1):
                    residue = line
                    for literal in allowed:
                        residue = residue.replace(literal, "")
                    if CJK.search(residue):
                        report.errors.append(f"{rel}:{i} 英文页出现 CJK 字符：{line.strip()[:80]}")

            for ref in _local_refs(html):
                target = (page.parent / ref.split("#")[0].split("?")[0]).resolve()
                if not target.exists():
                    report.errors.append(f"{rel} 引用了不存在的本地文件：{ref}")

    for item in content.get("research", []):
        image = item.get("image")
        if image and not (root / image).exists():
            report.errors.append(f"research[{item.get('id')}].image 不存在：{image}")

    avatar = content.get("profile", {}).get("avatar")
    if avatar and not (root / avatar).exists():
        report.errors.append(f"profile.avatar 不存在：{avatar}")

    known_ui = set(content.get("ui", {}))
    for tpl in sorted(_templates_dir(root).glob("*.html")):
        for _, key in UI_KEY_CALL.findall(tpl.read_text(encoding="utf-8")):
            if key not in known_ui:
                report.errors.append(f"templates/{tpl.name} 引用了不存在的 ui 键：{key}")

    for path, lang in missing_translations(content):
        report.warnings.append(f"缺失翻译：{path} 缺 {lang}")

    return report

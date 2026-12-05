"""css/style.css 的设计 token 与对比度守卫。"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = (ROOT / "css" / "style.css").read_text(encoding="utf-8")


def _block(selector: str) -> str:
    """取出某个选择器块的内容（从 `{` 到配对的 `}`）。

    不能在全文件里搜第一个 `--text:`：`:root, [data-theme="light"]` 在前、
    `[data-theme="dark"]` 在后，全文件搜索只会拿到 light 的值，
    dark 的对比度就完全没有被测到。按块取色是本测试的意义所在。
    """
    start = CSS.index(selector)
    open_brace = CSS.index("{", start)
    depth = 0
    for i in range(open_brace, len(CSS)):
        if CSS[i] == "{":
            depth += 1
        elif CSS[i] == "}":
            depth -= 1
            if depth == 0:
                return CSS[open_brace:i]
    raise AssertionError(f"{selector} 块没有闭合")


def _hex(block: str, name: str) -> str:
    match = re.search(rf"--{name}:\s*(#[0-9a-fA-F]{{6}})\b", block)
    assert match, f"缺少 --{name}"
    return match.group(1)


def _color(block: str, name: str) -> None:
    """颜色 token 存在性：六位十六进制或 rgb()/rgba() 均算合法。"""
    match = re.search(rf"--{name}:\s*(#[0-9a-fA-F]{{6}}\b|rgba?\()", block)
    assert match, f"缺少 --{name}，或它的值不是颜色"


def _luminance(hex_color: str) -> float:
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _ratio(fg: str, bg: str) -> float:
    a, b = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


LIGHT = '[data-theme="light"]'
DARK = '[data-theme="dark"]'

# 不透明 token：必须是六位十六进制，对比度测试直接取用。
HEX_TOKENS = ("bg", "border", "text", "muted", "accent", "gold",
              "success", "warning", "error")
# 半透明 token：dark 的 --panel 与两个主题的 --accent-soft 按简报就是 rgba()，
# 若强制十六进制，测试会与简报自己的 token 值自相矛盾，因此只要求“是颜色”。
TINT_TOKENS = ("panel", "panel-2", "accent-soft")


def test_required_tokens_exist():
    for block in (LIGHT, DARK):
        content = _block(block)
        for name in HEX_TOKENS:
            _hex(content, name)
        for name in TINT_TOKENS:
            _color(content, name)
    for name in ("space-1", "space-8", "radius-sm", "radius-lg",
                 "fs-xs", "fs-3xl", "shadow-sm", "shadow-lg", "ease-out"):
        assert f"--{name}:" in CSS, f"缺少 --{name}"


def test_dark_theme_contrast_meets_aa():
    block = _block(DARK)
    assert _ratio(_hex(block, "text"), _hex(block, "bg")) >= 4.5
    assert _ratio(_hex(block, "muted"), _hex(block, "bg")) >= 4.5
    assert _ratio(_hex(block, "accent"), _hex(block, "bg")) >= 3.0


def test_light_theme_contrast_meets_aa():
    block = _block(LIGHT)
    assert _ratio(_hex(block, "text"), _hex(block, "bg")) >= 4.5
    assert _ratio(_hex(block, "muted"), _hex(block, "bg")) >= 4.5
    assert _ratio(_hex(block, "accent"), _hex(block, "bg")) >= 3.0


def test_reduced_motion_block_exists():
    assert "@media (prefers-reduced-motion: reduce)" in CSS


def test_no_webfont_or_import():
    assert "@import" not in CSS
    assert "fonts.googleapis" not in CSS

from pathlib import Path

from sitekit.checks import _allowed_literals
from sitekit.content import CJK_RE, load_content
from sitekit.render import PAGES, render_site

ROOT = Path(__file__).resolve().parent.parent

def test_render_site_writes_both_languages(tmp_path):
    content = load_content(ROOT / "content.json")
    written = render_site(tmp_path, content)
    names = {p.relative_to(tmp_path).as_posix() for p in written}
    expected = set(PAGES) | {f"en/{name}" for name in PAGES}
    assert names == expected
    for rel in sorted(expected):
        assert (tmp_path / rel).is_file(), f"缺少构建产物：{rel}"

def test_english_page_has_no_cjk(tmp_path):
    """英文页不得出现 CJK；唯一例外是语言切换链接上的目标语言名。

    白名单与 check_site 同源（content.ui['lang.switch'] 的全部语言值），
    避免这里和构建校验各写一份判定。
    """
    content = load_content(ROOT / "content.json")
    render_site(tmp_path, content)
    text = (tmp_path / "en" / "index.html").read_text(encoding="utf-8")
    for literal in _allowed_literals(content):
        text = text.replace(literal, "")
    assert not CJK_RE.search(text)

def test_lang_switch_link_is_rendered(tmp_path):
    """语言切换是普通链接：中文页指向 en/<page>，英文页指回 ../<page>。

    没有这条守卫时，把按钮整个删掉也能让上面那条 CJK 断言通过。
    """
    content = load_content(ROOT / "content.json")
    render_site(tmp_path, content)
    zh = (tmp_path / "index.html").read_text(encoding="utf-8")
    en = (tmp_path / "en" / "index.html").read_text(encoding="utf-8")
    assert '<a class="lang-toggle" href="en/index.html">' in zh
    assert '<a class="lang-toggle" href="../index.html">' in en

def test_html_is_escaped(tmp_path):
    content = load_content(ROOT / "content.json")
    content["profile"]["name"]["zh"] = '<script>alert(1)</script>'
    render_site(tmp_path, content)
    text = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in text
    assert "&lt;script&gt;" in text

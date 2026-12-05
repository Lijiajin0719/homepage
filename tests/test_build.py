from pathlib import Path
from sitekit.content import load_content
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
    content = load_content(ROOT / "content.json")
    render_site(tmp_path, content)
    import re
    cjk = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]")
    text = (tmp_path / "en" / "index.html").read_text(encoding="utf-8")
    assert not cjk.search(text)

def test_html_is_escaped(tmp_path):
    content = load_content(ROOT / "content.json")
    content["profile"]["name"]["zh"] = '<script>alert(1)</script>'
    render_site(tmp_path, content)
    text = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in text
    assert "&lt;script&gt;" in text

from pathlib import Path
import re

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


_TITLE = re.compile(r"<title>(.*?)</title>", re.DOTALL)
_OG_TITLE = re.compile(r'<meta property="og:title" content="(.*?)">', re.DOTALL)


def test_each_page_has_its_own_title_and_matching_og_title(tmp_path):
    """五个页面的 <title> 必须互不相同（标签页/搜索结果可区分），
    且 og:title 与 <title> 一致——两者一旦分叉，社交分享卡片会和标签页对不上。
    """
    content = load_content(ROOT / "content.json")
    render_site(tmp_path, content)
    titles = {}
    for rel in PAGES:
        for lang_dir in ("", "en/"):
            html = (tmp_path / f"{lang_dir}{rel}").read_text(encoding="utf-8")
            title = _TITLE.search(html).group(1)
            og_title = _OG_TITLE.search(html).group(1)
            assert title == og_title, f"{lang_dir}{rel} 的 og:title 与 <title> 分叉"
            titles[f"{lang_dir}{rel}"] = title

    for prefix in ("", "en/"):
        group = [v for k, v in titles.items() if k.startswith(prefix)]
        assert len(set(group)) == len(group), f"{prefix or 'zh'} 页面标题出现重复：{group}"

    # 首页是「站名 - 姓名」，其余页面是「页面名 - 姓名」；分隔符统一。
    assert titles["index.html"] == "个人主页 - 李佳津"
    assert titles["en/index.html"] == "Academic Portfolio - Jiajin Li"
    for rel in PAGES:
        if rel == "index.html":
            continue
        assert titles[rel].endswith(" - 李佳津"), titles[rel]
        assert titles[f"en/{rel}"].endswith(" - Jiajin Li"), titles[f"en/{rel}"]


def test_counter_hides_goatcounter_when_endpoint_is_empty(tmp_path):
    """端点为空时用 hits.sh 徽章兜底：不出现 GoatCounter 的脚本与占位。"""
    content = load_content(ROOT / "content.json")
    assert content["site"]["counter"]["endpoint"] == ""
    render_site(tmp_path, content)
    for name in PAGES:
        for rel in (name, f"en/{name}"):
            html = (tmp_path / rel).read_text(encoding="utf-8")
            assert "goatcounter" not in html, rel
            assert "gc-total" not in html, rel
            assert "hits.sh/" in html, rel


def test_counter_hidden_when_show_total_off(tmp_path):
    content = load_content(ROOT / "content.json")
    content["site"]["counter"]["show_total"] = False
    render_site(tmp_path, content)
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "footer-counter" not in html
    assert "hits.sh/" not in html


def test_counter_renders_local_script_when_endpoint_is_set(tmp_path):
    """端点非空时必须用仓库内自托管脚本，绝不出现第三方 CDN。"""
    content = load_content(ROOT / "content.json")
    content["site"]["counter"]["endpoint"] = "https://example.goatcounter.com/count"
    render_site(tmp_path, content)
    zh = (tmp_path / "index.html").read_text(encoding="utf-8")
    en = (tmp_path / "en" / "index.html").read_text(encoding="utf-8")
    assert 'data-goatcounter="https://example.goatcounter.com/count"' in zh
    assert 'src="js/vendor/goatcounter.js"' in zh
    assert 'src="../js/vendor/goatcounter.js"' in en
    assert 'id="gc-total"' in zh and 'id="gc-total"' in en
    assert "/counter/TOTAL.json" in zh
    for html in (zh, en):
        assert "gc.zgo.at" not in html


def test_counter_span_requires_show_total_and_endpoint(tmp_path):
    """show_total 关掉时不渲染总数占位，但计数脚本仍在。"""
    content = load_content(ROOT / "content.json")
    content["site"]["counter"]["endpoint"] = "https://example.goatcounter.com/count"
    content["site"]["counter"]["show_total"] = False
    render_site(tmp_path, content)
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert 'id="gc-total"' not in html
    assert "footer-counter" not in html
    assert 'src="js/vendor/goatcounter.js"' in html

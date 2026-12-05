import shutil
from pathlib import Path

import pytest

from sitekit.checks import check_site
from sitekit.content import load_content

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def built_site(tmp_path):
    """把站点渲染到 tmp_path，并物化 check_site 需要的本地资源。

    check_site 会校验本地引用与图片是否存在，而 tmp_path 里既没有 css/、js/，
    也没有 content.json 引用的图片；这里按 content.json 的实际引用把它们物化出来，
    而不是放宽 check_site 的资源存在性校验。
    """
    from sitekit.render import render_site
    content = load_content(ROOT / "content.json")
    render_site(tmp_path, content)
    for name in ("css", "js"):
        shutil.copytree(ROOT / name, tmp_path / name)
    images = [content["profile"].get("avatar")]
    images += [item.get("image") for item in content.get("research", [])]
    # 社交链接的图标由 templates/_icons.html 按 link.icon 渲染成 <img>
    images += ["assets/images/orcid.logo.icon.svg",
               "assets/images/wos-favicon.ico",
               "assets/images/scopus-favicon.ico"]
    for rel in images:
        if not rel:
            continue
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()
    return tmp_path, content


def test_clean_build_has_no_errors(built_site):
    tmp_path, content = built_site
    report = check_site(tmp_path, content)
    assert report.errors == []


def test_cjk_in_english_page_is_error(built_site):
    tmp_path, content = built_site
    page = tmp_path / "en" / "index.html"
    page.write_text(page.read_text(encoding="utf-8") + "<p>中文残留</p>", encoding="utf-8")
    report = check_site(tmp_path, content)
    assert any("CJK" in e for e in report.errors)


def test_missing_image_is_error(built_site):
    tmp_path, content = built_site
    content["profile"]["avatar"] = "assets/images/does-not-exist.jpg"
    report = check_site(tmp_path, content)
    assert any("does-not-exist.jpg" in e for e in report.errors)


def test_broken_local_link_is_error(built_site):
    tmp_path, content = built_site
    page = tmp_path / "index.html"
    page.write_text(page.read_text(encoding="utf-8").replace(
        "</main>", '<a href="nope.html">x</a></main>'), encoding="utf-8")
    report = check_site(tmp_path, content)
    assert any("nope.html" in e for e in report.errors)


def test_missing_translation_is_warning(built_site):
    tmp_path, content = built_site
    content["interests"][0]["en"] = ""
    report = check_site(tmp_path, content)
    assert any("interests[0]" in w for w in report.warnings)


def test_unknown_ui_key_in_template_is_error(built_site):
    """模板里 t() 的键必须在 content['ui'] 里存在，否则页面会直接显示键名。"""
    tmp_path, content = built_site
    tpl = tmp_path / "templates"
    tpl.mkdir(exist_ok=True)
    (tpl / "extra.html").write_text(
        "<p>{{ t('nope.missing') }} {{ t(\"nope.other\") }} {{ t('footer.text') }}</p>",
        encoding="utf-8")
    report = check_site(tmp_path, content)
    assert any("nope.missing" in e for e in report.errors)
    assert any("nope.other" in e for e in report.errors)
    assert not any("footer.text" in e for e in report.errors)


def test_lang_switch_literal_is_allowed_on_english_page(built_site):
    """lang.switch 的全部语言值是英文页唯一允许的 CJK 字面量（数据驱动白名单）。"""
    tmp_path, content = built_site
    page = tmp_path / "en" / "index.html"
    page.write_text(page.read_text(encoding="utf-8") + "<p>中文</p>", encoding="utf-8")
    report = check_site(tmp_path, content)
    assert not any("CJK" in e for e in report.errors)


def test_missing_english_page_is_error(built_site):
    """PAGES 的每一页都必须存在于每个语言目录下，缺 en/research.html 必须是 error。"""
    tmp_path, content = built_site
    (tmp_path / "en" / "research.html").unlink()
    report = check_site(tmp_path, content)
    assert "缺少构建产物：en/research.html" in report.errors
    assert "缺少构建产物：research.html" not in report.errors


def test_page_missing_from_products_is_error(built_site):
    """把一个页面从产物里整个去掉（根目录 + en/）必须报两条 error。

    没有这条守卫时，glob 空转会让整份报告假绿（审查者实测砍掉 PAGES 后 0 error）。
    """
    tmp_path, content = built_site
    (tmp_path / "research.html").unlink()
    (tmp_path / "en" / "research.html").unlink()
    report = check_site(tmp_path, content)
    assert "缺少构建产物：research.html" in report.errors
    assert "缺少构建产物：en/research.html" in report.errors


def test_link_inside_html_comment_is_not_error(built_site):
    """HTML 注释里的引用不是真链接，剥离注释后不得误报。"""
    tmp_path, content = built_site
    page = tmp_path / "index.html"
    page.write_text(
        page.read_text(encoding="utf-8")
        + '\n<!-- <img src="commented-out.png"><a href="commented-out.html">x</a> -->\n',
        encoding="utf-8")
    report = check_site(tmp_path, content)
    assert not any("commented-out" in e for e in report.errors)


def test_pseudo_protocol_href_is_not_error(built_site):
    """javascript: 等伪协议不参与本地存在性校验（大小写不敏感）。"""
    tmp_path, content = built_site
    page = tmp_path / "index.html"
    page.write_text(
        page.read_text(encoding="utf-8")
        + '\n<a href="javascript:void(0)">a</a>'
          '<a href="JavaScript:alert(1)">b</a>'
          '<a href="data:text/html;base64,PHNjcmlwdD4=">c</a>'
          '<a href="tel:+8613800138000">d</a>\n',
        encoding="utf-8")
    report = check_site(tmp_path, content)
    assert report.errors == []


def test_single_quoted_and_unquoted_attrs_are_checked(built_site):
    """单引号与无引号属性同样要参与本地存在性校验。"""
    tmp_path, content = built_site
    page = tmp_path / "index.html"
    page.write_text(
        page.read_text(encoding="utf-8")
        + "\n<a href='nope-single.html'>x</a><img src=nope-unquoted.png>\n",
        encoding="utf-8")
    report = check_site(tmp_path, content)
    assert any("nope-single.html" in e for e in report.errors)
    assert any("nope-unquoted.png" in e for e in report.errors)


def test_root_relative_ref_resolves_against_site_root(built_site):
    """根相对引用（/x）相对站点根解析，而不是盘符根。

    引用写在 en/ 页里：若按 page.parent 拼，会落到 <root>/en/css/...（不存在）；
    若交给 pathlib 当绝对路径，会落到盘符根 E:\\css\\...（同样不存在）。
    """
    tmp_path, content = built_site
    assert (tmp_path / "css" / "style.css").is_file()
    assert not (tmp_path / "en" / "css").exists()
    page = tmp_path / "en" / "index.html"
    page.write_text(
        page.read_text(encoding="utf-8")
        + '\n<img src="/css/style.css"><img src="/css/nope.css">\n',
        encoding="utf-8")
    report = check_site(tmp_path, content)
    assert not any("style.css" in e for e in report.errors)
    assert any("/css/nope.css" in e for e in report.errors)


def test_nav_link_leaving_language_dir_is_error(built_site):
    """英文页的导航链接指到 ../ 就是跳回中文站：英文用户点任意导航都会变中文。"""
    tmp_path, content = built_site
    page = tmp_path / "en" / "index.html"
    html = page.read_text(encoding="utf-8")
    assert '<li><a href="publications.html">' in html
    page.write_text(
        html.replace('<li><a href="publications.html">',
                     '<li><a href="../publications.html">'),
        encoding="utf-8")
    report = check_site(tmp_path, content)
    assert any("离开了本语言目录" in e for e in report.errors)


def test_lang_toggle_may_leave_language_dir(built_site):
    """语言切换按钮是唯一允许跨语言目录的导航链接，不得被上面的守卫误报。"""
    tmp_path, content = built_site
    page = tmp_path / "en" / "index.html"
    assert 'class="lang-toggle" href="../index.html"' in page.read_text(encoding="utf-8")
    report = check_site(tmp_path, content)
    assert not any("lang-toggle" in e for e in report.errors)
    assert not any("离开了本语言目录" in e for e in report.errors)


def test_nav_asset_link_may_leave_language_dir(built_site):
    """导航里的资源链接（如「下载 CV」→ ../assets/cv.pdf）本来就该跨目录。"""
    tmp_path, content = built_site
    page = tmp_path / "en" / "index.html"
    page.write_text(
        page.read_text(encoding="utf-8").replace(
            "</ul>", '<li><a href="../assets/cv.pdf">Download</a></li></ul>', 1),
        encoding="utf-8")
    report = check_site(tmp_path, content)
    assert not any("离开了本语言目录" in e for e in report.errors)


def test_nav_percent_encoded_traversal_is_error(built_site):
    """`..%2f` 也是路径分隔符：不解码就能绕过守卫。"""
    tmp_path, content = built_site
    page = tmp_path / "en" / "index.html"
    page.write_text(
        page.read_text(encoding="utf-8").replace(
            "</ul>", '<li><a href="..%2fpublications.html">x</a></li></ul>', 1),
        encoding="utf-8")
    report = check_site(tmp_path, content)
    assert any("离开了本语言目录" in e for e in report.errors)


def test_nav_guard_survives_an_added_class(built_site):
    """给导航加个类名不得让守卫静默失效（曾经的实现按 class="navbar" 精确匹配）。"""
    tmp_path, content = built_site
    page = tmp_path / "en" / "index.html"
    html = page.read_text(encoding="utf-8")
    html = html.replace('class="navbar"', 'class="navbar sticky"', 1)
    html = html.replace('<li><a href="publications.html">',
                        '<li><a href="../publications.html">', 1)
    page.write_text(html, encoding="utf-8")
    report = check_site(tmp_path, content)
    assert any("离开了本语言目录" in e for e in report.errors)

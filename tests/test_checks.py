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

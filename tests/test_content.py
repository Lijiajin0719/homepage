import json
import re
from pathlib import Path

import pytest

from sitekit.content import (load_content, validate, pick, ui, missing_translations,
                             _check_relpath)

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTENT_JSON = REPO_ROOT / "content.json"

MIN = {
    "site": {"url": "https://example.com/", "counter": {"provider": "goatcounter", "endpoint": "", "show_total": True}},
    "ui": {"nav.home": {"zh": "首页", "en": "Home"}},
    "profile": {"name": {"zh": "甲", "en": "A"}, "title": {"zh": "T", "en": "T"},
                "affiliation": {"zh": "X", "en": "X"}, "avatar": "a.jpg",
                "statement": {"zh": "", "en": ""}, "email": "a@b.c", "phone": "1",
                "basic": {"zh": "", "en": ""}, "links": [], "stats": []},
    "education": [], "news": [], "interests": [], "funding": [], "opensource": [],
    "publications": [], "research": [],
    "achievements": {"competitions": [], "patent": {"title": {"zh": "", "en": ""}, "number": "",
                                                    "inventors": {"zh": "", "en": ""}},
                     "software": [], "conference": {"desc": {"zh": "", "en": ""},
                                                    "report": {"zh": "", "en": ""},
                                                    "extra": {"zh": "", "en": ""}}},
}


def _pub(**overrides) -> dict:
    pub = {"id": "p1", "year": 2025, "category": "published",
           "title": {"zh": "", "en": "T"}, "authors": "A",
           "venue": {"zh": "", "en": ""}, "badges": []}
    pub.update(overrides)
    return pub


def _research(**overrides) -> dict:
    item = {"id": "r1", "section": "section-a",
            "section_title": {"zh": "S", "en": "S"},
            "title": {"zh": "T", "en": "T"},
            "paragraphs": [{"label": {"zh": "背景：", "en": "Background:"},
                            "text": {"zh": "x", "en": "x"}}]}
    item.update(overrides)
    return item


# ---- 仓库 content.json 的已知有意留空（不算漏译）----
#   education[N].note        —— v1 里根本没有对应数据，填占位文案会在页面上显示假信息
#   publications[N].title.zh —— 论文标题本身是英文，中文页显示英文标题是学术主页惯例
_EDUCATION_NOTE = re.compile(r"education\[\d+\]\.note")
_PUB_TITLE = re.compile(r"publications\[\d+\]\.title")


def _is_known_gap(gap: tuple[str, str]) -> bool:
    path, lang = gap
    if _EDUCATION_NOTE.fullmatch(path):
        return True
    return lang == "zh" and _PUB_TITLE.fullmatch(path) is not None


# ---------- load_content ----------

def test_load_content_reads_valid_json(tmp_path):
    path = tmp_path / "content.json"
    payload = {"site": {"url": "https://example.com/"}, "ui": {}}
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    assert load_content(path) == payload


def test_load_content_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_content(tmp_path / "does-not-exist.json")


def test_load_content_invalid_json_raises(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        load_content(path)


# ---------- pick / ui ----------

def test_pick_falls_back_to_other_language():
    assert pick({"zh": "中文", "en": ""}, "en") == "中文"
    assert pick({"zh": "", "en": "English"}, "zh") == "English"

def test_pick_plain_string_passthrough():
    assert pick("plain", "en") == "plain"

def test_ui_missing_key_returns_key():
    assert ui(MIN, "nav.nope", "zh") == "nav.nope"


# ---------- validate ----------
# 断言只依赖「错误条数」与「字段路径」，不耦合错误文案。

def test_validate_accepts_minimal():
    assert validate(MIN) == []

def test_validate_rejects_bad_category():
    errors = validate({**MIN, "publications": [_pub(category="bogus")]})
    assert len(errors) == 1
    assert "publications[0]" in errors[0]

def test_validate_rejects_duplicate_ids():
    errors = validate({**MIN, "publications": [_pub(), _pub()]})
    assert len(errors) == 1
    assert "publications[1]" in errors[0]

def test_validate_rejects_non_integer_year():
    errors = validate({**MIN, "publications": [_pub(year="2025")]})
    assert len(errors) == 1
    assert "publications[0]" in errors[0]

def test_validate_reports_missing_top_level_key():
    bad = {key: value for key, value in MIN.items() if key != "funding"}
    errors = validate(bad)
    assert len(errors) == 1
    assert "funding" in errors[0]

def test_validate_reports_research_missing_field():
    item = _research()
    del item["section_title"]
    errors = validate({**MIN, "research": [item]})
    assert len(errors) == 1
    assert "research[0]" in errors[0]

def test_validate_rejects_empty_research_paragraphs():
    errors = validate({**MIN, "research": [_research(paragraphs=[])]})
    assert len(errors) == 1
    assert "research[0]" in errors[0]


# ---------- research[].section_title 同组一致性（Ruling 63） ----------
# research.html 按 section 分组、组标题取组内第一条的 section_title，
# 所以组内标题不一致时前台会静默显示第一条的标题，必须在数据边界拦住。

def _research_group(titles, section="section-a", prefix="a"):
    return [_research(id=f"{prefix}{i}", section=section,
                      section_title={"zh": zh, "en": en})
            for i, (zh, en) in enumerate(titles)]


def test_validate_accepts_consistent_section_titles():
    items = _research_group([("甲", "A"), ("甲", "A"), ("甲", "A")])
    assert validate({**MIN, "research": items}) == []


def test_validate_rejects_inconsistent_section_title_en():
    items = _research_group([("甲", "A"), ("甲", "B")])
    errors = validate({**MIN, "research": items})
    assert len(errors) == 1
    assert "section_title" in errors[0]
    assert "section-a" in errors[0]
    assert "research[1]" in errors[0] and "research[0]" in errors[0]


def test_validate_rejects_inconsistent_section_title_zh():
    items = _research_group([("甲", "A"), ("乙", "A")])
    errors = validate({**MIN, "research": items})
    assert len(errors) == 1
    assert "section_title" in errors[0]
    assert "section-a" in errors[0]


def test_validate_reports_one_error_per_conflicting_pair():
    items = _research_group([("甲", "A"), ("乙", "B"), ("丙", "C")])
    errors = validate({**MIN, "research": items})
    assert len(errors) == 2
    assert all("section-a" in e for e in errors)


def test_validate_allows_single_item_section():
    items = _research_group([("甲", "A")]) + [
        _research(id="r9", section="section-b", section_title={"zh": "乙", "en": "B"})]
    assert validate({**MIN, "research": items}) == []


def test_validate_allows_different_titles_in_different_sections():
    items = _research_group([("甲", "A"), ("甲", "A")], section="section-a", prefix="a") + \
        _research_group([("乙", "B"), ("乙", "B")], section="section-b", prefix="b")
    assert validate({**MIN, "research": items}) == []


def test_validate_section_title_consistency_survives_missing_section():
    """section 缺失时已有「缺失」错误，一致性检查不能因分组键为 None 再报一条。"""
    item = _research()
    del item["section"]
    errors = validate({**MIN, "research": [item, dict(item, id="r2")]})
    assert len(errors) == 2
    assert all("section 缺失" in e for e in errors)


# ---------- URL 协议白名单（存储型 XSS 的数据边界） ----------
# 模板把 URL 直接写进 href，autoescape 不防协议型载荷，只能在数据边界拦。

URL_FIELDS = ("site.url", "site.counter.endpoint", "profile.links[0].url",
              "publications[0].code", "opensource[0].url")


def _content_with_url(field: str, value) -> dict:
    content = json.loads(json.dumps(MIN))
    if field == "site.url":
        content["site"]["url"] = value
    elif field == "site.counter.endpoint":
        content["site"]["counter"]["endpoint"] = value
    elif field == "profile.links[0].url":
        content["profile"]["links"] = [{"id": "x", "label": "X", "url": value}]
    elif field == "publications[0].code":
        content["publications"] = [_pub(code=value)]
    elif field == "opensource[0].url":
        content["opensource"] = [{"id": "o1", "name": "N", "url": value}]
    else:  # pragma: no cover - 守卫：字段清单与实现必须同步
        raise AssertionError(f"未登记的 URL 字段：{field}")
    return content


@pytest.mark.parametrize("field", URL_FIELDS)
def test_validate_rejects_javascript_url(field):
    errors = validate(_content_with_url(field, "javascript:alert(1)"))
    assert len(errors) == 1
    assert field in errors[0]
    assert "javascript" in errors[0].lower()


@pytest.mark.parametrize("field", URL_FIELDS)
def test_validate_rejects_data_url(field):
    errors = validate(_content_with_url(field, "data:text/html,<script>alert(1)</script>"))
    assert len(errors) == 1
    assert field in errors[0]
    assert "data" in errors[0].lower()


@pytest.mark.parametrize("field", URL_FIELDS)
def test_validate_accepts_https_url(field):
    # counter endpoint 还必须是 GoatCounter 的 /count 地址。
    valid = "https://example.com/count" if field == "site.counter.endpoint" else "https://example.com"
    assert validate(_content_with_url(field, valid)) == []


def test_validate_requires_counter_endpoint_to_end_with_count():
    errors = validate(_content_with_url("site.counter.endpoint", "https://x.goatcounter.com"))
    assert len(errors) == 1
    assert "/count" in errors[0]


def test_validate_accepts_counter_endpoint_with_count():
    assert validate(
        _content_with_url("site.counter.endpoint", "https://x.goatcounter.com/count")) == []


@pytest.mark.parametrize("field", [f for f in URL_FIELDS if f != "site.url"])
def test_validate_accepts_empty_url(field):
    assert validate(_content_with_url(field, "")) == []


def test_validate_requires_site_url():
    """site.url 是 sitemap 与 canonical 的基址，不能为空。"""
    errors = validate(_content_with_url("site.url", ""))
    assert len(errors) == 1
    assert "site.url" in errors[0]


def test_validate_accepts_mailto_in_profile_links():
    assert validate(_content_with_url("profile.links[0].url", "mailto:a@b.c")) == []


@pytest.mark.parametrize("field", [f for f in URL_FIELDS if f != "profile.links[0].url"])
def test_validate_rejects_mailto_outside_profile_links(field):
    """mailto: 只在 profile.links[].url 里合法（联系入口），其余字段一律拒绝。"""
    errors = validate(_content_with_url(field, "mailto:a@b.c"))
    assert len(errors) == 1
    assert field in errors[0]
    assert "mailto" in errors[0].lower()


# ---------- publications[].pdf 的相对路径校验 ----------
# 阶段三模板是 `<a href="{{ base }}{{ pub.pdf }}">`，中文页 base 为空串，
# 所以 `javascript:alert(1)` 就是可点击的存储型 XSS。
# _check_url 是协议白名单（默认拒绝），会把合法的 `assets/papers/a.pdf` 判成
# 「协议不合法：（无协议）」，所以相对路径必须用默认放行的 _check_relpath，
# 并由它自己把「像协议 / 绝对地址的东西」全部显式拒掉。

PDF_REJECT = (
    "javascript:alert(1)",
    "data:text/html;base64,PHNjcmlwdD4=",
    "vbscript:msgbox(1)",
    "java\tscript:alert(1)",      # 制表符混淆：浏览器剔除 \x00-\x20 后还原成 javascript:
    "//evil.com/x.pdf",
    "/abs/x.pdf",
    r"\\evil.com\x.pdf",
    r"C:\Windows\x.pdf",
)

PDF_ACCEPT = ("assets/papers/a.pdf", "papers/a.pdf", "", None)


@pytest.mark.parametrize("value", PDF_REJECT)
def test_check_relpath_rejects_dangerous_value(value):
    errors: list[str] = []
    _check_relpath(errors, "publications[0].pdf", value)
    assert len(errors) == 1
    assert "publications[0].pdf" in errors[0]


@pytest.mark.parametrize("value", PDF_ACCEPT)
def test_check_relpath_accepts_relative_or_empty(value):
    errors: list[str] = []
    _check_relpath(errors, "publications[0].pdf", value)
    assert errors == []


def test_check_relpath_rejects_non_string():
    errors: list[str] = []
    _check_relpath(errors, "publications[0].pdf", 123)
    assert len(errors) == 1
    assert "publications[0].pdf" in errors[0]
    assert "int" in errors[0]


@pytest.mark.parametrize("value", PDF_REJECT)
def test_validate_rejects_dangerous_pdf(value):
    errors = validate({**MIN, "publications": [_pub(pdf=value)]})
    assert len(errors) == 1
    assert "publications[0].pdf" in errors[0]


@pytest.mark.parametrize("value", PDF_ACCEPT)
def test_validate_accepts_relative_or_empty_pdf(value):
    assert validate({**MIN, "publications": [_pub(pdf=value)]}) == []


def test_validate_rejects_javascript_pdf():
    """简报点名的回归：`publications[0].pdf = javascript:alert(1)` 必须被 validate() 拦下。"""
    errors = validate({**MIN, "publications": [_pub(pdf="javascript:alert(1)")]})
    assert errors, "publications[0].pdf 的 javascript: 载荷没有被任何校验拦住"
    assert any("publications[0].pdf" in e for e in errors)


# ---------- missing_translations ----------

def test_missing_translations_reports_empty_side():
    bad = {**MIN, "interests": [{"zh": "图像分割", "en": ""}]}
    assert ("interests[0]", "en") in missing_translations(bad)


# ---------- 迁移产物回归 ----------

def test_repo_content_json_passes_validate():
    assert validate(load_content(CONTENT_JSON)) == []


def test_repo_content_json_section_title_mismatch_is_reported():
    """简报点名的回归：把同组第一条的 section_title.en 改掉，必须报出 section 名。"""
    content = load_content(CONTENT_JSON)
    counts: dict[str, int] = {}
    for item in content["research"]:
        counts[item["section"]] = counts.get(item["section"], 0) + 1
    section = next(name for name, n in counts.items() if n >= 2)
    idxs = [i for i, item in enumerate(content["research"]) if item["section"] == section]
    content["research"][idxs[0]]["section_title"]["en"] = "__mismatch__"
    errors = validate(content)
    assert any("section_title" in e and section in e for e in errors), errors

def test_repo_content_json_gaps_are_all_intentional():
    gaps = missing_translations(load_content(CONTENT_JSON))
    unexpected = [gap for gap in gaps if not _is_known_gap(gap)]
    assert unexpected == [], f"content.json 出现未登记的缺失翻译：{unexpected}"

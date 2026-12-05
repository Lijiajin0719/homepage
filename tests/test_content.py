from pathlib import Path
from sitekit.content import load_content, validate, pick, ui, missing_translations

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

def test_pick_falls_back_to_other_language():
    assert pick({"zh": "中文", "en": ""}, "en") == "中文"
    assert pick({"zh": "", "en": "English"}, "zh") == "English"

def test_pick_plain_string_passthrough():
    assert pick("plain", "en") == "plain"

def test_ui_missing_key_returns_key():
    assert ui(MIN, "nav.nope", "zh") == "nav.nope"

def test_validate_accepts_minimal():
    assert validate(MIN) == []

def test_validate_rejects_bad_category():
    bad = {**MIN, "publications": [{"id": "p1", "year": 2025, "category": "bogus",
                                    "title": {"zh": "", "en": "T"}, "authors": "A",
                                    "venue": {"zh": "", "en": ""}, "badges": []}]}
    assert any("category" in e for e in validate(bad))

def test_validate_rejects_duplicate_ids():
    pub = {"id": "p1", "year": 2025, "category": "published", "title": {"zh": "", "en": "T"},
           "authors": "A", "venue": {"zh": "", "en": ""}, "badges": []}
    bad = {**MIN, "publications": [pub, dict(pub)]}
    assert any("重复" in e for e in validate(bad))

def test_missing_translations_reports_empty_side():
    bad = {**MIN, "interests": [{"zh": "图像分割", "en": ""}]}
    assert ("interests[0]", "en") in missing_translations(bad)

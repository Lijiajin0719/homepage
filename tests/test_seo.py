from pathlib import Path
from sitekit.content import load_content
from sitekit.seo import sitemap_xml, robots_txt, jsonld

ROOT = Path(__file__).resolve().parent.parent
CONTENT = load_content(ROOT / "content.json")


def test_sitemap_lists_both_languages():
    xml = sitemap_xml(CONTENT)
    assert "<loc>https://lijiajin0719.github.io/homepage/index.html</loc>" in xml
    assert "<loc>https://lijiajin0719.github.io/homepage/en/index.html</loc>" in xml


def test_robots_points_to_sitemap():
    assert "Sitemap: https://lijiajin0719.github.io/homepage/sitemap.xml" in robots_txt(CONTENT)


def test_jsonld_person_has_sameas():
    import json
    data = json.loads(jsonld(CONTENT, "en"))
    person = data["@graph"][0]
    assert person["@type"] == "Person"
    assert any("orcid.org" in u for u in person["sameAs"])


def test_jsonld_escapes_script_breakout():
    """JSON-LD 内联进 <script>，内容里的 </script> 不得原样出现。

    base.html 用 `| safe` 注入（HTML 实体在 script 块内不会被解码，写成
    &quot; 反而会破坏 JSON），所以封口必须靠 JSON 字符串转义。
    """
    import json
    content = json.loads(json.dumps(CONTENT))
    content["profile"]["name"]["zh"] = '</script><script>alert(1)</script>'
    out = jsonld(content, "zh")
    assert "</script>" not in out
    assert "<script>" not in out
    assert json.loads(out)["@graph"][0]["name"] == '</script><script>alert(1)</script>'

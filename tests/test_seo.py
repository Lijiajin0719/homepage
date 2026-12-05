from pathlib import Path
from sitekit.content import load_content, pick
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


def test_jsonld_article_uses_is_part_of_periodical():
    """schema.org 的 publishedIn 期望 PublicationIssue/PublicationVolume 对象，
    传字符串不合规；标准写法是 isPartOf + Periodical。"""
    import json
    data = json.loads(jsonld(CONTENT, "en"))
    article = data["@graph"][1]
    assert article["@type"] == "ScholarlyArticle"
    assert "publishedIn" not in article
    assert article["isPartOf"]["@type"] == "Periodical"
    assert article["isPartOf"]["name"]


def _content_with_venue(index: int, venue: dict) -> dict:
    import json
    content = json.loads(json.dumps(CONTENT))
    content["publications"][index]["venue"] = venue
    return content


def test_jsonld_omits_is_part_of_when_venue_empty():
    """venue 的 zh/en 均为空时不得输出 {"@type": "Periodical", "name": ""} 空对象。"""
    import json
    content = _content_with_venue(0, {"zh": "", "en": ""})
    for lang in ("zh", "en"):
        data = json.loads(jsonld(content, lang))
        article = data["@graph"][1]          # @graph = [person, *papers]
        assert article["@type"] == "ScholarlyArticle"
        assert "isPartOf" not in article
        # 其余字段不受影响
        assert article["headline"]
        assert article["author"]["@type"] == "Person"
        # 只影响空 venue 的那一篇
        assert "isPartOf" in data["@graph"][2]


def test_jsonld_keeps_is_part_of_when_venue_present():
    """venue 非空时仍输出 isPartOf，且 name 等于 pick(venue, lang)。"""
    import json
    venue = {"zh": "激光与光子学评论", "en": "Laser & Photonics Reviews"}
    content = _content_with_venue(0, venue)
    for lang in ("zh", "en"):
        data = json.loads(jsonld(content, lang))
        article = data["@graph"][1]
        assert "isPartOf" in article
        assert article["isPartOf"]["@type"] == "Periodical"
        assert article["isPartOf"]["name"] == pick(venue, lang)


# 覆盖全部危险写法：提前闭合脚本块、HTML 注释起始、注释内脚本、
# 预转义实体、双引号 / 单引号、大小写变体。
_PAYLOAD = '</script><!--<!--<script>&lt;"dq"\'sq\'</SCRIPT>'


def test_jsonld_never_emits_html_metacharacters():
    """字段无关的不变量：JSON-LD 内联进 <script>，输出里不得出现 < > &。

    base.html 用 `| safe` 注入（HTML 实体在 script 块内不会被解码，写成
    &quot; 反而会破坏 JSON），所以封口只能靠 JSON 字符串转义。这里把同一个
    载荷灌进 JSON-LD 会用到的每一个字段，用一条不变量覆盖全部字段：只要
    输出字符串里 < > & 的计数都是 0，任何字段都逃不出脚本块；同时 json.loads
    必须能无损往返，证明转义没有把 JSON 弄坏。
    """
    import json
    content = json.loads(json.dumps(CONTENT))
    content["profile"]["name"]["zh"] = _PAYLOAD
    content["profile"]["title"]["zh"] = _PAYLOAD
    content["profile"]["affiliation"]["zh"] = _PAYLOAD
    content["profile"]["links"][0]["url"] = _PAYLOAD
    content["interests"][0]["zh"] = _PAYLOAD
    content["publications"][0]["title"]["zh"] = _PAYLOAD
    content["publications"][0]["venue"]["zh"] = _PAYLOAD
    content["publications"][0]["authors"] = _PAYLOAD

    out = jsonld(content, "zh")

    assert out.count("<") == 0, "JSON-LD 输出里出现了 <，会逃出 script 块"
    assert out.count(">") == 0, "JSON-LD 输出里出现了 >，会逃出 script 块"
    assert out.count("&") == 0, "JSON-LD 输出里出现了 &，可能被当成实体解析"

    data = json.loads(out)
    person = data["@graph"][0]
    assert person["name"] == _PAYLOAD
    assert person["jobTitle"] == _PAYLOAD
    assert person["affiliation"]["name"] == _PAYLOAD
    assert person["sameAs"][0] == _PAYLOAD
    assert person["knowsAbout"][0] == _PAYLOAD
    article = data["@graph"][1]
    assert article["headline"] == _PAYLOAD
    assert article["author"]["name"] == _PAYLOAD
    assert article["isPartOf"]["name"] == _PAYLOAD

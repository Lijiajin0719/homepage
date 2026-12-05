from pathlib import Path

from sitekit.checks import check_site
from sitekit.content import load_content
from sitekit.render import render_site

ROOT = Path(__file__).resolve().parent.parent


def _setup(tmp_path):
    content = load_content(ROOT / "content.json")
    render_site(tmp_path, content)
    return content


def test_missing_pdf_is_error(tmp_path):
    content = _setup(tmp_path)
    content["publications"][0]["pdf"] = "assets/papers/nope.pdf"
    report = check_site(tmp_path, content)
    assert any("nope.pdf" in e for e in report.errors)


def test_oversized_pdf_is_error(tmp_path):
    content = _setup(tmp_path)
    target = tmp_path / "assets" / "papers"
    target.mkdir(parents=True)
    (target / "big.pdf").write_bytes(b"0" * (5 * 1024 * 1024 + 1))
    content["publications"][0]["pdf"] = "assets/papers/big.pdf"
    report = check_site(tmp_path, content)
    assert any("big.pdf" in e and "5MB" in e for e in report.errors)


def test_empty_pdf_is_fine(tmp_path):
    """留空是正常状态：7 篇论文都没有公开 PDF。"""
    content = _setup(tmp_path)
    assert all(pub.get("pdf") == "" for pub in content["publications"])
    # 裸渲染的 tmp_path 没有 css/js/图片，这里只关心 PDF 相关的报错。
    assert not any(".pdf" in e for e in check_site(tmp_path, content).errors)

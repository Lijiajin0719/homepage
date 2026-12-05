from sitekit.bibtex import bibtex_for

PUB = {
    "id": "lpor2025",
    "year": 2025,
    "category": "published",
    "title": {"zh": "", "en": "Fast High-Fidelity Fourier Ptychographic Microscopy"},
    "authors": "W. Sun†, J. Li†, et al.",
    "venue": {"zh": "Laser & Photonics Reviews", "en": "Laser & Photonics Reviews"},
    "doi": "10.1002/lpor.202500123",
    "pdf": "", "code": "", "arxiv": "", "bibtex": "",
    "badges": [],
}


def test_key_is_author_year_firstword():
    assert bibtex_for(PUB).split("{", 1)[1].split(",", 1)[0] == "sun2025fast"


def test_entry_type_journal_for_published():
    assert bibtex_for(PUB).startswith("@article{")


def test_conference_uses_inproceedings():
    conf = dict(PUB, category="conference")
    assert bibtex_for(conf).startswith("@inproceedings{")


def test_fields_are_present():
    out = bibtex_for(PUB)
    assert "title = {Fast High-Fidelity Fourier Ptychographic Microscopy}" in out
    assert "year = {2025}" in out
    assert "doi = {10.1002/lpor.202500123}" in out


def test_dagger_is_stripped_from_author():
    assert "†" not in bibtex_for(PUB).split("author = ")[1].split("\n")[0]


def test_custom_bibtex_wins():
    custom = dict(PUB, bibtex="@misc{custom}")
    assert bibtex_for(custom) == "@misc{custom}"


def test_braces_and_newlines_are_sanitised():
    """未转义的花括号会截断字段、换行会拆散条目——都必须被中和。"""
    pub = dict(PUB, title={"zh": "", "en": "A {weird} title with }\nand a newline"})
    out = bibtex_for(pub)
    assert "title = {A \{weird\} title with \}\nand a newline}" not in out
    assert "\{weird\}" in out
    assert "\}" in out
    # 每条条目里 title 行必须仍是完整的一行
    title_line = [ln for ln in out.splitlines() if ln.strip().startswith("title =")][0]
    assert "newline" in title_line

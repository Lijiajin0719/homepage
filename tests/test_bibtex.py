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

import pytest

from cmuj_sources import get_source, list_sources
from cmuj_sources.__main__ import main


def test_default_registry_pins_expected_sources():
    by_key = {source.key: source for source in list_sources()}
    assert by_key["master-index"].url == (
        "https://wl.cm.uj.edu.pl/dydaktyka/kierunek-lekarski"
    )
    assert by_key["year-IV-2026-2027"].url.endswith("IV-rok_2026-2027.pdf")
    assert by_key["kalendarz-2026-2027-5day"].url.endswith("Kalendarz_2026-2027.pdf")
    assert by_key["kalendarz-2026-2027-4day"].url.endswith(
        "Kalendarz_2026-2027_IIIrok_IVrokinterna-1.pdf"
    )
    neurology = by_key["neurology-rozpis-wl-8-11"]
    assert "neurologia.wl.uj.edu.pl" in neurology.url
    assert neurology.groups == ("8A", "8B", "8C", "11A", "11B", "11C")
    assert neurology.year == "IV"
    assert neurology.subject == "Neurologia"
    assert by_key["year-IV-2026-2027"].year == "IV"
    assert by_key["year-IV-2026-2027"].subject == ""


def test_all_urls_are_https():
    for source in list_sources():
        assert source.url.startswith("https://")


def test_get_source_resolves_and_rejects_unknown_keys():
    assert get_source("master-index").kind == "master-index"
    with pytest.raises(KeyError, match="no-such-key"):
        get_source("no-such-key")


def test_list_sources_cli(capsys):
    assert main(["list-sources"]) == 0
    out = capsys.readouterr().out
    assert "master-index" in out
    assert "neurology-rozpis-wl-8-11" in out


def write_registry(tmp_path, body):
    path = tmp_path / "sources.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def test_rejects_unknown_kind(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: x\n"
        "    url: https://example.test/x.pdf\n"
        "    kind: mystery\n"
        '    academic_year: "2026/2027"\n',
    )
    with pytest.raises(ValueError, match="unknown kind"):
        list_sources(path)


def test_rejects_duplicate_keys(tmp_path):
    entry = (
        "  - key: dup\n"
        "    url: https://example.test/x.pdf\n"
        "    kind: kalendarz\n"
        '    academic_year: "2026/2027"\n'
    )
    with pytest.raises(ValueError, match="duplicate"):
        list_sources(write_registry(tmp_path, "sources:\n" + entry + entry))


def test_neurology_entry_requires_group_set(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: neuro\n"
        "    url: https://example.test/rozpis.xlsx\n"
        "    kind: neurology-rozpis\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n',
    )
    with pytest.raises(ValueError, match="group set"):
        list_sources(path)


def test_study_year_required_for_parsed_sources(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: neuro\n"
        "    url: https://example.test/rozpis.xlsx\n"
        "    kind: neurology-rozpis\n"
        '    academic_year: "2026/2027"\n'
        "    groups: [8A]\n",
    )
    with pytest.raises(ValueError, match="study year"):
        list_sources(path)


def test_rejects_non_http_url(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: x\n"
        "    url: ftp://example.test/x.pdf\n"
        "    kind: kalendarz\n"
        '    academic_year: "2026/2027"\n',
    )
    with pytest.raises(ValueError, match="non-HTTP"):
        list_sources(path)

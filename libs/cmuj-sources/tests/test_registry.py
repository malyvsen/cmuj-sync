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
    assert neurology.current is True
    wl_1_2 = by_key["neurology-rozpis-wl-1-2"]
    assert wl_1_2.url == "file:data/2026-2027/neurologia/rozpis-wl-1-2.xlsx"
    assert wl_1_2.groups == ("1A", "1B", "1C", "2A", "2B", "2C")
    assert wl_1_2.year == "IV"
    assert wl_1_2.subject == "Neurologia"
    assert wl_1_2.current is True
    assert by_key["year-IV-2026-2027"].year == "IV"
    assert by_key["year-IV-2026-2027"].current is True
    assert by_key["kalendarz-2026-2027-5day"].current is False
    assert by_key["year-IV-2026-2027"].subject == ""
    sem1 = by_key["interna-iv-sem1"]
    assert sem1.url.endswith("IV-rok_2026-2027-Interna_I-sem.pdf")
    assert sem1.year == "IV"
    assert sem1.subject == "Choroby wewnętrzne"
    assert sem1.current is True
    assert sem1.groups == ("1", "2", "3", "4", "5", "6", "7", "8")
    assert sem1.teaching_system == "four_day"
    assert sem1.subject_codes["KChSN"] == "Klinika Chorób Serca i Naczyń"
    sem2 = by_key["interna-iv-sem2"]
    assert sem2.url.endswith("IV-rok_2026-2027-Interna_II-sem.pdf")
    assert sem2.groups == ("7", "8", "9", "10", "11", "12", "13", "14")
    assert sem2.current is True
    chirurgia = by_key["chirurgia-iv"]
    assert "Chirurgia_IV_2026" in chirurgia.url
    assert chirurgia.groups == (
        "1",
        "2",
        "3",
        "4",
        "5",
        "6",
        "7",
        "8",
        "9",
        "10",
        "11",
        "12",
        "13",
        "14",
    )
    assert chirurgia.year == "IV"
    assert chirurgia.current is True


def test_all_urls_are_https_or_repo_relative_files():
    for source in list_sources():
        assert source.url.startswith(("https://", "http://", "file:data/"))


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


def test_study_year_and_groups_required_for_interna_and_chirurgia(tmp_path):
    for kind in ("interna", "chirurgia"):
        missing_year = write_registry(
            tmp_path,
            "sources:\n"
            "  - key: x\n"
            "    url: https://example.test/x.pdf\n"
            f"    kind: {kind}\n"
            '    academic_year: "2026/2027"\n'
            '    groups: ["1"]\n',
        )
        with pytest.raises(ValueError, match="study year"):
            list_sources(missing_year)
        missing_groups = write_registry(
            tmp_path,
            "sources:\n"
            "  - key: x\n"
            f"    url: https://example.test/x.pdf\n"
            f"    kind: {kind}\n"
            '    academic_year: "2026/2027"\n'
            '    year: "IV"\n',
        )
        with pytest.raises(ValueError, match="group set"):
            list_sources(missing_groups)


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


def test_current_marker_defaults_to_false(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: m\n"
        "    url: https://example.test/m.pdf\n"
        "    kind: rotation-matrix\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n',
    )
    (source,) = list_sources(path)
    assert source.current is False


def test_duplicate_current_scope_rejected(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: old\n"
        "    url: https://example.test/old.pdf\n"
        "    kind: rotation-matrix\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n'
        "    current: true\n"
        "  - key: new\n"
        "    url: https://example.test/new.pdf\n"
        "    kind: rotation-matrix\n"
        '    academic_year: "2027/2028"\n'
        '    year: "IV"\n'
        "    current: true\n",
    )
    with pytest.raises(ValueError, match="duplicate current"):
        list_sources(path)


def test_duplicate_current_kind_with_other_groups_allowed(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: wl-8-11\n"
        "    url: https://example.test/8-11.xlsx\n"
        "    kind: neurology-rozpis\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n'
        "    groups: [8A, 8B]\n"
        "    current: true\n"
        "  - key: wl-1-2\n"
        "    url: file:data/2026-2027/neurologia/rozpis-wl-1-2.xlsx\n"
        "    kind: neurology-rozpis\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n'
        "    groups: [1A, 2A]\n"
        "    current: true\n",
    )
    assert [source.key for source in list_sources(path)] == ["wl-8-11", "wl-1-2"]


def test_rejects_absolute_file_url(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: x\n"
        "    url: file:/home/user/rozpis.xlsx\n"
        "    kind: neurology-rozpis\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n'
        "    groups: [8A]\n",
    )
    with pytest.raises(ValueError, match="non-portable"):
        list_sources(path)


def test_rejects_escaping_file_url(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: x\n"
        "    url: file:data/../../secret.xlsx\n"
        "    kind: neurology-rozpis\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n'
        "    groups: [8A]\n",
    )
    with pytest.raises(ValueError, match="non-portable"):
        list_sources(path)


def test_rejects_file_url_outside_data(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: x\n"
        "    url: file:other/rozpis.xlsx\n"
        "    kind: neurology-rozpis\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n'
        "    groups: [8A]\n",
    )
    with pytest.raises(ValueError, match="non-portable"):
        list_sources(path)


def test_rejects_non_bool_current(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: m\n"
        "    url: https://example.test/m.pdf\n"
        "    kind: kalendarz\n"
        '    academic_year: "2026/2027"\n'
        '    current: "yes"\n',
    )
    with pytest.raises(TypeError, match="current"):
        list_sources(path)


def test_matrix_overrides_default_to_todays_values(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: m\n"
        "    url: https://example.test/m.pdf\n"
        "    kind: rotation-matrix\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n'
        "    subject_codes: {KAR: Kardiologia}\n"
        "    session_labels: [sesja letnia]\n"
        "    teaching_system: five_day\n"
        "    block_hours: 08:00-13:30\n"
        "    afternoon_hours: 14:30-16:45\n"
        "    lecture_hours: 14:30-16:00\n"
        "    lecture_fanout_all_groups: false\n",
    )
    (source,) = list_sources(path)
    assert source.subject_codes == {"KAR": "Kardiologia"}
    assert source.session_labels == ("sesja letnia",)
    assert source.teaching_system == "five_day"
    assert source.block_hours == "08:00-13:30"
    assert source.afternoon_hours == "14:30-16:45"
    assert source.lecture_hours == "14:30-16:00"
    assert source.lecture_fanout_all_groups is False


def test_matrix_defaults_match_todays_file(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: m\n"
        "    url: https://example.test/m.pdf\n"
        "    kind: rotation-matrix\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n',
    )
    (source,) = list_sources(path)
    assert source.subject_codes == {}
    assert source.session_labels == ()
    assert source.teaching_system == ""
    assert source.block_hours == ""
    assert source.afternoon_hours == ""
    assert source.lecture_hours == ""
    assert source.lecture_fanout_all_groups is True


def test_rejects_unknown_teaching_system(tmp_path):
    path = write_registry(
        tmp_path,
        "sources:\n"
        "  - key: m\n"
        "    url: https://example.test/m.pdf\n"
        "    kind: rotation-matrix\n"
        '    academic_year: "2026/2027"\n'
        '    year: "IV"\n'
        "    teaching_system: three_day\n",
    )
    with pytest.raises(ValueError, match="teaching system"):
        list_sources(path)

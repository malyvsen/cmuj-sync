from schedule_parse.presentation import (
    afternoon_description,
    block_title,
    chirurgia_description,
    describe,
    expand_location,
    interna_half_description,
    interna_seminar_description,
    neurology_title,
    seminar_title,
    teaching_week_description,
)


def test_describe_skips_empties():
    assert describe("a", "", "b") == "a; b"


def test_describe_all_empty_is_empty():
    assert describe("", "") == ""


def test_block_title_uses_comma_form():
    assert block_title("Chirurgia (II Katedra Chirurgii)", "6") == (
        "Chirurgia (II Katedra Chirurgii), blok 6"
    )
    assert block_title("Neurologia", "8") == "Neurologia, blok 8"


def test_seminar_title_names_unit():
    assert seminar_title("Choroby wewnętrzne", "KKI", "8") == (
        "Choroby wewnętrzne seminarium KKI, blok 8"
    )


def test_neurology_title_without_topic():
    assert neurology_title("Neurologia", "ćwiczenia", None) == "Neurologia ćwiczenia"


def test_neurology_title_with_topic():
    assert (
        neurology_title("Neurologia", "seminarium", "Układ ruchowy")
        == "Neurologia seminarium: Układ ruchowy"
    )
    assert (
        neurology_title("Neurologia", "seminarium", "SM") == "Neurologia seminarium: SM"
    )


def test_neurology_title_dedupes_kind_topic():
    assert (
        neurology_title("Neurologia", "neuropatologia", "Neuropatologia")
        == "Neurologia: Neuropatologia"
    )


def test_neurology_title_dedupe_is_case_insensitive():
    assert (
        neurology_title("Neurologia", "Neuropatologia", "neuropatologia")
        == "Neurologia: neuropatologia"
    )


def test_teaching_week_description_is_human_only():
    assert teaching_week_description(9) == "Tydzień dydaktyczny 9"


def test_afternoon_description_is_human_only():
    assert afternoon_description(8, 15, "Śr") == "tydzień 8-15; Śr"


def test_chirurgia_description_is_human_only():
    assert chirurgia_description("1", "Blok jesienny I") == (
        "Tydzień dydaktyczny 1; Blok jesienny I"
    )
    assert chirurgia_description("", "Blok wiosenny I") == "Blok wiosenny I"


def test_interna_descriptions_keep_human_context():
    assert interna_seminar_description(1, 1, "KChSN Klinika") == (
        "Tydzień dydaktyczny 1 (dzień 1); KChSN Klinika"
    )
    assert interna_half_description(1, "dni 1-2", "KChSN Klinika", "1.1.1", "1") == (
        "Tydzień dydaktyczny 1 (dni 1-2); KChSN Klinika; "
        "1.1.1 collapsed to dean 1 (USOS order unknown)"
    )


def test_expand_location_uses_legend():
    assert expand_location("B3", {"B3": "sala X"}) == "B3 – sala X"


def test_expand_location_passes_unknown_through():
    assert expand_location("NSSU", {"B3": "sala X"}) == "NSSU"
    assert expand_location("", {"B3": "sala X"}) == ""

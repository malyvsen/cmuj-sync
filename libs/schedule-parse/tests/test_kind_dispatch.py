from schedule_parse import (
    PARSERS,
    parse_chirurgia,
    parse_interna,
    parse_neurology_rozpis,
    parse_year_matrix,
)


def test_kind_dispatch_covers_parsable_kinds():
    assert PARSERS["rotation-matrix"] is parse_year_matrix
    assert PARSERS["neurology-rozpis"] is parse_neurology_rozpis
    assert PARSERS["interna"] is parse_interna
    assert PARSERS["chirurgia"] is parse_chirurgia


def test_unparsable_kinds_have_no_parser():
    assert "kalendarz" not in PARSERS
    assert "master-index" not in PARSERS

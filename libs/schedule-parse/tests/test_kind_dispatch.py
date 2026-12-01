from schedule_parse import PARSERS, parse_neurology_rozpis, parse_year_matrix


def test_kind_dispatch_covers_parsable_kinds():
    assert PARSERS["rotation-matrix"] is parse_year_matrix
    assert PARSERS["neurology-rozpis"] is parse_neurology_rozpis


def test_unparsable_kinds_have_no_parser():
    assert "kalendarz" not in PARSERS
    assert "master-index" not in PARSERS

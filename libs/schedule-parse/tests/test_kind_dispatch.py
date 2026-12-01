from schedule_parse import PARSERS_BY_KIND, parse_neurology_rozpis, parse_year_matrix


def test_kind_dispatch_covers_parsable_kinds():
    assert PARSERS_BY_KIND["rotation-matrix"] is parse_year_matrix
    assert PARSERS_BY_KIND["neurology-rozpis"] is parse_neurology_rozpis


def test_unparsable_kinds_have_no_parser():
    assert "kalendarz" not in PARSERS_BY_KIND
    assert "master-index" not in PARSERS_BY_KIND

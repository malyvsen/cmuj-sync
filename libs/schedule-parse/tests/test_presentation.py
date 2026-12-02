from schedule_parse.presentation import block_title, describe, neurology_title


def test_describe_skips_empties():
    assert describe("a", "", "b") == "a; b"


def test_describe_all_empty_is_empty():
    assert describe("", "") == ""


def test_block_title_keeps_paren_form():
    assert block_title("Chirurgia (II Katedra Chirurgii)", "6") == (
        "Chirurgia (II Katedra Chirurgii) (blok 6)"
    )
    assert block_title("Neurologia", "8") == "Neurologia (blok 8)"


def test_neurology_title_without_topic():
    assert neurology_title("Neurologia", "ćwiczenia", None) == "Neurologia ćwiczenia"


def test_neurology_title_with_topic():
    assert (
        neurology_title("Neurologia", "seminarium", "Układ ruchowy")
        == "Neurologia seminarium: Układ ruchowy"
    )

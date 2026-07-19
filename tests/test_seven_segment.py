from pm2100.seven_segment import SEGMENT_DIGITS, tuple_to_digit


def test_all_digit_mappings() -> None:
    assert set(SEGMENT_DIGITS.values()) == set("0123456789")
    for state, digit in SEGMENT_DIGITS.items():
        assert tuple_to_digit(state) == digit


def test_unknown_mapping() -> None:
    assert tuple_to_digit((0,0,0,0,0,0,0)) == "?"

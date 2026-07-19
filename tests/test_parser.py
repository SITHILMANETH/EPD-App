from pm2100.reading_parser import concatenate_rows, parse_reading


def test_row_concatenation_and_decimal() -> None:
    assert concatenate_rows(["3", "2599", "3.316"]) == "325993.316"
    assert parse_reading(["3", "2599", "3.316"]) == ("325993.316", 325993.316)


def test_spaces_are_removed() -> None:
    assert parse_reading([" 6 ", "3964", "2.464"])[1] == 639642.464


def test_malformed_ocr_is_not_converted() -> None:
    assert parse_reading(["3", "25?9", "3.316"])[1] is None
    assert parse_reading(["3.", "25", ".4"])[1] is None

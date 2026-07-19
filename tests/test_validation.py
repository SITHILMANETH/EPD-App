from pm2100.validation import validate_reading

CONFIG = {"expected_digit_count": 9, "value_min": 0.0, "value_max": 1e9, "max_increase": 10000.0}


def test_valid_previous_reading() -> None:
    result = validate_reading("325993.316", 325993.316, 325900.0, CONFIG)
    assert result.valid


def test_lower_than_previous() -> None:
    result = validate_reading("325993.316", 325993.316, 326000.0, CONFIG)
    assert not result.valid
    assert any("lower" in warning for warning in result.warnings)


def test_excessive_increase() -> None:
    result = validate_reading("325993.316", 325993.316, 300000.0, CONFIG)
    assert not result.valid
    assert any("maximum" in warning for warning in result.warnings)


def test_unknown_and_malformed() -> None:
    result = validate_reading("32?9..3", None, None, CONFIG)
    assert not result.valid
    assert len(result.warnings) >= 2

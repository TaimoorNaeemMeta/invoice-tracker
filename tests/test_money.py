import pytest

from money import AMOUNT_ERROR, format_pence, parse_amount, percent_used


@pytest.mark.parametrize(
    "text, expected",
    [
        ("12", 1200),
        ("12.5", 1250),
        ("12.50", 1250),
        ("0.01", 1),
    ],
)
def test_parse_amount_valid(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "0", "-5", "abc", "1.234", "", "nan",
        "12.5000000000000000000000000001",  # more digits than Decimal keeps by default
        "1e999999",  # too big to multiply by 100
    ],
)
def test_parse_amount_rejects_bad_input(text):
    with pytest.raises(ValueError) as error:
        parse_amount(text)
    assert str(error.value) == AMOUNT_ERROR


@pytest.mark.parametrize(
    "pence, expected",
    [
        (1250, "£12.50"),
        (120400, "£1,204.00"),
        (5, "£0.05"),
    ],
)
def test_format_pence(pence, expected):
    assert format_pence(pence) == expected


@pytest.mark.parametrize(
    "spent, budget, expected",
    [
        (83750, 100000, 84),
        (84500, 100000, 85),
        (104250, 100000, 104),
    ],
)
def test_percent_used(spent, budget, expected):
    assert percent_used(spent, budget) == expected

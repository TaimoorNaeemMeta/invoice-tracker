"""Money helpers: turn user text into pence, and pence back into "£12.50".

All money is stored as a whole number of pence (12.50 -> 1250) so that
adding amounts up is always exact. Nothing in this file prints anything.
"""

from decimal import Decimal, Inexact, InvalidOperation, localcontext

# The exact error text from SPEC.md section 4 (expenses.py adds "Error: ").
AMOUNT_ERROR = "amount must be a positive number with at most 2 decimals, e.g. 12.50"


def parse_amount(text):
    """Turn text like "12.50" into pence (1250).

    Raises ValueError(AMOUNT_ERROR) if the text is not a positive number
    with at most 2 decimals.
    """
    try:
        amount = Decimal(text.strip())
    except InvalidOperation:
        raise ValueError(AMOUNT_ERROR)

    # Decimal accepts "NaN" and "Infinity", which are not real amounts.
    if not amount.is_finite():
        raise ValueError(AMOUNT_ERROR)

    if amount <= 0:
        raise ValueError(AMOUNT_ERROR)

    # Decimal normally rounds to 28 digits, which would hide extra decimals.
    # Here a result that can't be exact (or is too big) is an error instead.
    with localcontext() as context:
        context.traps[Inexact] = True
        try:
            pence = amount * 100
        except Inexact:  # also covers Overflow
            raise ValueError(AMOUNT_ERROR)

    # If pence still has a fractional part, the input had more than 2 decimals.
    if pence != pence.to_integral_value():
        raise ValueError(AMOUNT_ERROR)

    return int(pence)


def format_pence(pence):
    """Turn pence into pounds for display: 120400 -> "£1,204.00"."""
    pounds = pence // 100
    leftover_pence = pence % 100
    return f"£{pounds:,}.{leftover_pence:02d}"


def percent_used(spent_pence, budget_pence):
    """How much of the budget is used, as a whole-number percentage.

    Halves round up (84.5% -> 85). We avoid round(), which rounds
    halves to the nearest even number (round(84.5) is 84).
    """
    return (spent_pence * 200 + budget_pence) // (budget_pence * 2)

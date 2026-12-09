"""Number formatting of the plain-text tables."""

from __future__ import annotations

from decimal import Decimal

import pytest

from fifo_cost_tracker.report import fmt


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (Decimal("1962.57"), "1,962.57"),
        (Decimal("5.00"), "5.00"),
        (Decimal("100.000000"), "100.00"),
        (Decimal("503.039000"), "503.039"),
        (Decimal("489.151100"), "489.1511"),
        (Decimal("12.345678"), "12.345678"),
        (Decimal("12.000001"), "12.000001"),
        (Decimal("-0.5"), "-0.50"),
    ],
)
def test_decimals_keep_every_significant_decimal_and_at_least_cents(value, text):
    assert fmt(value) == text

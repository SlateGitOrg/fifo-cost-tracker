"""Exact integer rounding helpers shared by the oracle and the data generator."""

from __future__ import annotations

from decimal import Decimal


def div_round_half_up(numerator: int, denominator: int) -> int:
    """round(numerator / denominator), halves away from zero, for non-negative inputs."""
    if numerator < 0 or denominator <= 0:
        raise ValueError("non-negative numerator and positive denominator required")
    return (2 * numerator + denominator) // (2 * denominator)


def price_micro(unit_price: Decimal) -> int:
    """A unit price as an integer number of millionths of a dollar."""
    scaled = unit_price * 1_000_000
    if scaled != scaled.to_integral_value():
        raise ValueError(f"unit price {unit_price} has more than six decimals")
    return int(scaled)


def cost_through(price_micro_value: int, units: int) -> int:
    """Cents for the first `units` units of a layer: round(price * units, 2)."""
    return div_round_half_up(price_micro_value * units, 10_000)


def cents_to_decimal(cents: int) -> Decimal:
    return Decimal(cents).scaleb(-2)

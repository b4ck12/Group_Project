"""Currency normalization & conversion helpers for accurate cross-OTA price sorting and comparison."""
from __future__ import annotations

from typing import Mapping, Optional

# Approximate reference rates relative to 1 USD (used for cross-OTA sorting/filtering comparison;
# original OTA prices & currencies are always preserved untouched on every model).
DEFAULT_USD_RATES: dict[str, float] = {
    "USD": 1.0,
    "VND": 25_400.0,
    "EUR": 0.92,
    "GBP": 0.79,
    "JPY": 155.0,
    "KRW": 1_380.0,
    "SGD": 1.34,
    "THB": 35.0,
    "AUD": 1.53,
    "CAD": 1.38,
    "CNY": 7.25,
    "HKD": 7.80,
    "MYR": 4.45,
    "IDR": 16_000.0,
    "TWD": 32.3,
    "PHP": 58.0,
    "INR": 84.0,
}


def convert_amount(
    amount: Optional[float],
    from_currency: str,
    to_currency: str = "VND",
    *,
    rates: Optional[Mapping[str, float]] = None,
) -> Optional[float]:
    """Convert `amount` from `from_currency` to `to_currency` via USD pivot.

    Returns the original `amount` unchanged if either currency is unknown so callers never crash.
    """
    if amount is None:
        return None
    src = (from_currency or "VND").strip().upper()
    dst = (to_currency or "VND").strip().upper()
    if src == dst:
        return float(amount)
    table = rates if rates is not None else DEFAULT_USD_RATES
    src_rate = table.get(src)
    dst_rate = table.get(dst)
    if not src_rate or not dst_rate:
        return float(amount)
    usd_val = float(amount) / float(src_rate)
    return round(usd_val * float(dst_rate), 2)

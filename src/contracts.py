"""Fictional customer contracts. All prices are illustrative, not actual rates."""

from decimal import Decimal

import pandas as pd

PRODUCTS = ("web_search", "research", "finance_research")
CUSTOMERS = tuple(f"synthetic_customer_{i:02d}" for i in range(1, 11))
TIERS = ("starter", "growth", "enterprise")
PERIOD_START = pd.Timestamp("2026-01-01")
CONTRACT_CHANGE = pd.Timestamp("2026-01-16")
PERIOD_END = pd.Timestamp("2026-02-01")
BASE_PRICES = {
    "web_search": Decimal("0.005000"),
    "research": Decimal("0.025000"),
    "finance_research": Decimal("0.040000"),
}


def generate_contracts() -> pd.DataFrame:
    """Return 60 contracts with contiguous, half-open UTC validity intervals."""
    rows = []
    for index, customer in enumerate(CUSTOMERS):
        tier = TIERS[index % len(TIERS)]
        discount = (Decimal("1"), Decimal("0.9"), Decimal("0.8"))[index % 3]
        for product in PRODUCTS:
            for version, start, end, multiplier in (
                ("v1", PERIOD_START, CONTRACT_CHANGE, Decimal("1")),
                ("v2", CONTRACT_CHANGE, PERIOD_END, Decimal("0.95")),
            ):
                rows.append({
                    "customer_id": customer,
                    "api_product": product,
                    "contract_version": version,
                    "effective_start": start,
                    "effective_end": end,
                    "unit_price_usd": (BASE_PRICES[product] * discount * multiplier)
                    .quantize(Decimal("0.000001")),
                    "pricing_tier": tier,
                })
    return pd.DataFrame(rows)

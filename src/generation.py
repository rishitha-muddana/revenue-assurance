"""Fast, seeded generation with explicit synthetic billing eligibility."""

import numpy as np
import pandas as pd

from src.contracts import CUSTOMERS, PERIOD_END, PERIOD_START, PRODUCTS

DEFAULT_EVENT_COUNT = 100_000
DEFAULT_SEED = 42


def generate_source_events(
    event_count: int = DEFAULT_EVENT_COUNT, seed: int = DEFAULT_SEED
) -> pd.DataFrame:
    """Generate source usage; timestamps are timezone-naive representations of UTC.

    Only successful production requests are billable. Evaluation and health-check
    traffic, failed requests, and throttled requests are explicitly nonbillable.
    Usage units measure work attempted even when that work is nonbillable.
    """
    if event_count <= 0:
        raise ValueError("event_count must be positive")
    rng = np.random.default_rng(seed)
    products = rng.choice(PRODUCTS, event_count, p=[0.6, 0.25, 0.15])
    status = rng.choice(
        ["success", "error", "rate_limited"], event_count, p=[0.94, 0.04, 0.02]
    )
    kind = rng.choice(
        ["production", "evaluation", "health_check"], event_count, p=[0.88, 0.1, 0.02]
    )
    span_seconds = int((PERIOD_END - PERIOD_START).total_seconds())
    event_time = PERIOD_START + pd.to_timedelta(
        rng.integers(0, span_seconds, event_count), unit="s"
    )
    ingestion_time = event_time + pd.to_timedelta(
        rng.integers(0, 301, event_count), unit="s"
    )
    units = np.where(products == "web_search", 1, rng.integers(1, 4, event_count))
    return pd.DataFrame({
        "event_id": [f"evt_{i:09d}" for i in range(1, event_count + 1)],
        "customer_id": rng.choice(CUSTOMERS, event_count),
        "api_product": products,
        "event_timestamp": event_time,
        "ingestion_timestamp": ingestion_time,
        "request_status": status,
        "request_kind": kind,
        "billable": (status == "success") & (kind == "production"),
        "usage_units": units.astype("int64"),
    })

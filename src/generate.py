"""Run with: python -m src.generate"""

import argparse
from pathlib import Path
from time import perf_counter

from src.database import DEFAULT_DB, build_database, read_dashboard
from src.generation import DEFAULT_EVENT_COUNT, DEFAULT_SEED


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic Phase 1 API data.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--events", type=int, default=DEFAULT_EVENT_COUNT)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    started = perf_counter()
    path = build_database(args.db, args.events, args.seed)
    result = read_dashboard(path)
    print(f"Synthetic database: {path}")
    print(
        f"{result['source_events']:,} source events | {result['customers']} customers | "
        f"{result['billable_events']:,} billable / metered events | "
        f"{result['billable_units']:,} billable units"
    )
    print(f"Generation and summary: {perf_counter() - started:.2f}s")
    print(result["summary"].to_string(index=False))


if __name__ == "__main__":
    main()

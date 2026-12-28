"""Writes site/requests.json, the test data behind the page and the film.
Run it after changing the data: python scripts/page_data.py"""

import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.demo import PRODUCT_LABELS, load_demo  # noqa: E402
from src.generation import generate_source_events  # noqa: E402
from src.presentation import customer_label  # noqa: E402

OUTPUT = ROOT / "site" / "requests.json"


def page_data() -> dict:
    demo = load_demo()
    billable = generate_source_events()["billable"].to_numpy()
    fixes = {row["event_id"]: row for row in demo["actions"]}
    mistakes = []
    for row in demo["exceptions"]:
        if row["snapshot_name"] != "followup":
            continue
        detail = demo["event_evidence"][row["event_id"]]
        source = detail["source"]
        mistakes.append({
            "n": int(row["event_id"].removeprefix("evt_")), "kind": row["exception_type"],
            "customer": customer_label(row["customer_id"]), "product": PRODUCT_LABELS[row["api_product"]],
            "time": source["event_timestamp"][:19], "units": source["usage_units"],
            "price": detail["contract"]["unit_price_usd"], "lines": len(detail["metering"]),
            "billed": row["observed_charge_usd"], "right": row["expected_charge_usd"],
            "fix": fixes[row["event_id"]]["recovery_adjustment_usd"],
        })
    totals = demo["summary"]["recovery_totals"]
    return {
        "count": len(billable), "billable": np.packbits(billable).tobytes().hex(),
        "billed": totals["observed_charge_usd"], "right": totals["corrected_charge_usd"],
        "mistakes": sorted(mistakes, key=lambda row: row["n"]),
    }


if __name__ == "__main__":
    data = page_data()
    OUTPUT.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(f"{data['count']:,} requests and {len(data['mistakes'])} mistakes in {OUTPUT.relative_to(ROOT)}")

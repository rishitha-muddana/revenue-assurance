"""Database-free snapshot loading, validation, filtering, and display arithmetic."""

from collections import Counter
from datetime import datetime
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
from statistics import median

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = PROJECT_ROOT / "demo_data"
SCHEMA_VERSION = 1
FILES = ("summary.json", "exceptions.json", "actions.json", "groups.json",
         "benchmarks.json", "event_evidence.json")
TYPE_LABELS = {
    "missing": "Missing metering", "duplicate": "Duplicate occurrence",
    "incorrect_price": "Incorrect pricing", "pending_late": "Pending late arrival",
    "orphan": "Orphan metering", "nonbillable_metered": "Nonbillable metered",
    "metering_mismatch": "Metadata mismatch",
}
PRODUCT_LABELS = {"web_search": "Web search", "research": "Research",
                  "finance_research": "Finance research"}


class DemoDataError(ValueError):
    """Human-readable errors without exposing a machine's private file paths."""


def money(value) -> Decimal:
    if not isinstance(value, (str, Decimal)):
        raise DemoDataError("Snapshot monetary values must be exact decimal text.")
    try:
        result = Decimal(value)
    except Exception as error:
        raise DemoDataError("Snapshot contains an invalid monetary amount.") from error
    if not result.is_finite() or result.as_tuple().exponent < -6:
        raise DemoDataError("Snapshot monetary amounts must be finite with at most six decimal places.")
    return result


def format_money(value, signed=False) -> str:
    if value is None:
        return "Not available"
    amount = money(value)
    sign = "−" if amount < 0 else "+" if signed and amount > 0 else ""
    return f"{sign}${abs(amount):,.6f}"


def money_text(value, signed=False) -> str:
    """Money inside a sentence. Streamlit reads text between two plain dollar signs as math."""
    return format_money(value, signed).replace("$", "\\$")


def filter_rows(rows, customers=(), products=()):
    return [row for row in rows if (not customers or row.get("customer_id") in customers)
            and (not products or row.get("api_product") in products)]


def benchmark_comparisons(rows):
    results = {}
    for scope in ("repair_only", "end_to_end"):
        values = {row["approach"]: row for row in rows if row["scope"] == scope}
        if set(values) != {"full", "targeted"}:
            raise DemoDataError("Both measured benchmark strategies are required for each scope.")
        full, targeted = values["full"]["median_seconds"], values["targeted"]["median_seconds"]
        if not all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in (full, targeted)):
            raise DemoDataError("Benchmark medians must be positive measured durations.")
        results[scope] = {"full_seconds": full, "targeted_seconds": targeted,
                          "full_over_targeted": full / targeted,
                          "targeted_change_pct": (targeted / full - 1) * 100}
    return results


def snapshot_fingerprint(directory: Path = DEMO_DIR):
    try:
        return tuple((name, (directory / name).stat().st_mtime_ns,
                      (directory / name).stat().st_size) for name in ("manifest.json", *FILES))
    except OSError as error:
        raise DemoDataError("Required demo snapshot files are missing. Refresh the demo export.") from error


def _require(row, fields, label):
    if not isinstance(row, dict) or not set(fields).issubset(row):
        raise DemoDataError(f"Required fields are missing from {label}.")


def validate_demo(data):
    summary = data["summary"]
    _require(summary, ("population", "snapshots", "recovery_totals", "verification", "checks"), "summary")
    population, totals, verification = summary["population"], summary["recovery_totals"], summary["verification"]
    _require(population, ("source_events", "billable_events", "nonbillable_events", "customers", "contracts"), "population")
    if population["source_events"] != population["billable_events"] + population["nonbillable_events"]:
        raise DemoDataError("Source eligibility totals do not reconcile.")
    for key in ("event_differences", "aggregate_differences", "duplicate_corrected_events", "corrected_unresolved_exceptions"):
        if verification.get(key) != 0:
            raise DemoDataError("Recovered ledger verification is not clean.")
    if summary["checks"].get("pristine_exceptions") != 0:
        raise DemoDataError("Pristine baseline does not reconcile.")
    for row in data["exceptions"]:
        _require(row, ("snapshot_name", "event_id", "customer_id", "api_product", "exception_type",
                       "snapshot_status", "expected_charge_usd", "observed_charge_usd",
                       "estimated_charge_difference_usd", "pending_charge_usd"), "exception")
    for name, snapshot in summary["snapshots"].items():
        _require(snapshot, ("observed_at", "source_watermark", "exception_rows", "missing_count", "pricing_exceptions",
                            "pending_late_count", "orphan_count", "duplicate_occurrences", "net_charge_difference_usd"), "snapshot")
        datetime.fromisoformat(snapshot["observed_at"])
        rows = [row for row in data["exceptions"] if row["snapshot_name"] == name]
        counts = Counter(row["exception_type"] for row in rows)
        if len(rows) != snapshot["exception_rows"]:
            raise DemoDataError("Exception rows do not match their snapshot totals.")
        for field, kind in (("missing_count", "missing"), ("pricing_exceptions", "incorrect_price"),
                            ("pending_late_count", "pending_late"), ("orphan_count", "orphan")):
            if snapshot[field] != counts[kind]:
                raise DemoDataError("Exception type counts do not match the snapshot.")
        if sum(row.get("excess_occurrences", 0) for row in rows) != snapshot["duplicate_occurrences"]:
            raise DemoDataError("Duplicate occurrences do not match the snapshot.")
        if sum((money(row["estimated_charge_difference_usd"]) for row in rows), Decimal(0)) != money(snapshot["net_charge_difference_usd"]):
            raise DemoDataError("Signed exception impacts do not match the snapshot.")
    if len(data["actions"]) != totals["recovery_actions"] or len({row["action_key"] for row in data["actions"]}) != len(data["actions"]):
        raise DemoDataError("Recovery action identities or counts are inconsistent.")
    if len({row["event_id"] for row in data["actions"]}) != len(data["actions"]):
        raise DemoDataError("Recovery action event IDs are not unique.")
    for row in data["actions"]:
        _require(row, ("action_key", "event_id", "customer_id", "api_product", "anomaly_types",
                       "observed_charge_usd", "corrected_charge_usd", "recovery_adjustment_usd"), "action")
        if money(row["corrected_charge_usd"]) - money(row["observed_charge_usd"]) != money(row["recovery_adjustment_usd"]):
            raise DemoDataError("An audit adjustment has an inconsistent sign or amount.")
    if sum((money(row["recovery_adjustment_usd"]) for row in data["actions"]), Decimal(0)) != money(totals["recovery_adjustment_usd"]):
        raise DemoDataError("Audit adjustments do not match the reported total.")
    groups = data["groups"]
    if sum(row["source_events"] for row in groups) != population["source_events"]:
        raise DemoDataError("Customer/product source counts are inconsistent.")
    if sum(row["billable_events"] for row in groups) != population["billable_events"]:
        raise DemoDataError("Customer/product billable counts are inconsistent.")
    for row in groups:
        if (row["full_billable_events"], row["full_usage_units"], money(row["full_charge_usd"])) != (
            row["targeted_billable_events"], row["targeted_usage_units"], money(row["targeted_charge_usd"])
        ):
            raise DemoDataError("Full and targeted customer/product outputs differ.")
    if sum((money(row["targeted_charge_usd"]) for row in groups), Decimal(0)) != money(totals["corrected_charge_usd"]):
        raise DemoDataError("Group amounts do not match corrected totals.")
    benchmark_comparisons(data["benchmarks"]["summary"])
    _require(data["benchmarks"]["parameters"], ("measured_iterations_per_path", "warmups_per_path", "threads"), "benchmark methodology")
    if data["benchmarks"]["parameters"].get("measured_at_utc"):
        datetime.fromisoformat(data["benchmarks"]["parameters"]["measured_at_utc"])
    for row in data["benchmarks"]["summary"]:
        trials = [trial["elapsed_seconds"] for trial in data["benchmarks"]["trials"]
                  if (trial["scope"], trial["approach"]) == (row["scope"], row["approach"])]
        if len(trials) != row["iterations"] or row["iterations"] < 5 or median(trials) != row["median_seconds"]:
            raise DemoDataError("Benchmark summaries do not match measured trial samples.")
    if verification["original_exception_rows"] != summary["snapshots"]["followup"]["exception_rows"]:
        raise DemoDataError("Recovery verification does not match the follow-up report.")
    required_ids = {row["event_id"] for row in data["exceptions"]}
    if not required_ids.issubset(data["event_evidence"]):
        raise DemoDataError("Event-level evidence is incomplete.")
    for evidence in data["event_evidence"].values():
        if evidence.get("expected_by"):
            datetime.fromisoformat(evidence["expected_by"])
        for key in ("effective_start", "effective_end"):
            if (evidence.get("contract") or {}).get(key):
                datetime.fromisoformat(evidence["contract"][key])
        if evidence.get("source"):
            _require(evidence["source"], ("customer_id", "api_product", "event_timestamp", "usage_units",
                                         "request_status", "billable"), "event source")
            datetime.fromisoformat(evidence["source"]["event_timestamp"])
        for meter in evidence.get("metering", []):
            _require(meter, ("available_at",), "metering evidence")
            datetime.fromisoformat(meter["available_at"])


def load_demo(directory: Path = DEMO_DIR):
    """Only reads compact JSON; no database import, connection, or generation."""
    directory = Path(directory)
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if manifest.get("schema_version") != SCHEMA_VERSION or manifest.get("synthetic") is not True:
            raise DemoDataError("Demo snapshot version or synthetic labeling is invalid.")
        data = {"manifest": manifest}
        for filename in FILES:
            content = (directory / filename).read_bytes()
            if hashlib.sha256(content).hexdigest() != manifest["files"][filename]["sha256"]:
                raise DemoDataError(f"Demo snapshot integrity check failed for {filename}.")
            data[filename.removesuffix(".json")] = json.loads(content)
        validate_demo(data)
        return data
    except DemoDataError:
        raise
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        raise DemoDataError("The demo snapshot is incomplete or invalid. Refresh the demo export.") from error


def visible_metering(evidence, observed_at):
    cutoff = datetime.fromisoformat(observed_at)
    return [row for row in evidence.get("metering", [])
            if datetime.fromisoformat(row["available_at"]) <= cutoff]

"""CLI for Phase 3 proposed recovery and measured benchmark, preserving evidence."""

import argparse
import os
from pathlib import Path
import tempfile

import duckdb

from src.database import DEFAULT_DB
from src.reconcile import DEFAULT_SCENARIO_DB, _export_csv
from src.recovery import (
    RECOVERY_VERSION, apply_targeted_recovery, financial_summaries, full_rebuild, prepare_recovery,
    read_recovery_summary, verify_recovery,
)
from src.recovery_benchmark import benchmark_recovery, skipped_benchmark
from src.scenarios import file_signature

DEFAULT_RECOVERY_DB = DEFAULT_DB.parent / "recovery.duckdb"
DEFAULT_RECOVERY_REPORTS = DEFAULT_DB.parent / "recovery_reports"
EVIDENCE_TABLES = (
    "source_usage", "pricing_contracts", "metering_usage", "faulty_metering",
    "delivery_expectations", "generation_metadata", "scenario_metadata", "fault_manifest",
    "reconciliation_exceptions", "reconciliation_customer_summary",
    "reconciliation_product_summary", "reconciliation_customer_product_summary",
    "reconciliation_snapshots",
)


def _copy_evidence(conn, scenario: Path):
    escaped = str(scenario.resolve()).replace("'", "''")
    conn.execute(f"ATTACH '{escaped}' AS evidence (READ_ONLY)")
    try:
        for table in EVIDENCE_TABLES:
            conn.execute(f"CREATE TABLE {table} AS SELECT * FROM evidence.{table}")
    finally:
        conn.execute("DETACH evidence")


def build_recovery(
    scenario_path: Path = DEFAULT_SCENARIO_DB,
    recovery_path: Path = DEFAULT_RECOVERY_DB,
    baseline_path: Path | None = DEFAULT_DB,
    iterations: int = 5,
    threads: int = 1,
    run_benchmark: bool = True,
) -> Path:
    """Atomically replace only the derived output, with stable action IDs on reruns."""
    scenario_path, recovery_path = Path(scenario_path).resolve(), Path(recovery_path).resolve()
    baseline_path = Path(baseline_path).resolve() if baseline_path is not None else None
    protected = {scenario_path, DEFAULT_DB.resolve(), scenario_path.parent / "revenue_assurance.duckdb"}
    if baseline_path:
        protected.add(baseline_path)
    if recovery_path in protected:
        raise ValueError("Recovery output must not overwrite Phase 1 or Phase 2 evidence")
    if threads < 1 or (run_benchmark and iterations < 5):
        raise ValueError("Use at least five benchmark iterations and positive threads")
    if not scenario_path.is_file():
        raise FileNotFoundError("Phase 2 database is absent; run python -m src.reconcile first")
    scenario_signature = file_signature(scenario_path)
    if recovery_path.exists():
        with duckdb.connect(str(recovery_path), read_only=True) as previous:
            identity = previous.execute(
                "SELECT scenario_sha256, recovery_version FROM recovery_context"
            ).fetchone()
        if identity != (scenario_signature, RECOVERY_VERSION):
            raise ValueError("Recovery identity changed; use a separate recovery output to preserve the prior audit")
    baseline_signature = file_signature(baseline_path) if baseline_path else None
    if baseline_path:
        with duckdb.connect(str(scenario_path), read_only=True) as evidence:
            if evidence.execute("SELECT baseline_sha256 FROM scenario_metadata").fetchone()[0] != baseline_signature:
                raise ValueError("Phase 2 evidence does not match Phase 1; recovery refused")
    recovery_path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=".recovery-", suffix=".duckdb", dir=recovery_path.parent)
    os.close(handle)
    temporary = Path(name)
    temporary.unlink()
    try:
        with duckdb.connect(str(temporary), config={"threads": threads}) as conn:
            _copy_evidence(conn, scenario_path)
            prepare_recovery(conn, scenario_signature)
            full_rebuild(conn)
            apply_targeted_recovery(conn)
            verify_recovery(conn)
            financial_summaries(conn)
            diagnostics = conn.execute("SELECT COUNT(*) FROM recovery_diagnostics").fetchone()[0]
            if run_benchmark and not diagnostics:
                benchmark_recovery(conn, iterations, threads)
            else:
                skipped_benchmark(conn, "pending/quarantine diagnostics require review" if diagnostics
                                  else "explicitly omitted for focused verification")
        if file_signature(scenario_path) != scenario_signature:
            raise ValueError("Phase 2 evidence changed during recovery; output not replaced")
        if baseline_path and file_signature(baseline_path) != baseline_signature:
            raise ValueError("Phase 1 evidence changed during recovery; output not replaced")
        os.replace(temporary, recovery_path)
    finally:
        temporary.unlink(missing_ok=True)
        Path(str(temporary) + ".wal").unlink(missing_ok=True)
    return recovery_path


def export_recovery_reports(path: Path, report_dir: Path = DEFAULT_RECOVERY_REPORTS):
    report_dir = Path(report_dir).resolve()
    if report_dir == path.parent / "reconciliation_reports" or (
        path.parent / "reconciliation_reports"
    ) in report_dir.parents:
        raise ValueError("Recovery reports must not overwrite historical Phase 2 reports")
    report_dir.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(path), read_only=True) as conn:
        for table, ordering in (
            ("original_observed_ledger", "source_event_id, available_at, metering_id"),
            ("full_reference_ledger", "event_id"), ("targeted_billing_ledger", "event_id"),
            ("recovery_actions", "event_id"), ("recovery_diagnostics", "event_id, exception_type"),
            ("recovery_customer_summary", "customer_id"), ("recovery_product_summary", "api_product"),
            ("recovery_customer_product_summary", "customer_id, api_product"),
            ("recovery_totals", "1"), ("recovery_verification", "1"),
            ("recovery_context", "1"), ("recovery_benchmark_summary", "scope, approach"),
            ("recovery_benchmark_status", "1"),
        ):
            _export_csv(conn, f"SELECT * FROM {table} ORDER BY {ordering}", report_dir / f"{table}.csv")
        for table, ordering in (
            ("recovery_benchmark_trials", "scope, approach, iteration"),
            ("recovery_benchmark_parameters", "1"),
        ):
            exists = conn.execute(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?", [table]
            ).fetchone()[0]
            if exists:
                _export_csv(conn, f"SELECT * FROM {table} ORDER BY {ordering}", report_dir / f"{table}.csv")
    return report_dir


def main():
    parser = argparse.ArgumentParser(description="Simulated Phase 3 billing recovery; no production actions.")
    parser.add_argument("--scenario-db", type=Path, default=DEFAULT_SCENARIO_DB)
    parser.add_argument("--baseline-db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--recovery-db", type=Path, default=DEFAULT_RECOVERY_DB)
    parser.add_argument("--reports-dir", type=Path, default=DEFAULT_RECOVERY_REPORTS)
    parser.add_argument("--iterations", type=int, default=5)
    parser.add_argument("--threads", type=int, default=1)
    args = parser.parse_args()
    try:
        if args.iterations < 5 or args.threads < 1:
            raise ValueError("Use at least five benchmark iterations and positive threads")
        path = build_recovery(args.scenario_db, args.recovery_db, args.baseline_db,
                              args.iterations, args.threads)
        reports = export_recovery_reports(path, args.reports_dir)
        result = read_recovery_summary(path)
    except (ValueError, OSError, duckdb.Error) as error:
        parser.exit(1, f"Recovery could not complete: {error}\n")
    totals, verification = result["totals"], result["verification"]
    print(f"PROPOSED/SIMULATED recovery: {path}\nReports: {reports}")
    print(f"Original exceptions: {verification['original_exception_rows']}; corrected unresolved: "
          f"{verification['corrected_unresolved_exceptions']}; action IDs: {totals['recovery_actions']}")
    print(f"Corrected billable events: {totals['corrected_billable_events']:,}; "
          f"units: {totals['corrected_billable_units']:,}; "
          f"event differences: {verification['event_differences']}; "
          f"aggregate differences: {verification['aggregate_differences']}")
    print(f"Deferred pending events: {verification['pending_events']}; "
          f"quarantined unresolved events: {verification['unresolved_diagnostic_events']}")
    print(f"Illustrative USD: observed={totals['observed_charge_usd']:.6f}, "
          f"full expected={totals['expected_charge_usd']:.6f}, corrected={totals['corrected_charge_usd']:.6f}, "
          f"recovery adjustment={totals['recovery_adjustment_usd']:+.6f}, "
          f"original observed-minus-expected={totals['observed_minus_expected_usd']:+.6f}")
    for row in result["benchmark"]:
        print(f"{row['scope']}/{row['approach']}: median={row['median_seconds']:.6f}s; "
              f"recomputed={row['records_recomputed']:,}; iterations={row['iterations']}; threads={row['threads']}")
    print("Local warm-cache measurements only; no CPU/dollar/distributed-scale savings established.")


if __name__ == "__main__":
    main()

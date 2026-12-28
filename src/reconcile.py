"""Create an isolated synthetic scenario and exact-decimal CSV reports."""

import argparse
import csv
from datetime import datetime
from decimal import Decimal
import os
from pathlib import Path
import tempfile

import duckdb

from src.database import DEFAULT_DB
from src.reconciliation import FOLLOWUP, INITIAL, reconcile_connection, rows_as_dicts
from src.scenarios import FaultCounts, SCENARIO_SEED, copy_baseline, file_signature, inject_faults

DEFAULT_SCENARIO_DB = DEFAULT_DB.parent / "reconciliation.duckdb"
DEFAULT_REPORTS = DEFAULT_DB.parent / "reconciliation_reports"


def _persist_result(conn, result, first: bool) -> None:
    tables = {
        "reconciliation_exceptions": "SELECT * FROM recon_exceptions",
        "reconciliation_customer_summary": result.customers,
        "reconciliation_product_summary": result.products,
        "reconciliation_customer_product_summary": result.customer_products,
        "reconciliation_snapshots": [result.totals],
    }
    for table, values in tables.items():
        if isinstance(values, str):
            if first:
                conn.execute(f"CREATE TABLE {table} AS {values}")
            else:
                conn.execute(f"INSERT INTO {table} {values}")
            continue
        # Bind native Decimal values; never pass money through DataFrame floats.
        records = [{"snapshot_name": result.snapshot.name,
                    "observed_at": result.snapshot.observed_at,
                    "source_watermark": result.snapshot.source_watermark, **row}
                   for row in values]
        if not records:
            raise ValueError("The selected source watermark contains no source events")
        if first:
            types = []
            for key, value in records[0].items():
                sql_type = ("DECIMAL(18,6)" if isinstance(value, Decimal) else
                            "TIMESTAMP" if isinstance(value, datetime) else
                            "BIGINT" if isinstance(value, int) else "VARCHAR")
                types.append(f"{key} {sql_type}")
            conn.execute(f"CREATE TABLE {table} ({', '.join(types)})")
        columns = list(records[0])
        slots = ", ".join("?" for _ in columns)
        conn.executemany(
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({slots})",
            [[row[column] for column in columns] for row in records],
        )


def build_scenario(
    baseline_path: Path = DEFAULT_DB,
    scenario_path: Path = DEFAULT_SCENARIO_DB,
    seed: int = SCENARIO_SEED,
    counts: FaultCounts = FaultCounts(),
) -> Path:
    baseline_path, scenario_path = Path(baseline_path).resolve(), Path(scenario_path).resolve()
    if baseline_path == scenario_path:
        raise ValueError("Scenario output must not overwrite the Phase 1 database")
    if not baseline_path.is_file():
        raise FileNotFoundError("Phase 1 database is absent. Run python -m src.generate first.")
    signature = file_signature(baseline_path)
    scenario_path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=".scenario-", suffix=".duckdb", dir=scenario_path.parent)
    os.close(handle)
    temporary = Path(name)
    temporary.unlink()
    try:
        with duckdb.connect(str(temporary)) as conn:
            copy_baseline(conn, baseline_path)
            conn.execute("BEGIN TRANSACTION")
            inject_faults(conn, counts, seed, signature)
            pristine = reconcile_connection(conn, INITIAL, "metering_usage")
            if pristine.exceptions:
                raise ValueError("Phase 1 metering is not pristine at the initial snapshot")
            for index, snapshot in enumerate((INITIAL, FOLLOWUP)):
                _persist_result(conn, reconcile_connection(conn, snapshot), first=index == 0)
            conn.execute("COMMIT")
        if file_signature(baseline_path) != signature:
            raise ValueError("Phase 1 database changed during scenario generation; rerun")
        os.replace(temporary, scenario_path)
    finally:
        temporary.unlink(missing_ok=True)
        Path(str(temporary) + ".wal").unlink(missing_ok=True)
    return scenario_path


def _export_csv(conn, sql: str, destination: Path) -> None:
    result = conn.execute(sql)
    columns = [column[0] for column in result.description]
    temporary = destination.with_suffix(".csv.tmp")
    try:
        with temporary.open("w", newline="", encoding="utf-8") as output:
            writer = csv.writer(output)
            writer.writerow(columns)
            for row in result.fetchall():
                writer.writerow([
                    format(value, ".6f") if isinstance(value, Decimal) else
                    value.isoformat(sep=" ") if isinstance(value, datetime) else value
                    for value in row
                ])
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def export_reports(scenario_path: Path, report_dir: Path = DEFAULT_REPORTS) -> Path:
    report_dir = Path(report_dir).resolve()
    report_dir.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(scenario_path), read_only=True) as conn:
        _export_csv(conn, "SELECT * FROM fault_manifest ORDER BY fault_type, event_id",
                    report_dir / "fault_manifest.csv")
        _export_csv(conn, "SELECT * FROM scenario_metadata", report_dir / "scenario_metadata.csv")
        _export_csv(conn, "SELECT * FROM reconciliation_snapshots ORDER BY observed_at",
                    report_dir / "snapshot_totals.csv")
        for snapshot in (INITIAL, FOLLOWUP):
            for filename, table, ordering in (
                ("exceptions", "reconciliation_exceptions", "exception_type, event_id"),
                ("customers", "reconciliation_customer_summary", "customer_id"),
                ("products", "reconciliation_product_summary", "api_product"),
                ("customer_products", "reconciliation_customer_product_summary", "customer_id, api_product"),
            ):
                _export_csv(conn, f"SELECT * FROM {table} WHERE snapshot_name = '{snapshot.name}' "
                                 f"ORDER BY {ordering}",
                            report_dir / f"{filename}_{snapshot.name}.csv")
    return report_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Phase 2 synthetic reconciliation locally.")
    parser.add_argument("--baseline-db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--scenario-db", type=Path, default=DEFAULT_SCENARIO_DB)
    parser.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS)
    parser.add_argument("--seed", type=int, default=SCENARIO_SEED)
    args = parser.parse_args()
    try:
        path = build_scenario(args.baseline_db, args.scenario_db, args.seed)
        reports = export_reports(path, args.reports_dir)
    except (ValueError, FileNotFoundError, duckdb.Error, OSError) as error:
        parser.exit(1, f"Reconciliation could not complete: {error}\n")
    print(f"SYNTHETIC scenario: {path}\nReports: {reports}")
    with duckdb.connect(str(path), read_only=True) as conn:
        source, billable = conn.execute(
            "SELECT COUNT(*), COUNT(*) FILTER (WHERE billable) FROM source_usage"
        ).fetchone()
        print(f"Preserved baseline: {source:,} source, {billable:,} billable; pristine exceptions: 0")
        for row in rows_as_dicts(conn, "SELECT * FROM reconciliation_snapshots ORDER BY observed_at"):
            print(
                f"{row['snapshot_name']} ({row['observed_at']} UTC): "
                f"missing={row['missing_count']}, duplicate extras={row['duplicate_occurrences']}, "
                f"wrong price={row['pricing_exceptions']}, pending late={row['pending_late_count']}, "
                f"orphans={row['orphan_count']}; exception rows={row['exception_rows']}"
            )
            print(
                f"  Illustrative USD: undercharge={row['gross_undercharge_usd']:.6f}, "
                f"overcharge={row['gross_overcharge_usd']:.6f}, "
                f"net observed-minus-expected (pending deferred)={row['net_charge_difference_usd']:.6f}, "
                f"pending={row['pending_charge_usd']:.6f}"
            )
        example = rows_as_dicts(conn, """
            SELECT event_id, customer_id, api_product, exception_type,
                   expected_value, observed_value, estimated_charge_difference_usd, evidence
            FROM reconciliation_exceptions WHERE snapshot_name = 'initial'
            AND exception_type = 'missing' ORDER BY event_id LIMIT 1
        """)
        if example:
            print(f"Synthetic example: {example[0]}")


if __name__ == "__main__":
    main()

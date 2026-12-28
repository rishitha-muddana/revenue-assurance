"""Measured local recovery paths; timings are floats, monetary results are not."""

from datetime import datetime, timezone
import os
import platform
from statistics import median
from time import perf_counter

from src.reconciliation import FOLLOWUP, reconcile_connection
from src.recovery import (
    LEDGER_SELECTION, full_rebuild, initial_derived_ledger, merge_patches, pricing_computation,
)

SUMMARY_SCHEMA = """
    scope VARCHAR, approach VARCHAR, iterations BIGINT,
    median_seconds DOUBLE, min_seconds DOUBLE, max_seconds DOUBLE,
    records_recomputed BIGINT, source_events BIGINT, observed_occurrences BIGINT,
    output_billable_events BIGINT, threads BIGINT
"""


def skipped_benchmark(conn, reason: str):
    conn.execute(f"CREATE OR REPLACE TABLE recovery_benchmark_summary ({SUMMARY_SCHEMA})")
    conn.execute("CREATE OR REPLACE TABLE recovery_benchmark_status (status VARCHAR, reason VARCHAR)")
    conn.execute("INSERT INTO recovery_benchmark_status VALUES ('skipped', ?)", [reason])


def _targets_from_detection(conn):
    conn.execute("""
        CREATE OR REPLACE TEMP TABLE bench_targets AS
        SELECT DISTINCT e.event_id FROM recon_exceptions e
        JOIN source_usage s ON e.event_id = s.event_id
        WHERE s.billable AND e.snapshot_status = 'unresolved'
          AND e.exception_type IN ('missing', 'duplicate', 'incorrect_price', 'metering_mismatch')
    """)


def _verify_trial(conn):
    differences = conn.execute(f"""
        SELECT COUNT(*) FROM (
            (SELECT {LEDGER_SELECTION} FROM bench_ledger
             EXCEPT ALL SELECT {LEDGER_SELECTION} FROM finalized_reference_ledger)
            UNION ALL
            (SELECT {LEDGER_SELECTION} FROM finalized_reference_ledger
             EXCEPT ALL SELECT {LEDGER_SELECTION} FROM bench_ledger)
        )
    """).fetchone()[0]
    if differences:
        raise ValueError(f"Benchmark output has {differences} event-level differences")


def benchmark_recovery(conn, iterations: int = 5, threads: int = 1):
    """Warm-up and alternating trials; each trial starts with an unrepaired input.

    Repair-only excludes detection, base-copy setup, audit, exports, and validation.
    End-to-end includes common Phase 2 detection, target selection, full replacement
    or observed-copy setup plus targeted merging. It excludes audit/export and
    independent output validation. The full path needs no corrupted-ledger copy.
    """
    if iterations < 5:
        raise ValueError("Benchmark requires at least five measured iterations")
    if threads < 1:
        raise ValueError("Benchmark threads must be positive")
    if conn.execute("SELECT COUNT(*) FROM recovery_diagnostics").fetchone()[0]:
        raise ValueError("Benchmark requires a fully finalized scenario without pending/quarantine diagnostics")
    original_threads = conn.execute("SELECT current_setting('threads')").fetchone()[0]
    conn.execute(f"SET threads = {int(threads)}")
    full_count = conn.execute("SELECT COUNT(*) FROM finalized_reference_ledger").fetchone()[0]
    target_count = conn.execute("SELECT COUNT(*) FROM recovery_targets").fetchone()[0]
    source_count = conn.execute("SELECT COUNT(*) FROM source_usage").fetchone()[0]
    observed_count = conn.execute("SELECT COUNT(*) FROM original_observed_ledger").fetchone()[0]

    def trial(scope, approach):
        for table in ("bench_ledger", "bench_patches", "bench_observed"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        if scope == "repair_only" and approach == "targeted":
            initial_derived_ledger(conn, "original_observed_ledger", "bench_ledger")
        started = perf_counter()
        targets = "recovery_targets"
        if scope == "end_to_end":
            reconcile_connection(conn, FOLLOWUP)
            _targets_from_detection(conn)
            targets = "bench_targets"
            if approach == "targeted":
                conn.execute("CREATE TABLE bench_observed AS SELECT * FROM recon_visible")
                initial_derived_ledger(conn, "bench_observed", "bench_ledger")
        if approach == "full":
            full_rebuild(conn, FOLLOWUP, "bench_ledger")
        else:
            pricing_computation(conn, FOLLOWUP, "bench_patches", targets)
            merge_patches(conn, "bench_ledger", "bench_patches")
        elapsed = perf_counter() - started
        _verify_trial(conn)  # Outside the measured interval for both paths.
        return elapsed

    samples = []
    try:
        for scope in ("repair_only", "end_to_end"):
            for approach in ("full", "targeted"):
                trial(scope, approach)  # One unrecorded warm-up for each path/scope.
            for iteration in range(iterations):
                order = ("full", "targeted") if iteration % 2 == 0 else ("targeted", "full")
                for approach in order:
                    samples.append((scope, approach, iteration + 1, trial(scope, approach)))
        conn.execute("""
            CREATE OR REPLACE TABLE recovery_benchmark_trials (
                scope VARCHAR, approach VARCHAR, iteration BIGINT, elapsed_seconds DOUBLE
            )
        """)
        conn.executemany("INSERT INTO recovery_benchmark_trials VALUES (?, ?, ?, ?)", samples)
        conn.execute(f"CREATE OR REPLACE TABLE recovery_benchmark_summary ({SUMMARY_SCHEMA})")
        summaries = []
        for scope in ("repair_only", "end_to_end"):
            for approach in ("full", "targeted"):
                timings = [elapsed for s, a, _, elapsed in samples if (s, a) == (scope, approach)]
                summaries.append((scope, approach, iterations, median(timings), min(timings),
                                  max(timings), full_count if approach == "full" else target_count,
                                  source_count, observed_count, full_count, threads))
        conn.executemany("INSERT INTO recovery_benchmark_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", summaries)
        conn.execute("""
            CREATE OR REPLACE TABLE recovery_benchmark_parameters (
                python_version VARCHAR, duckdb_version VARCHAR, platform VARCHAR,
                logical_cpu_count BIGINT, threads BIGINT, warmups_per_path BIGINT,
                measured_iterations_per_path BIGINT, order_policy VARCHAR,
                measured_at_utc TIMESTAMP, limitations VARCHAR
            )
        """)
        import duckdb
        conn.execute("INSERT INTO recovery_benchmark_parameters VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?)", [
            platform.python_version(), duckdb.__version__, platform.platform(), os.cpu_count(),
            threads, iterations, "alternating full/targeted order on one connection; warm caches",
            datetime.now(timezone.utc).replace(tzinfo=None),
            "Local DuckDB microbenchmark; excludes file copying, audit, exports, and oracle verification. "
            "Repair-only excludes detection and observed-copy setup. End-to-end includes detection/setup/merge. "
            "No CPU, dollar, distributed-scale, or production-performance savings are established.",
        ])
        conn.execute("CREATE OR REPLACE TABLE recovery_benchmark_status (status VARCHAR, reason VARCHAR)")
        conn.execute("INSERT INTO recovery_benchmark_status VALUES ('measured', 'both paths verified against the same finalized reference')")
    finally:
        for table in ("bench_ledger", "bench_patches", "bench_observed", "bench_targets"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.execute(f"SET threads = {int(original_threads)}")

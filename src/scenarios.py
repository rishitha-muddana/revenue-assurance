"""Deterministic synthetic faults in a separate database, never in Phase 1."""

from dataclasses import dataclass
from datetime import datetime
import hashlib
from pathlib import Path

import duckdb
import numpy as np

SCENARIO_VERSION = "synthetic_faults_v1"
SCENARIO_SEED = 42
SOURCE_WATERMARK = datetime(2026, 2, 1)
INITIAL_AT = datetime(2026, 2, 1, 1)
FOLLOWUP_AT = datetime(2026, 2, 2, 1)
LATE_AVAILABLE_AT = datetime(2026, 2, 1, 12)
LATE_EXPECTED_BY = datetime(2026, 2, 1, 18)


@dataclass(frozen=True)
class FaultCounts:
    missing: int = 200
    duplicate: int = 50
    incorrect_price: int = 25
    pending_late: int = 75

    def __post_init__(self):
        if any(type(value) is not int or value < 0 for value in vars(self).values()):
            raise ValueError("Fault counts must be nonnegative integers")


def file_signature(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_baseline(conn: duckdb.DuckDBPyConnection, baseline_path: Path) -> None:
    # SQL literal escaping is needed because ATTACH does not bind path parameters.
    escaped = str(Path(baseline_path).resolve()).replace("'", "''")
    conn.execute(f"ATTACH '{escaped}' AS baseline (READ_ONLY)")
    try:
        for table in ("source_usage", "pricing_contracts", "metering_usage",
                      "generation_metadata"):
            conn.execute(f"CREATE TABLE {table} AS SELECT * FROM baseline.{table}")
    finally:
        conn.execute("DETACH baseline")


def inject_faults(
    conn: duckdb.DuckDBPyConnection,
    counts: FaultCounts = FaultCounts(),
    seed: int = SCENARIO_SEED,
    baseline_signature: str = "",
) -> None:
    """Save truth labels separately from observable delivery expectations.

    Reconciliation never queries fault_manifest. Faulty occurrences intentionally
    have neither a source-event uniqueness constraint nor a source foreign key.
    Metering occurrence IDs remain unique.
    """
    eligible = [row[0] for row in conn.execute(
        "SELECT event_id FROM source_usage WHERE billable ORDER BY event_id"
    ).fetchall()]
    required = sum(vars(counts).values())
    if required > len(eligible):
        raise ValueError(f"Scenario needs {required} billable events; found {len(eligible)}")
    chosen = np.random.default_rng(seed).choice(eligible, size=required, replace=False)
    rows = []
    offset = 0
    for fault, count in vars(counts).items():
        for event_id in chosen[offset:offset + count]:
            rows.append((str(event_id), fault, SCENARIO_VERSION,
                         fault, "reconciled" if fault == "pending_late" else fault))
        offset += count
    conn.execute("""
        CREATE TEMP TABLE fault_labels (
            event_id VARCHAR, fault_type VARCHAR, scenario_version VARCHAR,
            expected_initial_state VARCHAR, expected_followup_state VARCHAR
        )
    """)
    if rows:
        conn.executemany("INSERT INTO fault_labels VALUES (?, ?, ?, ?, ?)", rows)
    conn.execute("""
        CREATE TABLE fault_manifest AS
        SELECT f.*, m.metering_id AS original_metering_id,
               m.charge_usd AS original_charge_usd,
               CAST(CASE WHEN f.fault_type = 'incorrect_price'
                    THEN m.charge_usd + CAST('0.010000' AS DECIMAL(18,6))
                    ELSE m.charge_usd END AS DECIMAL(18,6)) AS injected_charge_usd
        FROM fault_labels f JOIN metering_usage m ON f.event_id = m.source_event_id;
        CREATE UNIQUE INDEX manifest_event ON fault_manifest(event_id);
        CREATE TABLE faulty_metering AS
        SELECT m.*, m.metered_at AS available_at,
               'synthetic_faults_v1'::VARCHAR AS scenario_version
        FROM metering_usage m;
        CREATE UNIQUE INDEX occurrence_id ON faulty_metering(metering_id);
        DELETE FROM faulty_metering WHERE source_event_id IN
            (SELECT event_id FROM fault_manifest WHERE fault_type = 'missing');
        INSERT INTO faulty_metering
        SELECT 'duplicate_' || m.metering_id, m.source_event_id, m.customer_id,
               m.api_product, m.event_timestamp, m.metered_at, m.usage_units,
               m.contract_version, m.unit_price_usd, m.charge_usd,
               m.metered_at + INTERVAL '1 microsecond', 'synthetic_faults_v1'
        FROM metering_usage m JOIN fault_manifest f ON m.source_event_id = f.event_id
        WHERE f.fault_type = 'duplicate';
        UPDATE faulty_metering SET
            charge_usd = charge_usd + CAST('0.010000' AS DECIMAL(18,6)),
            contract_version = 'synthetic_wrong_version'
        WHERE source_event_id IN
            (SELECT event_id FROM fault_manifest WHERE fault_type = 'incorrect_price');
        CREATE TABLE delivery_expectations AS
        SELECT event_id, ingestion_timestamp + INTERVAL '15 minutes' AS expected_by
        FROM source_usage WHERE billable;
        CREATE UNIQUE INDEX delivery_event ON delivery_expectations(event_id);
    """)
    conn.execute("""
        UPDATE faulty_metering SET metered_at = ?, available_at = ?
        WHERE source_event_id IN
            (SELECT event_id FROM fault_manifest WHERE fault_type = 'pending_late')
    """, [LATE_AVAILABLE_AT, LATE_AVAILABLE_AT])
    conn.execute("""
        UPDATE delivery_expectations SET expected_by = ? WHERE event_id IN
            (SELECT event_id FROM fault_manifest WHERE fault_type = 'pending_late')
    """, [LATE_EXPECTED_BY])
    conn.execute("""
        CREATE TABLE scenario_metadata (
            scenario_version VARCHAR, seed BIGINT, synthetic BOOLEAN,
            baseline_sha256 VARCHAR
        )
    """)
    conn.execute("INSERT INTO scenario_metadata VALUES (?, ?, TRUE, ?)",
                 [SCENARIO_VERSION, seed, baseline_signature])
    conn.execute("DROP TABLE fault_labels")

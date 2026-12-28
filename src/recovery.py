"""Proposed recovery in derived tables; original evidence is always retained."""

from datetime import datetime
from pathlib import Path

import duckdb

from src.reconciliation import FOLLOWUP, Snapshot, reconcile_connection, rows_as_dicts

RECOVERY_VERSION = "simulated_recovery_v1"
SQL_ROOT = Path(__file__).resolve().parent / "sql"
LEDGER_COLUMNS = (
    "billing_record_id", "event_id", "customer_id", "api_product", "event_timestamp",
    "usage_units", "contract_version", "unit_price_usd", "charge_usd",
)
LEDGER_SELECTION = ", ".join(LEDGER_COLUMNS)
REPAIR_TYPES = ("missing", "duplicate", "incorrect_price", "metering_mismatch")


def pricing_computation(conn, snapshot: Snapshot, output: str, targets: str | None = None):
    """Set-based pricing; return only after checking unique effective contracts."""
    if not output.replace("_", "").isalnum():
        raise ValueError("Invalid internal output identifier")
    filename = "recovery_patches.sql" if targets else "recovery_full.sql"
    query = (SQL_ROOT / filename).read_text(encoding="utf-8")
    if targets:
        if not targets.replace("_", "").isalnum():
            raise ValueError("Invalid internal targets identifier")
        query = query.replace("{targets}", targets)
    conn.execute(f"CREATE OR REPLACE TEMP TABLE {output} AS {query}", {
        "watermark": snapshot.source_watermark, "observed_at": snapshot.observed_at,
    })
    invalid = conn.execute(f"SELECT COUNT(*) FROM {output} WHERE contract_matches <> 1").fetchone()[0]
    if invalid:
        raise ValueError(f"{invalid} recovery records lack exactly one effective contract")


def full_rebuild(conn, snapshot: Snapshot = FOLLOWUP, output: str = "full_reference_ledger"):
    pricing_computation(conn, snapshot, "full_prices")
    conn.execute(f"CREATE OR REPLACE TABLE {output} AS SELECT {LEDGER_SELECTION} FROM full_prices")


def _observed_copy(conn, output: str = "original_observed_ledger"):
    conn.execute(f"CREATE OR REPLACE TABLE {output} AS SELECT * FROM recon_visible")


def initial_derived_ledger(conn, observed: str, output: str, temporary: bool = False):
    """Keep observed fields unchanged, including duplicate occurrences before repair."""
    modifier = "TEMP " if temporary else ""
    conn.execute(f"""
        CREATE OR REPLACE {modifier}TABLE {output} AS
        SELECT CASE WHEN ROW_NUMBER() OVER (
                   PARTITION BY source_event_id ORDER BY available_at, metering_id
               ) = 1 THEN 'bill_' || source_event_id
                   ELSE 'extra_' || metering_id END AS billing_record_id,
               source_event_id AS event_id, customer_id, api_product, event_timestamp,
               usage_units, contract_version, unit_price_usd, charge_usd
        FROM {observed}
    """)


def prepare_recovery(
    conn, scenario_signature: str, snapshot: Snapshot = FOLLOWUP,
    recovery_version: str = RECOVERY_VERSION,
):
    """Validate saved detection evidence and create a derived starting ledger once."""
    if snapshot != FOLLOWUP:
        raise ValueError("Recovery requires the named follow-up snapshot")
    existing = conn.execute("""
        SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'recovery_context'
    """).fetchone()[0]
    if existing:
        identity = conn.execute(
            "SELECT scenario_sha256, recovery_version FROM recovery_context"
        ).fetchone()
        if identity != (scenario_signature, recovery_version):
            raise ValueError("Recovery identity changed; create a separate recovery output")
        return
    reconcile_connection(conn, snapshot)
    # Compare actual exception evidence to saved Phase 2 discrepancy records.
    mismatches = conn.execute("""
        WITH saved AS (
            SELECT event_id, exception_type, snapshot_status, expected_charge_usd,
                   observed_charge_usd, estimated_charge_difference_usd, occurrence_ids
            FROM reconciliation_exceptions
            WHERE snapshot_name = ? AND observed_at = ? AND source_watermark = ?
        ), detected AS (
            SELECT event_id, exception_type, snapshot_status, expected_charge_usd,
                   observed_charge_usd, estimated_charge_difference_usd, occurrence_ids
            FROM recon_exceptions
        )
        SELECT COUNT(*) FROM (
            (SELECT * FROM saved EXCEPT ALL SELECT * FROM detected)
            UNION ALL (SELECT * FROM detected EXCEPT ALL SELECT * FROM saved)
        )
    """, [snapshot.name, snapshot.observed_at, snapshot.source_watermark]).fetchone()[0]
    if mismatches:
        raise ValueError("Saved follow-up discrepancy evidence is stale; recovery refused")
    conn.execute("""
        CREATE TABLE recovery_context (
            scenario_sha256 VARCHAR, recovery_version VARCHAR, snapshot_name VARCHAR,
            observed_at TIMESTAMP, source_watermark TIMESTAMP, label VARCHAR
        )
    """)
    conn.execute("INSERT INTO recovery_context VALUES (?, ?, ?, ?, ?, ?)", [
        scenario_signature, recovery_version, snapshot.name, snapshot.observed_at,
        snapshot.source_watermark, "proposed/simulated billing adjustments",
    ])
    conn.execute("""
        CREATE TABLE recovery_manifest AS SELECT * FROM recon_exceptions;
        CREATE TABLE recovery_targets AS
        SELECT e.event_id, STRING_AGG(DISTINCT e.exception_type, ', ' ORDER BY e.exception_type)
                   AS anomaly_types,
               STRING_AGG(DISTINCT e.evidence, ' | ' ORDER BY e.evidence) AS evidence
        FROM recovery_manifest e JOIN source_usage s ON e.event_id = s.event_id
        WHERE e.snapshot_status = 'unresolved' AND s.billable
          AND e.exception_type IN ('missing', 'duplicate', 'incorrect_price', 'metering_mismatch')
        GROUP BY e.event_id;
        CREATE UNIQUE INDEX recovery_event ON recovery_targets(event_id);
        CREATE TABLE recovery_diagnostics AS
        SELECT e.*, CASE WHEN e.exception_type = 'pending_late' THEN 'deferred_pending'
                        ELSE 'quarantined_unresolved' END AS recovery_status
        FROM recovery_manifest e LEFT JOIN source_usage s ON e.event_id = s.event_id
        WHERE e.exception_type = 'pending_late' OR s.event_id IS NULL OR NOT s.billable;
        CREATE TABLE recovery_pending AS
        SELECT DISTINCT event_id FROM recovery_manifest WHERE snapshot_status = 'pending';
        CREATE TABLE recovery_quarantine AS
        SELECT DISTINCT event_id FROM recovery_diagnostics WHERE recovery_status = 'quarantined_unresolved';
    """)
    unknown = conn.execute("""
        SELECT COUNT(*) FROM recovery_manifest e JOIN source_usage s ON e.event_id = s.event_id
        WHERE e.snapshot_status = 'unresolved' AND s.billable
          AND e.exception_type NOT IN ('missing', 'duplicate', 'incorrect_price', 'metering_mismatch')
    """).fetchone()[0]
    if unknown:
        raise ValueError("Unsupported billable anomaly; automatic recovery refused")
    _observed_copy(conn)
    initial_derived_ledger(conn, "original_observed_ledger", "initial_billing_ledger")
    conn.execute("CREATE TABLE targeted_billing_ledger AS SELECT * FROM initial_billing_ledger")
    conn.execute("CREATE UNIQUE INDEX billing_record ON targeted_billing_ledger(billing_record_id)")
    conn.execute("""
        CREATE TABLE recovery_actions (
            action_key VARCHAR PRIMARY KEY, run_id VARCHAR, recovery_version VARCHAR,
            event_id VARCHAR UNIQUE, customer_id VARCHAR, api_product VARCHAR,
            anomaly_types VARCHAR, original_status VARCHAR, original_occurrence_ids VARCHAR,
            retained_occurrence_id VARCHAR, observed_charge_usd DECIMAL(18,6),
            corrected_charge_usd DECIMAL(18,6), recovery_adjustment_usd DECIMAL(18,6),
            corrected_contract_version VARCHAR, corrected_unit_price_usd DECIMAL(12,6),
            corrected_usage_units BIGINT, reason VARCHAR, action_status VARCHAR,
            processing_timestamp TIMESTAMP, timestamp_semantics VARCHAR
        )
    """)


def merge_patches(conn, ledger: str, patches: str):
    """Replace only confirmed affected event IDs, removing their extra occurrences."""
    conn.execute(f"DELETE FROM {ledger} WHERE event_id IN (SELECT event_id FROM {patches})")
    conn.execute(f"INSERT INTO {ledger} SELECT {LEDGER_SELECTION} FROM {patches}")


def apply_targeted_recovery(conn, snapshot: Snapshot = FOLLOWUP):
    """Atomic, idempotent patches and one deterministic action per affected event."""
    if snapshot != FOLLOWUP:
        raise ValueError("Recovery requires the named follow-up snapshot")
    conn.execute("BEGIN TRANSACTION")
    try:
        conn.execute("""
            CREATE OR REPLACE TEMP TABLE unapplied_targets AS
            SELECT t.* FROM recovery_targets t
            LEFT JOIN recovery_actions a ON t.event_id = a.event_id
            WHERE a.action_key IS NULL
        """)
        pricing_computation(conn, snapshot, "target_prices", "unapplied_targets")
        conn.execute("""
            CREATE OR REPLACE TEMP TABLE recovery_observed_events AS
            SELECT source_event_id AS event_id, SUM(charge_usd)::DECIMAL(18,6) AS observed_charge_usd,
                   COUNT(*) AS occurrences,
                   STRING_AGG(metering_id, ', ' ORDER BY available_at, metering_id) AS occurrence_ids,
                   FIRST(metering_id ORDER BY available_at, metering_id) AS retained_occurrence_id
            FROM original_observed_ledger GROUP BY source_event_id
        """)
        conn.execute("""
            INSERT INTO recovery_actions
            SELECT SHA256(c.scenario_sha256 || '|' || c.recovery_version || '|' ||
                          c.snapshot_name || '|' || p.event_id),
                   SHA256(c.scenario_sha256 || '|' || c.recovery_version || '|' || c.snapshot_name),
                   c.recovery_version, p.event_id, p.customer_id, p.api_product,
                   t.anomaly_types,
                   CASE WHEN COALESCE(o.occurrences, 0) = 0 THEN 'missing_metering'
                        WHEN COALESCE(o.observed_charge_usd, 0) = 0 AND p.charge_usd > 0
                             THEN 'missing_recorded_charge'
                        ELSE 'observed_with_exception' END,
                   o.occurrence_ids, o.retained_occurrence_id,
                   COALESCE(o.observed_charge_usd, 0), p.charge_usd,
                   (p.charge_usd - COALESCE(o.observed_charge_usd, 0))::DECIMAL(18,6),
                   p.contract_version, p.unit_price_usd, p.usage_units,
                   'Derived ledger only: restore eligible missing metering, retain the earliest occurrence, '
                   || 'suppress extras, and apply the source-event-time contract. Evidence: ' || t.evidence,
                   'proposed_simulated', c.observed_at, 'simulated processing at fixed follow-up snapshot'
            FROM target_prices p JOIN unapplied_targets t ON p.event_id = t.event_id
            LEFT JOIN recovery_observed_events o ON p.event_id = o.event_id
            CROSS JOIN recovery_context c
            ON CONFLICT (action_key) DO NOTHING
        """)
        merge_patches(conn, "targeted_billing_ledger", "target_prices")
        # Quarantined traffic is preserved in raw/diagnostic tables. It is never billed.
        conn.execute("""
            DELETE FROM targeted_billing_ledger
            WHERE event_id IN (SELECT event_id FROM recovery_quarantine)
        """)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    conn.execute("""
        CREATE OR REPLACE VIEW corrected_metering AS
        SELECT l.billing_record_id AS metering_id, l.event_id AS source_event_id,
               l.customer_id, l.api_product, l.event_timestamp, c.observed_at AS metered_at,
               l.usage_units, l.contract_version, l.unit_price_usd, l.charge_usd,
               c.observed_at AS available_at, c.recovery_version AS scenario_version
        FROM targeted_billing_ledger l CROSS JOIN recovery_context c
    """)


def verify_recovery(conn) -> dict:
    """Compare all authoritative columns, aggregate units/money, and reconciliation."""
    conn.execute("""
        CREATE OR REPLACE VIEW finalized_reference_ledger AS
        SELECT * FROM full_reference_ledger WHERE event_id NOT IN (SELECT event_id FROM recovery_pending)
    """)
    differences = conn.execute(f"""
        SELECT COUNT(*) FROM (
            (SELECT {LEDGER_SELECTION} FROM finalized_reference_ledger
             EXCEPT ALL SELECT {LEDGER_SELECTION} FROM targeted_billing_ledger)
            UNION ALL
            (SELECT {LEDGER_SELECTION} FROM targeted_billing_ledger
             EXCEPT ALL SELECT {LEDGER_SELECTION} FROM finalized_reference_ledger)
        )
    """).fetchone()[0]
    duplicate_events = conn.execute("""
        SELECT COUNT(*) FROM (SELECT event_id FROM targeted_billing_ledger
                              GROUP BY event_id HAVING COUNT(*) <> 1)
    """).fetchone()[0]
    corrected = reconcile_connection(conn, FOLLOWUP, "corrected_metering")
    unresolved = [row for row in corrected.exceptions if row["snapshot_status"] != "pending"]
    aggregate_differences = 0
    for dimensions in ("customer_id", "api_product", "customer_id, api_product"):
        query = f"SELECT {dimensions}, COUNT(*), SUM(usage_units), SUM(charge_usd) FROM {{table}} GROUP BY {dimensions}"
        aggregate_differences += conn.execute(f"""
            SELECT COUNT(*) FROM (
                ({query.format(table='finalized_reference_ledger')}
                 EXCEPT ALL {query.format(table='targeted_billing_ledger')})
                UNION ALL
                ({query.format(table='targeted_billing_ledger')}
                 EXCEPT ALL {query.format(table='finalized_reference_ledger')})
            )
        """).fetchone()[0]
    original = reconcile_connection(conn, FOLLOWUP)
    saved = conn.execute("SELECT COUNT(*) FROM recovery_manifest").fetchone()[0]
    if len(original.exceptions) != saved:
        raise ValueError("Original exceptions changed during recovery")
    result = {
        "event_differences": differences, "aggregate_differences": aggregate_differences,
        "duplicate_corrected_events": duplicate_events,
        "original_exception_rows": len(original.exceptions),
        "corrected_unresolved_exceptions": len(unresolved),
        "pending_events": conn.execute("SELECT COUNT(*) FROM recovery_pending").fetchone()[0],
        "unresolved_diagnostic_events": conn.execute("SELECT COUNT(*) FROM recovery_quarantine").fetchone()[0],
    }
    if differences or aggregate_differences or duplicate_events or unresolved:
        raise ValueError(f"Recovery correctness verification failed: {result}")
    conn.execute("""
        CREATE OR REPLACE TABLE recovery_verification (
            event_differences BIGINT, aggregate_differences BIGINT,
            duplicate_corrected_events BIGINT, original_exception_rows BIGINT,
            corrected_unresolved_exceptions BIGINT, pending_events BIGINT,
            unresolved_diagnostic_events BIGINT
        )
    """)
    conn.execute("INSERT INTO recovery_verification VALUES (?, ?, ?, ?, ?, ?, ?)", list(result.values()))
    return result


def financial_summaries(conn):
    """Keep pending amounts separate and quarantine amounts unresolved."""
    for suffix, dimensions in (
        ("customer", "customer_id"), ("product", "api_product"),
        ("customer_product", "customer_id, api_product"),
    ):
        keys = dimensions.split(", ")
        observed_keys = ", ".join(f"COALESCE(s.{key}, o.{key}) AS {key}" for key in keys)
        conn.execute(f"""
            CREATE OR REPLACE TABLE recovery_{suffix}_summary AS
            WITH expected AS (
                SELECT {dimensions}, COUNT(*) AS expected_billable_events,
                       SUM(usage_units)::BIGINT AS expected_billable_units,
                       SUM(charge_usd)::DECIMAL(18,6) AS expected_charge_usd
                FROM full_reference_ledger GROUP BY {dimensions}
            ), pending AS (
                SELECT {dimensions}, COUNT(*) AS pending_events,
                       SUM(charge_usd)::DECIMAL(18,6) AS pending_expected_charge_usd
                FROM full_reference_ledger WHERE event_id IN (SELECT event_id FROM recovery_pending)
                GROUP BY {dimensions}
            ), observed_rows AS (
                SELECT {observed_keys}, o.charge_usd FROM original_observed_ledger o
                LEFT JOIN source_usage s ON o.source_event_id = s.event_id
            ), observed AS (
                SELECT {dimensions}, COUNT(*) AS observed_occurrences,
                       SUM(charge_usd)::DECIMAL(18,6) AS observed_charge_usd
                FROM observed_rows GROUP BY {dimensions}
            ), corrected AS (
                SELECT {dimensions}, COUNT(*) AS corrected_billable_events,
                       SUM(usage_units)::BIGINT AS corrected_billable_units,
                       SUM(charge_usd)::DECIMAL(18,6) AS corrected_charge_usd
                FROM targeted_billing_ledger GROUP BY {dimensions}
            ), adjustments AS (
                SELECT {dimensions}, COUNT(*) AS recovery_actions,
                       SUM(recovery_adjustment_usd)::DECIMAL(18,6) AS recovery_adjustment_usd
                FROM recovery_actions GROUP BY {dimensions}
            ), all_keys AS (
                SELECT {dimensions} FROM expected UNION SELECT {dimensions} FROM observed
            )
            SELECT k.*, COALESCE(e.expected_billable_events, 0) AS expected_billable_events,
                   COALESCE(e.expected_billable_units, 0) AS expected_billable_units,
                   COALESCE(o.observed_occurrences, 0) AS observed_occurrences,
                   COALESCE(r.corrected_billable_events, 0) AS corrected_billable_events,
                   COALESCE(r.corrected_billable_units, 0) AS corrected_billable_units,
                   COALESCE(a.recovery_actions, 0) AS recovery_actions,
                   COALESCE(p.pending_events, 0) AS pending_events,
                   COALESCE(e.expected_charge_usd, 0)::DECIMAL(18,6) AS expected_charge_usd,
                   COALESCE(p.pending_expected_charge_usd, 0)::DECIMAL(18,6) AS pending_expected_charge_usd,
                   (COALESCE(e.expected_charge_usd, 0) - COALESCE(p.pending_expected_charge_usd, 0))
                       ::DECIMAL(18,6) AS finalized_expected_charge_usd,
                   COALESCE(o.observed_charge_usd, 0)::DECIMAL(18,6) AS observed_charge_usd,
                   COALESCE(r.corrected_charge_usd, 0)::DECIMAL(18,6) AS corrected_charge_usd,
                   COALESCE(a.recovery_adjustment_usd, 0)::DECIMAL(18,6) AS recovery_adjustment_usd,
                   (COALESCE(o.observed_charge_usd, 0) - COALESCE(e.expected_charge_usd, 0)
                    + COALESCE(p.pending_expected_charge_usd, 0))::DECIMAL(18,6) AS observed_minus_expected_usd,
                   (COALESCE(r.corrected_charge_usd, 0) - COALESCE(o.observed_charge_usd, 0)
                    - COALESCE(a.recovery_adjustment_usd, 0))::DECIMAL(18,6) AS unresolved_adjustment_gap_usd
            FROM all_keys k LEFT JOIN expected e USING ({dimensions})
            LEFT JOIN pending p USING ({dimensions}) LEFT JOIN observed o USING ({dimensions})
            LEFT JOIN corrected r USING ({dimensions}) LEFT JOIN adjustments a USING ({dimensions})
        """)
    columns = [name for name, *_ in conn.execute("DESCRIBE recovery_customer_summary").fetchall()
               if name != "customer_id"]
    conn.execute("CREATE OR REPLACE TABLE recovery_totals AS SELECT " + ", ".join(
        f"SUM({name})::{'DECIMAL(18,6)' if name.endswith('_usd') else 'BIGINT'} AS {name}"
        for name in columns
    ) + " FROM recovery_customer_summary")


def read_recovery_summary(path: Path) -> dict:
    with duckdb.connect(str(path), read_only=True) as conn:
        return {
            "totals": rows_as_dicts(conn, "SELECT * FROM recovery_totals")[0],
            "verification": rows_as_dicts(conn, "SELECT * FROM recovery_verification")[0],
            "benchmark": rows_as_dicts(conn, "SELECT * FROM recovery_benchmark_summary ORDER BY scope, approach"),
        }

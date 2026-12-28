import csv
from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
from pathlib import Path
import shutil

import duckdb
import pytest

from src.contracts import generate_contracts
from src.database import SCHEMA_SQL, build_database
from src.reconcile import build_scenario, export_reports
from src.reconciliation import FOLLOWUP, INITIAL, reconcile_connection
from src.recover import build_recovery, export_recovery_reports
from src.recovery import (
    LEDGER_SELECTION, RECOVERY_VERSION, apply_targeted_recovery, financial_summaries,
    full_rebuild, prepare_recovery, verify_recovery,
)
from src.recovery_benchmark import benchmark_recovery
from src.scenarios import file_signature


def _rows(conn, table):
    return conn.execute(f"SELECT * FROM {table} ORDER BY ALL").fetchall()


@pytest.fixture(scope="module")
def full_files(tmp_path_factory):
    root = tmp_path_factory.mktemp("recovery_full")
    baseline = build_database(root / "baseline.duckdb")
    scenario = build_scenario(baseline, root / "reconciliation.duckdb")
    historical = export_reports(scenario, root / "reconciliation_reports")
    signatures = {path: file_signature(path) for path in [baseline, scenario, *historical.glob("*.csv")]}
    recovery = build_recovery(scenario, root / "recovery.duckdb", baseline, run_benchmark=False)
    assert {path: file_signature(path) for path in signatures} == signatures
    return baseline, scenario, recovery


@pytest.fixture
def full_conn(full_files):
    with duckdb.connect(str(full_files[2]), read_only=True, config={"threads": 1}) as conn:
        yield conn


@pytest.fixture
def mutable_full(full_files, tmp_path):
    path = tmp_path / "recovery.duckdb"
    shutil.copyfile(full_files[2], path)
    with duckdb.connect(str(path), config={"threads": 1}) as conn:
        yield conn


def test_full_scenario_exact_recovery_and_event_level_equality(full_conn):
    assert full_conn.execute("""
        SELECT COUNT(*), COUNT(DISTINCT event_id), SUM(usage_units), SUM(charge_usd)
        FROM targeted_billing_ledger
    """).fetchone() == (82_767, 82_767, 116_083, Decimal("2029.748850"))
    assert full_conn.execute(f"SELECT {LEDGER_SELECTION} FROM full_reference_ledger ORDER BY event_id").fetchall() == (
        full_conn.execute(f"SELECT {LEDGER_SELECTION} FROM targeted_billing_ledger ORDER BY event_id").fetchall()
    )
    assert full_conn.execute("""
        SELECT event_differences, aggregate_differences, original_exception_rows,
               corrected_unresolved_exceptions, pending_events, unresolved_diagnostic_events
        FROM recovery_verification
    """).fetchone() == (0, 0, 275, 0, 0, 0)


def test_exact_repaired_ids_and_anomaly_counts(full_conn):
    assert dict(full_conn.execute("""
        SELECT anomaly_types, COUNT(*) FROM recovery_actions GROUP BY anomaly_types
    """).fetchall()) == {"missing": 200, "duplicate": 50, "incorrect_price": 25}
    actions = {row[0] for row in full_conn.execute("SELECT event_id FROM recovery_actions").fetchall()}
    detected = {row[0] for row in full_conn.execute("""
        SELECT event_id FROM reconciliation_exceptions WHERE snapshot_name = 'followup'
    """).fetchall()}
    assert actions == detected
    assert len(actions) == 275


def test_corrected_reconciliation_zero_raw_reconciliation_unchanged(full_conn):
    assert reconcile_connection(full_conn, FOLLOWUP, "corrected_metering").exceptions == []
    original = reconcile_connection(full_conn, FOLLOWUP)
    assert len(original.exceptions) == 275
    assert original.totals["missing_count"] == 200
    assert original.totals["duplicate_occurrences"] == 50
    assert original.totals["pricing_exceptions"] == 25
    initial = reconcile_connection(full_conn, INITIAL)
    assert initial.totals["pending_late_count"] == 75


def test_raw_evidence_and_historical_reports_unchanged(full_files, full_conn):
    with duckdb.connect(str(full_files[1]), read_only=True) as original:
        for table in ("source_usage", "pricing_contracts", "faulty_metering", "metering_usage",
                      "reconciliation_exceptions", "fault_manifest", "delivery_expectations"):
            assert _rows(original, table) == _rows(full_conn, table)


def test_resolved_late_events_and_unaffected_records_not_recomputed(full_conn):
    assert full_conn.execute("""
        SELECT COUNT(*) FROM recovery_actions a JOIN fault_manifest f ON a.event_id = f.event_id
        WHERE f.fault_type = 'pending_late'
    """).fetchone()[0] == 0
    assert full_conn.execute("""
        SELECT COUNT(*) FROM targeted_billing_ledger t JOIN initial_billing_ledger i
          ON t.billing_record_id = i.billing_record_id
        WHERE t.event_id NOT IN (SELECT event_id FROM recovery_targets)
          AND (t.customer_id IS DISTINCT FROM i.customer_id
           OR t.api_product IS DISTINCT FROM i.api_product
           OR t.event_timestamp IS DISTINCT FROM i.event_timestamp
           OR t.usage_units IS DISTINCT FROM i.usage_units
           OR t.contract_version IS DISTINCT FROM i.contract_version
           OR t.unit_price_usd IS DISTINCT FROM i.unit_price_usd
           OR t.charge_usd IS DISTINCT FROM i.charge_usd)
    """).fetchone()[0] == 0
    assert full_conn.execute("""
        SELECT COUNT(*) FROM targeted_billing_ledger t JOIN fault_manifest f ON t.event_id = f.event_id
        WHERE f.fault_type = 'pending_late'
    """).fetchone()[0] == 75


def test_nonbillable_never_billed(full_conn):
    assert full_conn.execute("""
        SELECT COUNT(*) FROM targeted_billing_ledger t JOIN source_usage s ON t.event_id = s.event_id
        WHERE NOT s.billable
    """).fetchone()[0] == 0
    assert full_conn.execute("SELECT COUNT(*) FROM source_usage WHERE NOT billable").fetchone()[0] == 17_233


def test_exact_adjustment_signs_and_customer_product_aggregates(full_conn):
    assert dict(full_conn.execute("""
        SELECT anomaly_types, SUM(recovery_adjustment_usd) FROM recovery_actions GROUP BY anomaly_types
    """).fetchall()) == {
        "missing": Decimal("4.797950"), "duplicate": Decimal("-1.398325"),
        "incorrect_price": Decimal("-0.250000"),
    }
    for table, groups in (("recovery_customer_summary", 10), ("recovery_product_summary", 3),
                          ("recovery_customer_product_summary", 30)):
        assert full_conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == groups
        assert full_conn.execute(f"""
            SELECT SUM(expected_charge_usd), SUM(observed_charge_usd), SUM(corrected_charge_usd),
                   SUM(recovery_adjustment_usd), SUM(observed_minus_expected_usd),
                   SUM(unresolved_adjustment_gap_usd) FROM {table}
        """).fetchone() == (
            Decimal("2029.748850"), Decimal("2026.599225"), Decimal("2029.748850"),
            Decimal("3.149625"), Decimal("-3.149625"), Decimal("0.000000"),
        )


def test_audit_keys_evidence_and_simulated_timestamp(full_conn):
    signature = full_conn.execute("SELECT scenario_sha256 FROM recovery_context").fetchone()[0]
    rows = full_conn.execute("""
        SELECT action_key, event_id, observed_charge_usd, corrected_charge_usd,
               recovery_adjustment_usd, reason, processing_timestamp, action_status
        FROM recovery_actions
    """).fetchall()
    for key, event, observed, corrected, adjustment, reason, timestamp, status in rows:
        assert key == hashlib.sha256(
            f"{signature}|{RECOVERY_VERSION}|followup|{event}".encode()
        ).hexdigest()
        assert adjustment == corrected - observed
        assert isinstance(adjustment, Decimal)
        assert timestamp == FOLLOWUP.observed_at
        assert status == "proposed_simulated"
        assert "Evidence:" in reason
    assert full_conn.execute("SELECT COUNT(DISTINCT action_key) FROM recovery_actions").fetchone()[0] == 275


def test_idempotent_repeated_recovery_and_identity_guard(mutable_full):
    before = {table: _rows(mutable_full, table) for table in (
        "targeted_billing_ledger", "recovery_actions", "source_usage", "faulty_metering",
        "reconciliation_exceptions",
    )}
    signature = mutable_full.execute("SELECT scenario_sha256 FROM recovery_context").fetchone()[0]
    prepare_recovery(mutable_full, signature)
    apply_targeted_recovery(mutable_full)
    apply_targeted_recovery(mutable_full)
    assert {table: _rows(mutable_full, table) for table in before} == before
    with pytest.raises(ValueError, match="identity changed"):
        prepare_recovery(mutable_full, signature, recovery_version="different_version")


@pytest.fixture
def small_conn():
    """Hand-written source events and prices, with three disjoint observed faults."""
    with duckdb.connect(config={"threads": 1}) as conn:
        conn.execute(SCHEMA_SQL)
        conn.register("contracts", generate_contracts())
        conn.execute("INSERT INTO pricing_contracts SELECT * FROM contracts")
        specifications = (
            ("before_change", datetime(2026, 1, 15, 23, 59, 59), "web_search", 3, "v1", Decimal("0.005000")),
            ("at_change", datetime(2026, 1, 16), "web_search", 2, "v2", Decimal("0.004750")),
            ("missing_meter", datetime(2026, 1, 20), "web_search", 1, "v2", Decimal("0.004750")),
            ("duplicate", datetime(2026, 1, 21), "research", 2, "v2", Decimal("0.023750")),
            ("resolved_late", datetime(2026, 1, 25), "finance_research", 3, "v2", Decimal("0.038000")),
        )
        for event, timestamp, product, units, version, price in specifications:
            ingestion = timestamp + timedelta(seconds=20)
            conn.execute("INSERT INTO source_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                event, "synthetic_customer_01", product, timestamp, ingestion,
                "success", "production", True, units,
            ])
            conn.execute("INSERT INTO metering_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                "meter_" + event, event, "synthetic_customer_01", product, timestamp,
                datetime(2026, 2, 1, 12) if event == "resolved_late" else ingestion + timedelta(seconds=5),
                units, version, price, units * price,
            ])
        conn.execute("""
            INSERT INTO source_usage VALUES ('free_evaluation', 'synthetic_customer_01', 'web_search',
                TIMESTAMP '2026-01-27', TIMESTAMP '2026-01-27 00:00:20', 'success', 'evaluation', FALSE, 1);
            CREATE TABLE faulty_metering AS SELECT *, metered_at AS available_at,
                'synthetic_fixture' AS scenario_version FROM metering_usage;
            DELETE FROM faulty_metering WHERE source_event_id = 'missing_meter';
            INSERT INTO faulty_metering
            SELECT 'extra_duplicate', source_event_id, customer_id, api_product, event_timestamp,
                metered_at, usage_units, contract_version, unit_price_usd, charge_usd,
                available_at + INTERVAL '1 microsecond', scenario_version
            FROM faulty_metering WHERE source_event_id = 'duplicate';
            UPDATE faulty_metering SET contract_version = 'v1',
                charge_usd = charge_usd + CAST('0.000001' AS DECIMAL(18,6))
            WHERE source_event_id = 'at_change';
            CREATE TABLE delivery_expectations AS
            SELECT event_id, ingestion_timestamp + INTERVAL '15 minutes' AS expected_by
            FROM source_usage WHERE billable;
        """)
        yield conn


def _save_manifest(conn):
    reconcile_connection(conn, FOLLOWUP)
    conn.execute("CREATE OR REPLACE TABLE reconciliation_exceptions AS SELECT * FROM recon_exceptions")


def _recover_fixture(conn):
    _save_manifest(conn)
    prepare_recovery(conn, "fixture_signature")
    full_rebuild(conn)
    apply_targeted_recovery(conn)
    result = verify_recovery(conn)
    financial_summaries(conn)
    return result


def test_effective_date_prices_missing_meter_and_duplicate_retention(small_conn):
    result = _recover_fixture(small_conn)
    assert result["event_differences"] == 0
    assert dict(small_conn.execute("SELECT event_id, charge_usd FROM targeted_billing_ledger").fetchall()) == {
        "before_change": Decimal("0.015000"), "at_change": Decimal("0.009500"),
        "missing_meter": Decimal("0.004750"), "duplicate": Decimal("0.047500"),
        "resolved_late": Decimal("0.114000"),
    }
    assert small_conn.execute("""
        SELECT original_status, observed_charge_usd, corrected_charge_usd FROM recovery_actions
        WHERE event_id = 'missing_meter'
    """).fetchone() == ("missing_metering", Decimal("0.000000"), Decimal("0.004750"))
    assert small_conn.execute("""
        SELECT retained_occurrence_id, recovery_adjustment_usd FROM recovery_actions WHERE event_id = 'duplicate'
    """).fetchone() == ("meter_duplicate", Decimal("-0.047500"))
    assert small_conn.execute("SELECT COUNT(*) FROM recovery_actions WHERE event_id = 'before_change'").fetchone()[0] == 0


def test_missing_recorded_charge_is_not_missing_source_or_meter(small_conn):
    small_conn.execute("UPDATE faulty_metering SET charge_usd = 0 WHERE source_event_id = 'at_change'")
    _recover_fixture(small_conn)
    assert small_conn.execute("""
        SELECT original_status, anomaly_types, recovery_adjustment_usd FROM recovery_actions WHERE event_id = 'at_change'
    """).fetchone() == ("missing_recorded_charge", "incorrect_price", Decimal("0.009500"))


def test_pending_event_remains_unbilled_and_excluded_from_finalized_gap(small_conn):
    small_conn.execute("""
        UPDATE delivery_expectations SET expected_by = TIMESTAMP '2026-02-02 03:00'
        WHERE event_id = 'missing_meter'
    """)
    result = _recover_fixture(small_conn)
    assert result["pending_events"] == 1
    assert small_conn.execute("SELECT COUNT(*) FROM targeted_billing_ledger WHERE event_id = 'missing_meter'").fetchone()[0] == 0
    assert small_conn.execute("SELECT COUNT(*) FROM recovery_actions WHERE event_id = 'missing_meter'").fetchone()[0] == 0
    assert small_conn.execute("SELECT recovery_status FROM recovery_diagnostics").fetchone()[0] == "deferred_pending"
    assert small_conn.execute("""
        SELECT pending_expected_charge_usd, unresolved_adjustment_gap_usd FROM recovery_totals
    """).fetchone() == (Decimal("0.004750"), Decimal("0.000000"))
    with pytest.raises(ValueError, match="fully finalized"):
        benchmark_recovery(small_conn)


@pytest.mark.parametrize("kind", ["orphan", "nonbillable"])
def test_unexpected_traffic_preserved_quarantined_and_never_billed(small_conn, kind):
    event = "missing_source" if kind == "orphan" else "free_evaluation"
    small_conn.execute("""
        INSERT INTO faulty_metering
        SELECT 'unexpected_occurrence', ?, customer_id, api_product, event_timestamp,
               metered_at, usage_units, contract_version, unit_price_usd,
               CAST('0.010000' AS DECIMAL(18,6)), available_at, scenario_version
        FROM faulty_metering WHERE source_event_id = 'at_change'
    """, [event])
    original_rows = _rows(small_conn, "faulty_metering")
    result = _recover_fixture(small_conn)
    assert _rows(small_conn, "faulty_metering") == original_rows
    assert result["unresolved_diagnostic_events"] == 1
    assert small_conn.execute("SELECT COUNT(*) FROM targeted_billing_ledger WHERE event_id = ?", [event]).fetchone()[0] == 0
    assert small_conn.execute("SELECT COUNT(*) FROM recovery_actions WHERE event_id = ?", [event]).fetchone()[0] == 0
    assert small_conn.execute("SELECT COUNT(*) FROM original_observed_ledger WHERE source_event_id = ?", [event]).fetchone()[0] == 1
    assert small_conn.execute("SELECT unresolved_adjustment_gap_usd FROM recovery_totals").fetchone()[0] == Decimal("-0.010000")
    assert small_conn.execute("SELECT recovery_status FROM recovery_diagnostics WHERE event_id = ?", [event]).fetchone()[0] == "quarantined_unresolved"


def test_full_oracle_does_not_depend_on_observed_charges(small_conn):
    full_rebuild(small_conn)
    before = _rows(small_conn, "full_reference_ledger")
    small_conn.execute("UPDATE faulty_metering SET charge_usd = CAST('999.123456' AS DECIMAL(18,6))")
    full_rebuild(small_conn)
    assert _rows(small_conn, "full_reference_ledger") == before


def test_overlapping_faults_generate_one_action_and_one_adjustment(small_conn):
    small_conn.execute("""
        UPDATE faulty_metering SET charge_usd = charge_usd + CAST('0.000001' AS DECIMAL(18,6)),
            contract_version = 'invalid' WHERE source_event_id = 'duplicate'
    """)
    _recover_fixture(small_conn)
    assert small_conn.execute("SELECT COUNT(*) FROM recovery_actions WHERE event_id = 'duplicate'").fetchone()[0] == 1
    assert small_conn.execute("""
        SELECT anomaly_types, recovery_adjustment_usd FROM recovery_actions WHERE event_id = 'duplicate'
    """).fetchone() == ("duplicate, incorrect_price", Decimal("-0.047502"))
    assert small_conn.execute("SELECT unresolved_adjustment_gap_usd FROM recovery_totals").fetchone()[0] == 0


def test_recovery_rollback_on_invalid_contract(small_conn):
    _save_manifest(small_conn)
    prepare_recovery(small_conn, "fixture_signature")
    before = _rows(small_conn, "targeted_billing_ledger")
    small_conn.execute("DELETE FROM pricing_contracts WHERE api_product = 'research'")
    with pytest.raises(ValueError, match="exactly one effective contract"):
        apply_targeted_recovery(small_conn)
    assert _rows(small_conn, "targeted_billing_ledger") == before
    assert small_conn.execute("SELECT COUNT(*) FROM recovery_actions").fetchone()[0] == 0


def test_stale_discrepancy_manifest_is_rejected(small_conn):
    _save_manifest(small_conn)
    small_conn.execute("UPDATE faulty_metering SET charge_usd = 0 WHERE source_event_id = 'at_change'")
    with pytest.raises(ValueError, match="evidence is stale"):
        prepare_recovery(small_conn, "fixture_signature")


def test_initial_snapshot_is_never_recovered(small_conn):
    with pytest.raises(ValueError, match="follow-up snapshot"):
        prepare_recovery(small_conn, "fixture_signature", INITIAL)
    with pytest.raises(ValueError, match="follow-up snapshot"):
        apply_targeted_recovery(small_conn, INITIAL)


def test_benchmark_measured_parameters_samples_and_correctness(small_conn):
    _recover_fixture(small_conn)
    before = _rows(small_conn, "targeted_billing_ledger")
    actions = _rows(small_conn, "recovery_actions")
    with pytest.raises(ValueError, match="five"):
        benchmark_recovery(small_conn, iterations=4)
    benchmark_recovery(small_conn, iterations=5, threads=1)
    assert _rows(small_conn, "targeted_billing_ledger") == before
    assert _rows(small_conn, "recovery_actions") == actions
    assert small_conn.execute("SELECT COUNT(*) FROM recovery_benchmark_trials").fetchone()[0] == 20
    assert small_conn.execute("""
        SELECT COUNT(*) FROM recovery_benchmark_summary
        WHERE iterations = 5 AND median_seconds > 0 AND min_seconds <= median_seconds
          AND median_seconds <= max_seconds AND threads = 1
    """).fetchone()[0] == 4
    assert dict(small_conn.execute("""
        SELECT approach, MIN(records_recomputed) FROM recovery_benchmark_summary GROUP BY approach
    """).fetchall()) == {"full": 5, "targeted": 3}
    assert small_conn.execute("SELECT status FROM recovery_benchmark_status").fetchone()[0] == "measured"


def test_csv_precision_and_rerun_action_identity(full_files, tmp_path):
    baseline, scenario, recovery = full_files
    first = export_recovery_reports(recovery, tmp_path / "reports_first")
    rerun = build_recovery(scenario, tmp_path / "rerun.duckdb", baseline, run_benchmark=False)
    second = export_recovery_reports(rerun, tmp_path / "reports_second")
    for name in ("recovery_actions.csv", "targeted_billing_ledger.csv", "recovery_customer_summary.csv"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    with (first / "recovery_actions.csv").open(newline="", encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == 275
    for row in rows:
        assert Decimal(row["recovery_adjustment_usd"]).as_tuple().exponent == -6
    with pytest.raises(ValueError, match="historical Phase 2"):
        export_recovery_reports(recovery, recovery.parent / "reconciliation_reports")


def test_protected_outputs_and_failed_recovery_preserve_existing_files(full_files, tmp_path):
    baseline, scenario, recovery = full_files
    with pytest.raises(ValueError, match="must not overwrite"):
        build_recovery(scenario, scenario, baseline, run_benchmark=False)
    with pytest.raises(ValueError, match="must not overwrite"):
        build_recovery(scenario, baseline, baseline, run_benchmark=False)
    output = tmp_path / "existing.duckdb"
    shutil.copyfile(recovery, output)
    before = file_signature(output)
    with pytest.raises(ValueError, match="five"):
        build_recovery(scenario, output, baseline, iterations=4)
    assert file_signature(output) == before
    other_baseline = build_database(tmp_path / "different_baseline.duckdb", event_count=1_000)
    other_scenario = build_scenario(other_baseline, tmp_path / "different_scenario.duckdb")
    with pytest.raises(ValueError, match="identity changed"):
        build_recovery(other_scenario, output, other_baseline, run_benchmark=False)
    assert file_signature(output) == before

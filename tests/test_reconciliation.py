import csv
from datetime import datetime, timedelta
from decimal import Decimal
import shutil

import duckdb
import pytest

from src.contracts import generate_contracts
from src.database import SCHEMA_SQL, build_database
from src.reconcile import build_scenario, export_reports
from src.reconciliation import FOLLOWUP, INITIAL, Snapshot, read_preview, reconcile_connection
from src.scenarios import (
    FaultCounts, LATE_AVAILABLE_AT, LATE_EXPECTED_BY, SCENARIO_VERSION, file_signature,
)


@pytest.fixture(scope="module")
def scenario_files(tmp_path_factory):
    root = tmp_path_factory.mktemp("reconciliation")
    baseline = build_database(root / "baseline.duckdb")
    original_signature = file_signature(baseline)
    scenario = build_scenario(baseline, root / "reconciliation.duckdb")
    assert file_signature(baseline) == original_signature
    return baseline, scenario


@pytest.fixture
def scenario_conn(scenario_files):
    with duckdb.connect(str(scenario_files[1]), read_only=True) as conn:
        yield conn


@pytest.fixture
def mutable_conn(scenario_files, tmp_path):
    path = tmp_path / "mutable.duckdb"
    shutil.copyfile(scenario_files[1], path)
    with duckdb.connect(str(path)) as conn:
        yield conn


def _manifest(conn):
    return {event_id: fault for event_id, fault in conn.execute(
        "SELECT event_id, fault_type FROM fault_manifest"
    ).fetchall()}


def _reset_metering(conn):
    conn.execute("""
        DELETE FROM faulty_metering;
        INSERT INTO faulty_metering SELECT *, metered_at, 'synthetic_test'
        FROM metering_usage;
    """)


def test_fault_manifest_exact_disjoint_counts_and_pristine_copy(scenario_conn):
    assert dict(scenario_conn.execute("""
        SELECT fault_type, COUNT(*) FROM fault_manifest GROUP BY fault_type
    """).fetchall()) == {
        "missing": 200, "duplicate": 50, "incorrect_price": 25, "pending_late": 75,
    }
    assert scenario_conn.execute("""
        SELECT COUNT(*), COUNT(DISTINCT event_id), COUNT(DISTINCT scenario_version)
        FROM fault_manifest
    """).fetchone() == (350, 350, 1)
    assert scenario_conn.execute("SELECT DISTINCT scenario_version FROM fault_manifest").fetchone() == (
        SCENARIO_VERSION,
    )
    assert scenario_conn.execute("SELECT COUNT(*) FROM metering_usage").fetchone()[0] == 82_767
    assert scenario_conn.execute("SELECT COUNT(*) FROM faulty_metering").fetchone()[0] == 82_617
    assert scenario_conn.execute("""
        SELECT COUNT(*) FROM fault_manifest f JOIN source_usage s ON f.event_id = s.event_id
        WHERE NOT s.billable
    """).fetchone()[0] == 0


def test_pristine_baseline_zero_discrepancies(scenario_files):
    with duckdb.connect(str(scenario_files[0]), read_only=True) as conn:
        result = reconcile_connection(conn, INITIAL, "metering_usage")
        assert result.exceptions == []
        assert result.totals["expected_billable_events"] == 82_767
        assert result.totals["unique_metered_events"] == 82_767
        assert result.totals["expected_billable_units"] == 116_083
        assert result.totals["observed_charge_usd"] == Decimal("2029.748850")
        assert result.totals["net_charge_difference_usd"] == 0


@pytest.mark.parametrize("snapshot,pending,total", [(INITIAL, 75, 350), (FOLLOWUP, 0, 275)])
def test_exact_event_identification_at_both_snapshots(scenario_conn, snapshot, pending, total):
    manifest = _manifest(scenario_conn)
    result = reconcile_connection(scenario_conn, snapshot)
    expected = {(event, fault) for event, fault in manifest.items()
                if snapshot == INITIAL or fault != "pending_late"}
    assert {(row["event_id"], row["exception_type"]) for row in result.exceptions} == expected
    assert len(result.exceptions) == total
    assert result.totals["missing_count"] == 200
    assert result.totals["duplicate_occurrences"] == 50
    assert result.totals["pricing_exceptions"] == 25
    assert result.totals["pending_late_count"] == pending
    assert result.totals["orphan_count"] == 0
    assert result.totals["unique_metered_events"] == 82_767 - 200 - pending
    assert result.totals["metered_occurrences"] == 82_767 - 200 - pending + 50
    for row in result.exceptions:
        assert row["observed_at"] == snapshot.observed_at
        assert row["snapshot_name"] == snapshot.name
        assert row["source_watermark"] == snapshot.source_watermark
        assert row["expected_value"] and row["observed_value"] and row["evidence"]
        assert row["snapshot_status"] == ("pending" if row["exception_type"] == "pending_late"
                                          else "unresolved")


def test_nonbillable_sources_excluded_from_missing(scenario_conn):
    result = reconcile_connection(scenario_conn)
    nonbillable = {row[0] for row in scenario_conn.execute(
        "SELECT event_id FROM source_usage WHERE NOT billable"
    ).fetchall()}
    assert len(nonbillable) == 17_233
    assert not ({row["event_id"] for row in result.exceptions} & nonbillable)
    assert result.totals["nonbillable_source_events"] == 17_233


def test_fault_labels_are_not_used_for_detection(mutable_conn):
    before = reconcile_connection(mutable_conn)
    mutable_conn.execute("DROP TABLE fault_manifest")
    after = reconcile_connection(mutable_conn)
    assert before == after


def test_late_arrival_visibility_is_inclusive_at_exact_snapshot(scenario_conn):
    before = reconcile_connection(scenario_conn, Snapshot(
        "just_before_delivery", LATE_AVAILABLE_AT - timedelta(microseconds=1)
    ))
    at_delivery = reconcile_connection(scenario_conn, Snapshot("at_delivery", LATE_AVAILABLE_AT))
    assert before.totals["pending_late_count"] == 75
    assert at_delivery.totals["pending_late_count"] == 0
    assert at_delivery.totals["missing_count"] == 200


def test_overdue_late_event_becomes_missing_without_manifest_lookup(mutable_conn):
    event = mutable_conn.execute(
        "SELECT event_id FROM fault_manifest WHERE fault_type = 'pending_late' LIMIT 1"
    ).fetchone()[0]
    mutable_conn.execute("DELETE FROM faulty_metering WHERE source_event_id = ?", [event])
    mutable_conn.execute("DROP TABLE fault_manifest")
    at_deadline = reconcile_connection(mutable_conn, Snapshot("deadline", LATE_EXPECTED_BY))
    exception = next(row for row in at_deadline.exceptions if row["event_id"] == event)
    assert exception["exception_type"] == "missing"
    assert exception["estimated_charge_difference_usd"] == -exception["expected_charge_usd"]
    assert at_deadline.totals["missing_count"] == 201


def test_net_record_count_cannot_hide_missing_and_duplicate(mutable_conn):
    _reset_metering(mutable_conn)
    missing, duplicate = [row[0] for row in mutable_conn.execute(
        "SELECT source_event_id FROM metering_usage ORDER BY source_event_id LIMIT 2"
    ).fetchall()]
    mutable_conn.execute("DELETE FROM faulty_metering WHERE source_event_id = ?", [missing])
    mutable_conn.execute("""
        INSERT INTO faulty_metering
        SELECT 'balanced_' || metering_id, source_event_id, customer_id, api_product,
               event_timestamp, metered_at, usage_units, contract_version, unit_price_usd,
               charge_usd, metered_at + INTERVAL '1 microsecond', 'synthetic_test'
        FROM metering_usage WHERE source_event_id = ?
    """, [duplicate])
    result = reconcile_connection(mutable_conn)
    assert result.totals["metered_occurrences"] == result.totals["expected_billable_events"]
    assert {(row["event_id"], row["exception_type"]) for row in result.exceptions} == {
        (missing, "missing"), (duplicate, "duplicate"),
    }


@pytest.mark.parametrize("snapshot", [INITIAL, FOLLOWUP])
def test_exact_financial_decomposition_without_double_counting(scenario_conn, snapshot):
    result = reconcile_connection(scenario_conn, snapshot)
    manifest_charges = scenario_conn.execute("""
        SELECT fault_type, SUM(original_charge_usd) FROM fault_manifest GROUP BY fault_type
    """).fetchall()
    amounts = dict(manifest_charges)
    totals = result.totals
    expected_over = amounts["duplicate"] + Decimal("0.250000")
    assert totals["gross_undercharge_usd"] == amounts["missing"]
    assert totals["gross_overcharge_usd"] == expected_over
    assert totals["net_charge_difference_usd"] == expected_over - amounts["missing"]
    assert totals["pending_charge_usd"] == (amounts["pending_late"] if snapshot == INITIAL else 0)
    assert totals["snapshot_charge_difference_usd"] == (
        totals["net_charge_difference_usd"] - totals["pending_charge_usd"]
    )
    assert sum((row["estimated_charge_difference_usd"] for row in result.exceptions), Decimal(0)) == (
        totals["net_charge_difference_usd"]
    )
    for summaries in (result.customers, result.products, result.customer_products):
        assert sum(row["expected_billable_units"] for row in summaries) == 116_083
        for row in summaries:
            for key, value in row.items():
                if key.endswith("_usd"):
                    assert isinstance(value, Decimal)
                    assert value.as_tuple().exponent == -6
            assert row["net_charge_difference_usd"] == (
                row["gross_overcharge_usd"] - row["gross_undercharge_usd"]
            )


def test_duplicate_price_overlap_charges_each_component_once(mutable_conn):
    _reset_metering(mutable_conn)
    event = mutable_conn.execute("SELECT source_event_id FROM metering_usage LIMIT 1").fetchone()[0]
    mutable_conn.execute("""
        INSERT INTO faulty_metering
        SELECT 'overlap_' || metering_id, source_event_id, customer_id, api_product,
               event_timestamp, metered_at, usage_units, 'wrong_version', unit_price_usd,
               charge_usd + CAST('0.000001' AS DECIMAL(18,6)),
               metered_at + INTERVAL '1 microsecond', 'synthetic_test'
        FROM metering_usage WHERE source_event_id = ?
    """, [event])
    result = reconcile_connection(mutable_conn)
    assert {row["exception_type"] for row in result.exceptions} == {"duplicate", "incorrect_price"}
    wrong_price = next(row for row in result.exceptions if row["exception_type"] == "incorrect_price")
    duplicate = next(row for row in result.exceptions if row["exception_type"] == "duplicate")
    assert wrong_price["estimated_charge_difference_usd"] == 0
    assert "wrong_version" in wrong_price["observed_value"]
    assert duplicate["estimated_charge_difference_usd"] == result.totals["net_charge_difference_usd"]
    assert duplicate["excess_occurrences"] == 1


def test_orphan_occurrences_are_detected_and_charged_once(mutable_conn):
    _reset_metering(mutable_conn)
    for index in (1, 2):
        mutable_conn.execute("""
            INSERT INTO faulty_metering
            SELECT ?, 'synthetic_orphan_event', 'synthetic_orphan_customer', api_product,
                   event_timestamp, metered_at, usage_units, contract_version, unit_price_usd,
                   CAST('0.000001' AS DECIMAL(18,6)), available_at, scenario_version
            FROM faulty_metering ORDER BY metering_id LIMIT 1
        """, [f"orphan_occurrence_{index}"])
    result = reconcile_connection(mutable_conn)
    assert len(result.exceptions) == 2
    assert {row["exception_type"] for row in result.exceptions} == {"orphan", "duplicate"}
    assert result.totals["orphan_count"] == 1
    assert result.totals["net_charge_difference_usd"] == Decimal("0.000002")
    assert result.totals["duplicate_occurrences"] == 1
    assert sum(row["estimated_charge_difference_usd"] for row in result.exceptions) == Decimal("0.000002")


def test_unexpected_nonbillable_metering_is_explicit(mutable_conn):
    _reset_metering(mutable_conn)
    mutable_conn.execute("""
        INSERT INTO faulty_metering
        SELECT 'unexpected_' || event_id, event_id, customer_id, api_product,
               event_timestamp, ingestion_timestamp, usage_units, 'v1',
               CAST('0.005000' AS DECIMAL(12,6)), CAST('0.123456' AS DECIMAL(18,6)),
               ingestion_timestamp, 'synthetic_test'
        FROM source_usage WHERE NOT billable ORDER BY event_id LIMIT 1
    """)
    result = reconcile_connection(mutable_conn)
    assert len(result.exceptions) == 1
    assert result.exceptions[0]["exception_type"] == "nonbillable_metered"
    assert result.totals["missing_count"] == 0
    assert result.totals["nonbillable_metered_count"] == 1
    assert result.totals["net_charge_difference_usd"] == Decimal("0.123456")
    mutable_conn.execute("""
        INSERT INTO faulty_metering
        SELECT 'repeat_' || metering_id, source_event_id, customer_id, api_product,
               event_timestamp, metered_at, usage_units, contract_version, unit_price_usd,
               charge_usd, available_at + INTERVAL '1 microsecond', scenario_version
        FROM faulty_metering WHERE metering_id LIKE 'unexpected_%'
    """)
    repeated = reconcile_connection(mutable_conn)
    assert {row["exception_type"] for row in repeated.exceptions} == {
        "nonbillable_metered", "duplicate",
    }
    assert repeated.totals["duplicate_occurrences"] == 1
    assert repeated.totals["net_charge_difference_usd"] == Decimal("0.246912")
    assert sum(row["estimated_charge_difference_usd"] for row in repeated.exceptions) == Decimal("0.246912")


@pytest.fixture
def boundary_conn():
    """Small independently specified events, including a source beyond the watermark."""
    with duckdb.connect() as conn:
        conn.execute(SCHEMA_SQL)
        conn.register("contracts", generate_contracts())
        conn.execute("INSERT INTO pricing_contracts SELECT * FROM contracts")
        for event, moment, version, price, units in (
            ("before_change", datetime(2026, 1, 15, 23, 59, 59), "v1", Decimal("0.005000"), 3),
            ("at_change", datetime(2026, 1, 16), "v2", Decimal("0.004750"), 2),
            ("outside_watermark", datetime(2026, 2, 1), "v2", Decimal("0.004750"), 1),
        ):
            ingestion = moment + timedelta(seconds=20)
            conn.execute("INSERT INTO source_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                event, "synthetic_customer_01", "web_search", moment, ingestion,
                "success", "production", True, units,
            ])
            conn.execute("INSERT INTO metering_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                "meter_" + event, event, "synthetic_customer_01", "web_search", moment,
                ingestion + timedelta(seconds=5), units, version, price, units * price,
            ])
        conn.execute("""
            CREATE TABLE faulty_metering AS SELECT *, metered_at AS available_at,
            'synthetic_boundary' AS scenario_version FROM metering_usage
        """)
        yield conn


def test_event_time_contract_boundary_and_watermark_exclusion(boundary_conn):
    result = reconcile_connection(boundary_conn)
    assert result.exceptions == []
    assert result.totals["expected_billable_events"] == 2
    assert result.totals["unique_metered_events"] == 2
    assert result.totals["expected_billable_units"] == 5
    assert result.totals["expected_charge_usd"] == Decimal("0.024500")


@pytest.mark.parametrize("assignment,delta", [
    ("contract_version = 'v1'", Decimal("0.000000")),
    ("unit_price_usd = CAST('0.004751' AS DECIMAL(12,6))", Decimal("0.000000")),
    ("charge_usd = charge_usd + CAST('0.000001' AS DECIMAL(18,6))", Decimal("0.000001")),
])
def test_version_price_and_micro_usd_mismatches(boundary_conn, assignment, delta):
    boundary_conn.execute(f"UPDATE faulty_metering SET {assignment} WHERE source_event_id = 'at_change'")
    result = reconcile_connection(boundary_conn)
    assert len(result.exceptions) == 1
    assert result.exceptions[0]["exception_type"] == "incorrect_price"
    assert result.exceptions[0]["event_id"] == "at_change"
    assert result.totals["net_charge_difference_usd"] == delta


def test_wrong_usage_units_preserve_source_provenance(boundary_conn):
    boundary_conn.execute("UPDATE faulty_metering SET usage_units = 9 WHERE source_event_id = 'at_change'")
    result = reconcile_connection(boundary_conn)
    assert len(result.exceptions) == 1
    assert result.exceptions[0]["exception_type"] == "metering_mismatch"
    assert result.totals["expected_billable_units"] == 5
    assert result.totals["unique_metered_units"] == 12
    assert result.totals["net_charge_difference_usd"] == 0


@pytest.mark.parametrize("invalid", ["missing", "overlapping"])
def test_ambiguous_or_missing_contracts_fail_explicitly(boundary_conn, invalid):
    if invalid == "missing":
        boundary_conn.execute("DELETE FROM pricing_contracts WHERE customer_id = 'synthetic_customer_01'")
    else:
        boundary_conn.execute("""
            INSERT INTO pricing_contracts
            SELECT customer_id, api_product, 'v_overlap', effective_start, effective_end,
                   unit_price_usd, pricing_tier FROM pricing_contracts
            WHERE customer_id = 'synthetic_customer_01' AND api_product = 'web_search'
              AND contract_version = 'v2'
        """)
    with pytest.raises(ValueError, match="exactly one effective contract"):
        reconcile_connection(boundary_conn)


def test_logically_deterministic_reruns_and_csv_decimal_precision(tmp_path):
    baseline = build_database(tmp_path / "baseline.duckdb", event_count=1_000)
    scenarios = [build_scenario(baseline, tmp_path / name) for name in ("first.duckdb", "second.duckdb")]
    reports = [export_reports(path, tmp_path / f"reports_{index}")
               for index, path in enumerate(scenarios)]
    for first in reports[0].glob("*.csv"):
        assert first.read_bytes() == (reports[1] / first.name).read_bytes()
    with (reports[0] / "exceptions_initial.csv").open(newline="", encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == 350
    for row in rows:
        for column in ("estimated_charge_difference_usd", "expected_charge_usd", "pending_charge_usd"):
            assert Decimal(row[column]).as_tuple().exponent == -6
    assert (reports[0] / "customers_initial.csv").is_file()
    assert (reports[0] / "products_followup.csv").is_file()


def test_invalid_scenario_preserves_baseline_and_existing_output(scenario_files, tmp_path):
    baseline, existing = scenario_files
    output = tmp_path / "existing.duckdb"
    shutil.copyfile(existing, output)
    before = file_signature(output)
    with pytest.raises(ValueError, match="must not overwrite"):
        build_scenario(baseline, baseline)
    with pytest.raises(ValueError, match="needs"):
        build_scenario(baseline, output, counts=FaultCounts(missing=100_000))
    assert file_signature(output) == before


def test_zero_fault_scenario_is_pristine(tmp_path):
    baseline = build_database(tmp_path / "baseline.duckdb", event_count=100)
    scenario = build_scenario(baseline, tmp_path / "zero.duckdb", counts=FaultCounts(0, 0, 0, 0))
    with duckdb.connect(str(scenario), read_only=True) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fault_manifest").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM reconciliation_exceptions").fetchone()[0] == 0


def test_preview_detects_changed_baseline(scenario_files, tmp_path):
    baseline, scenario = scenario_files
    assert not read_preview(scenario, baseline)["stale"]
    changed = build_database(tmp_path / "changed.duckdb", event_count=100)
    assert read_preview(scenario, changed) == {"stale": True}


def test_streamlit_preview_both_snapshots(scenario_files, monkeypatch, demo_snapshot_dir):
    from streamlit.testing.v1 import AppTest
    from src import database
    from src import demo

    monkeypatch.setattr(demo, "DEMO_DIR", demo_snapshot_dir)
    app = AppTest.from_file(str(database.PROJECT_ROOT / "app.py")).run(timeout=30)
    assert not app.exception
    app.button(key="explore_details").click().run()
    app.selectbox(key="detail_view").select("Discrepancy Explorer").run()
    assert {m.label: m.value for m in app.metric}["Filtered exception rows"] == "275"
    app.selectbox(key="observation_snapshot").select("initial").run(timeout=30)
    assert not app.exception
    assert {m.label: m.value for m in app.metric}["Filtered exception rows"] == "350"
    assert {m.label: m.value for m in app.metric}["Filtered pending amount"] == "$2.441475"
    app.selectbox(key="observation_snapshot").select("followup").run(timeout=30)
    assert not app.exception
    assert {m.label: m.value for m in app.metric}["Filtered pending amount"] == "$0.000000"
    assert all(row != "Awaiting usage record" for row in app.dataframe[0].value["Billing issue"])

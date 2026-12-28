from decimal import Decimal
from datetime import timedelta

import duckdb
import pytest
from pandas.testing import assert_frame_equal

from src.contracts import CONTRACT_CHANGE, CUSTOMERS, PRODUCTS, generate_contracts
from src.database import build_database
from src.generation import generate_source_events


@pytest.fixture(scope="session")
def database_path(tmp_path_factory):
    return build_database(tmp_path_factory.mktemp("phase1") / "test.duckdb")


@pytest.fixture
def conn(database_path):
    with duckdb.connect(str(database_path), read_only=True) as connection:
        yield connection


def test_default_population_and_unique_source_ids(conn):
    assert conn.execute("""
        SELECT COUNT(*), COUNT(DISTINCT event_id), COUNT(DISTINCT customer_id),
               COUNT(DISTINCT api_product) FROM source_usage
    """).fetchone() == (100_000, 100_000, 10, 3)
    assert {row[0] for row in conn.execute(
        "SELECT DISTINCT customer_id FROM source_usage"
    ).fetchall()} == set(CUSTOMERS)
    assert {row[0] for row in conn.execute(
        "SELECT DISTINCT api_product FROM source_usage"
    ).fetchall()} == set(PRODUCTS)


@pytest.mark.parametrize("table, expected", [
    ("source_usage", {
        "event_id": "VARCHAR", "customer_id": "VARCHAR", "api_product": "VARCHAR",
        "event_timestamp": "TIMESTAMP", "ingestion_timestamp": "TIMESTAMP",
        "request_status": "VARCHAR", "billable": "BOOLEAN", "usage_units": "BIGINT",
        "request_kind": "VARCHAR",
    }),
    ("pricing_contracts", {
        "customer_id": "VARCHAR", "api_product": "VARCHAR", "contract_version": "VARCHAR",
        "effective_start": "TIMESTAMP", "effective_end": "TIMESTAMP",
        "unit_price_usd": "DECIMAL(12,6)", "pricing_tier": "VARCHAR",
    }),
    ("metering_usage", {
        "metering_id": "VARCHAR", "source_event_id": "VARCHAR", "customer_id": "VARCHAR",
        "api_product": "VARCHAR", "event_timestamp": "TIMESTAMP", "metered_at": "TIMESTAMP",
        "usage_units": "BIGINT", "contract_version": "VARCHAR",
        "unit_price_usd": "DECIMAL(12,6)", "charge_usd": "DECIMAL(18,6)",
    }),
])
def test_required_columns_and_database_types(conn, table, expected):
    actual = {row[0]: row[1] for row in conn.execute(f"DESCRIBE {table}").fetchall()}
    assert actual == expected


def test_reproducible_generation():
    first = generate_source_events(2_000, seed=42)
    assert_frame_equal(first, generate_source_events(2_000, seed=42), check_exact=True)
    assert not first.equals(generate_source_events(2_000, seed=43))
    assert_frame_equal(generate_contracts(), generate_contracts(), check_exact=True)


def test_reproducible_persisted_datasets(tmp_path):
    paths = [build_database(tmp_path / name, event_count=1_000, seed=9)
             for name in ("first.duckdb", "second.duckdb")]
    with duckdb.connect(str(paths[0]), read_only=True) as first, \
         duckdb.connect(str(paths[1]), read_only=True) as second:
        for table, ordering in (("source_usage", "event_id"),
                                ("pricing_contracts", "customer_id, api_product, contract_version"),
                                ("metering_usage", "metering_id")):
            assert first.execute(f"SELECT * FROM {table} ORDER BY {ordering}").fetchall() == \
                   second.execute(f"SELECT * FROM {table} ORDER BY {ordering}").fetchall()


def test_each_billable_event_has_exactly_one_effective_contract(conn):
    matches = conn.execute("""
        SELECT s.event_id, COUNT(p.contract_version) AS matches
        FROM source_usage s
        LEFT JOIN pricing_contracts p
          ON s.customer_id = p.customer_id AND s.api_product = p.api_product
         AND p.effective_start <= s.event_timestamp
         AND s.event_timestamp < p.effective_end
        WHERE s.billable GROUP BY s.event_id
    """).fetchall()
    assert matches
    assert all(count == 1 for _, count in matches)


def test_contract_intervals_and_exact_change_boundary(conn):
    assert conn.execute("SELECT COUNT(*) FROM pricing_contracts").fetchone()[0] == 60
    assert conn.execute("""
        SELECT COUNT(*) FROM pricing_contracts a JOIN pricing_contracts b
        ON a.customer_id = b.customer_id AND a.api_product = b.api_product
        AND a.contract_version < b.contract_version
        AND a.effective_start < b.effective_end AND b.effective_start < a.effective_end
    """).fetchone()[0] == 0
    change_time = CONTRACT_CHANGE.to_pydatetime()
    for moment, expected_version, expected_price in (
        (change_time - timedelta(microseconds=1), "v1", Decimal("0.005000")),
        (change_time, "v2", Decimal("0.004750")),
    ):
        assert conn.execute("""
            SELECT contract_version, unit_price_usd FROM pricing_contracts
            WHERE customer_id = 'synthetic_customer_01' AND api_product = 'web_search'
              AND effective_start <= ? AND ? < effective_end
        """, [moment, moment]).fetchall() == [
            (expected_version, expected_price)
        ]


def test_nonbillable_usage_has_zero_charge_and_explicit_reasons(conn):
    assert conn.execute(
        "SELECT COUNT(*) FROM priced_usage WHERE NOT billable"
    ).fetchone()[0] > 0
    assert conn.execute("""
        SELECT COUNT(*) FROM priced_usage
        WHERE NOT billable AND (charge_usd IS NULL OR charge_usd <> 0)
    """).fetchone()[0] == 0
    assert conn.execute("""
        SELECT COUNT(*) FROM source_usage
        WHERE billable <> (request_status = 'success' AND request_kind = 'production')
    """).fetchone()[0] == 0
    for condition in ("request_status = 'error'", "request_status = 'rate_limited'",
                      "request_kind = 'evaluation'", "request_kind = 'health_check'"):
        assert conn.execute(
            f"SELECT COUNT(*) FROM source_usage WHERE {condition}"
        ).fetchone()[0] > 0


def test_metering_matches_eligible_source_records_exactly(conn):
    assert conn.execute("""
        SELECT COUNT(*) FROM source_usage s FULL OUTER JOIN metering_usage m
          ON s.event_id = m.source_event_id
        WHERE (s.billable AND m.source_event_id IS NULL)
           OR (NOT s.billable AND m.source_event_id IS NOT NULL)
           OR s.event_id IS NULL
           OR (s.billable AND (
                s.customer_id <> m.customer_id OR s.api_product <> m.api_product
                OR s.event_timestamp <> m.event_timestamp OR s.usage_units <> m.usage_units
           ))
    """).fetchone()[0] == 0
    billable_count, units = conn.execute("""
        SELECT COUNT(*), SUM(usage_units) FROM source_usage WHERE billable
    """).fetchone()
    assert conn.execute("""
        SELECT COUNT(*), COUNT(DISTINCT source_event_id), SUM(usage_units)
        FROM metering_usage
    """).fetchone() == (billable_count, billable_count, units)


def test_metering_charges_use_decimal_event_time_prices(conn):
    rows = conn.execute("""
        SELECT m.usage_units, m.unit_price_usd, m.charge_usd,
               p.unit_price_usd, m.contract_version, p.contract_version
        FROM metering_usage m JOIN pricing_contracts p
          ON m.customer_id = p.customer_id AND m.api_product = p.api_product
         AND m.event_timestamp >= p.effective_start AND m.event_timestamp < p.effective_end
    """).fetchall()
    assert rows
    for units, meter_price, charge, contract_price, meter_version, version in rows:
        assert isinstance(charge, Decimal)
        assert charge == Decimal(units) * contract_price
        assert meter_price == contract_price
        assert meter_version == version


def test_timestamp_order_and_positive_units(conn):
    assert conn.execute("""
        SELECT COUNT(*) FROM source_usage
        WHERE ingestion_timestamp < event_timestamp OR usage_units <= 0
           OR event_timestamp < TIMESTAMP '2026-01-01'
           OR event_timestamp >= TIMESTAMP '2026-02-01'
    """).fetchone()[0] == 0
    assert conn.execute("""
        SELECT COUNT(*) FROM metering_usage m JOIN source_usage s
          ON m.source_event_id = s.event_id
        WHERE m.metered_at < s.ingestion_timestamp
    """).fetchone()[0] == 0


def test_summary_totals_match_source_and_metering(conn):
    assert conn.execute("SELECT COUNT(*) FROM usage_summary").fetchone()[0] == 30
    summary = conn.execute("""
        SELECT SUM(source_events), SUM(billable_events), SUM(billable_units),
               SUM(illustrative_charge_usd) FROM usage_summary
    """).fetchone()
    source_count = conn.execute("SELECT COUNT(*) FROM source_usage").fetchone()[0]
    metered = conn.execute("""
        SELECT COUNT(*), SUM(usage_units), SUM(charge_usd) FROM metering_usage
    """).fetchone()
    assert summary == (source_count, *metered)


def test_regeneration_replaces_data(tmp_path):
    path = build_database(tmp_path / "regenerated.duckdb", event_count=50, seed=1)
    build_database(path, event_count=100, seed=2)
    with duckdb.connect(str(path), read_only=True) as connection:
        assert connection.execute("SELECT * FROM generation_metadata").fetchone() == (
            2, 100, True, 1
        )
        assert connection.execute("SELECT COUNT(*) FROM source_usage").fetchone()[0] == 100


def test_invalid_event_count_preserves_existing_database(tmp_path):
    path = build_database(tmp_path / "preserved.duckdb", event_count=50)
    with pytest.raises(ValueError, match="positive"):
        build_database(path, event_count=0)
    with duckdb.connect(str(path), read_only=True) as connection:
        assert connection.execute("SELECT COUNT(*) FROM source_usage").fetchone()[0] == 50


def test_streamlit_landing_page_with_generated_data(database_path, monkeypatch, demo_snapshot_dir):
    from streamlit.testing.v1 import AppTest
    from src import database
    from src import demo

    monkeypatch.setattr(demo, "DEMO_DIR", demo_snapshot_dir)
    app = AppTest.from_file(str(database.PROJECT_ROOT / "app.py")).run(timeout=30)
    assert not app.exception
    assert not app.metric and not app.multiselect
    app.button(key="start_walkthrough").click().run()
    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["Source events"] == "100,000"
    assert metrics["Billable events"] == "82,767"
    assert metrics["Legitimate nonbillable events"] == "17,233"
    for _ in range(4):
        app.button(key="next_step").click().run()
    assert any("All customer records, API usage events, pricing contracts, and financial values are synthetic and created for demonstration purposes." in row.value for row in app.caption)


def test_streamlit_missing_data_shows_setup_instructions(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    from src import database
    from src import demo

    monkeypatch.setattr(demo, "DEMO_DIR", tmp_path / "missing_demo")
    app = AppTest.from_file(str(database.PROJECT_ROOT / "app.py")).run(timeout=30)
    assert not app.exception
    assert app.error
    assert "-m src.export_demo" in app.code[0].value
    assert not app.metric

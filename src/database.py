"""DuckDB storage, exact decimal charging, and Phase 1 summary queries."""

import os
from pathlib import Path
import tempfile

import duckdb

from src.contracts import generate_contracts
from src.generation import DEFAULT_EVENT_COUNT, DEFAULT_SEED, generate_source_events

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = PROJECT_ROOT / "data" / "revenue_assurance.duckdb"

SCHEMA_SQL = """
CREATE TABLE source_usage (
    event_id VARCHAR PRIMARY KEY,
    customer_id VARCHAR NOT NULL,
    api_product VARCHAR NOT NULL,
    event_timestamp TIMESTAMP NOT NULL,
    ingestion_timestamp TIMESTAMP NOT NULL,
    request_status VARCHAR NOT NULL,
    request_kind VARCHAR NOT NULL,
    billable BOOLEAN NOT NULL,
    usage_units BIGINT NOT NULL CHECK (usage_units > 0)
);
CREATE TABLE pricing_contracts (
    customer_id VARCHAR NOT NULL,
    api_product VARCHAR NOT NULL,
    contract_version VARCHAR NOT NULL,
    effective_start TIMESTAMP NOT NULL,
    effective_end TIMESTAMP NOT NULL,
    unit_price_usd DECIMAL(12, 6) NOT NULL CHECK (unit_price_usd >= 0),
    pricing_tier VARCHAR NOT NULL,
    PRIMARY KEY (customer_id, api_product, contract_version),
    CHECK (effective_start < effective_end)
);
CREATE TABLE metering_usage (
    metering_id VARCHAR PRIMARY KEY,
    source_event_id VARCHAR UNIQUE NOT NULL REFERENCES source_usage(event_id),
    customer_id VARCHAR NOT NULL,
    api_product VARCHAR NOT NULL,
    event_timestamp TIMESTAMP NOT NULL,
    metered_at TIMESTAMP NOT NULL,
    usage_units BIGINT NOT NULL,
    contract_version VARCHAR NOT NULL,
    unit_price_usd DECIMAL(12, 6) NOT NULL,
    charge_usd DECIMAL(18, 6) NOT NULL
);
CREATE TABLE generation_metadata (
    seed BIGINT NOT NULL,
    source_event_count BIGINT NOT NULL,
    synthetic BOOLEAN NOT NULL,
    schema_version INTEGER NOT NULL
);
CREATE VIEW priced_usage AS
SELECT s.*, p.contract_version, p.pricing_tier, p.unit_price_usd,
       CAST(CASE WHEN s.billable THEN s.usage_units * p.unit_price_usd
            ELSE 0 END AS DECIMAL(18, 6)) AS charge_usd
FROM source_usage s
LEFT JOIN pricing_contracts p
  ON s.customer_id = p.customer_id AND s.api_product = p.api_product
 AND s.event_timestamp >= p.effective_start
 AND s.event_timestamp < p.effective_end;
CREATE VIEW usage_summary AS
SELECT customer_id, api_product, COUNT(*) AS source_events,
       COUNT(*) FILTER (WHERE billable) AS billable_events,
       COUNT(*) FILTER (WHERE NOT billable) AS nonbillable_events,
       SUM(CASE WHEN billable THEN usage_units ELSE 0 END) AS billable_units,
       SUM(charge_usd) AS illustrative_charge_usd
FROM priced_usage
GROUP BY customer_id, api_product;
"""


def build_database(
    db_path: Path = DEFAULT_DB,
    event_count: int = DEFAULT_EVENT_COUNT,
    seed: int = DEFAULT_SEED,
) -> Path:
    """Regenerate a database atomically; preserve any existing file on failure."""
    sources = generate_source_events(event_count, seed)
    contracts = generate_contracts()
    db_path = Path(db_path).resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(
        prefix=".generation-", suffix=".duckdb", dir=db_path.parent
    )
    os.close(handle)
    temporary = Path(temp_name)
    temporary.unlink()  # DuckDB expects a new path, not an empty database file.
    try:
        with duckdb.connect(str(temporary)) as conn:
            conn.execute("BEGIN TRANSACTION")
            conn.execute(SCHEMA_SQL)
            conn.register("source_frame", sources)
            conn.register("contract_frame", contracts)
            conn.execute("INSERT INTO source_usage SELECT * FROM source_frame")
            conn.execute("INSERT INTO pricing_contracts SELECT * FROM contract_frame")
            invalid = conn.execute("""
                SELECT COUNT(*) FROM (
                    SELECT s.event_id FROM source_usage s
                    LEFT JOIN pricing_contracts p
                      ON s.customer_id = p.customer_id AND s.api_product = p.api_product
                     AND s.event_timestamp >= p.effective_start
                     AND s.event_timestamp < p.effective_end
                    GROUP BY s.event_id HAVING COUNT(p.contract_version) <> 1
                )
            """).fetchone()[0]
            if invalid:
                raise ValueError(f"{invalid} source events lack exactly one contract")
            conn.execute("""
                INSERT INTO metering_usage
                SELECT 'meter_' || event_id, event_id, customer_id, api_product,
                       event_timestamp, ingestion_timestamp + INTERVAL '5 seconds',
                       usage_units, contract_version, unit_price_usd, charge_usd
                FROM priced_usage WHERE billable
            """)
            conn.execute(
                "INSERT INTO generation_metadata VALUES (?, ?, TRUE, 1)",
                [seed, event_count],
            )
            conn.execute("COMMIT")
        os.replace(temporary, db_path)
    finally:
        temporary.unlink(missing_ok=True)
        Path(str(temporary) + ".wal").unlink(missing_ok=True)
    return db_path


def read_dashboard(db_path: Path = DEFAULT_DB) -> dict:
    """Read bounded samples and aggregate metrics; close every connection."""
    with duckdb.connect(str(db_path), read_only=True) as conn:
        metrics = conn.execute("""
            SELECT COUNT(DISTINCT customer_id), COUNT(*),
                   COUNT(*) FILTER (WHERE billable),
                   COALESCE(SUM(CASE WHEN billable THEN usage_units ELSE 0 END), 0)
            FROM source_usage
        """).fetchone()
        return {
            "customers": metrics[0],
            "source_events": metrics[1],
            "billable_events": metrics[2],
            "billable_units": metrics[3],
            "metering_events": conn.execute("SELECT COUNT(*) FROM metering_usage")
            .fetchone()[0],
            "sample": conn.execute(
                "SELECT * FROM priced_usage ORDER BY event_id LIMIT 12"
            ).df(),
            "summary": conn.execute(
                "SELECT * FROM usage_summary ORDER BY customer_id, api_product"
            ).df(),
        }

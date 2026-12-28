"""Event-level DuckDB reconciliation and summaries, independent of fault labels."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import duckdb

from src.scenarios import FOLLOWUP_AT, INITIAL_AT, SOURCE_WATERMARK, file_signature

SQL_ROOT = Path(__file__).resolve().parent / "sql"


@dataclass(frozen=True)
class Snapshot:
    name: str
    observed_at: datetime
    source_watermark: datetime = SOURCE_WATERMARK

    def __post_init__(self):
        if self.observed_at.tzinfo or self.source_watermark.tzinfo:
            raise ValueError("Use timezone-naive timestamps representing UTC")
        if self.observed_at < self.source_watermark:
            raise ValueError("Observation cannot precede the source watermark")


INITIAL = Snapshot("initial", INITIAL_AT)
FOLLOWUP = Snapshot("followup", FOLLOWUP_AT)


@dataclass
class ReconciliationResult:
    snapshot: Snapshot
    exceptions: list[dict]
    customers: list[dict]
    products: list[dict]
    customer_products: list[dict]
    totals: dict


def rows_as_dicts(conn: duckdb.DuckDBPyConnection, sql: str, parameters=None) -> list[dict]:
    result = conn.execute(sql, parameters or [])
    names = [column[0] for column in result.description]
    return [dict(zip(names, row)) for row in result.fetchall()]


def _run_sql(conn, filename: str, parameters=None):
    sql = (SQL_ROOT / filename).read_text(encoding="utf-8")
    # Only ledger.sql contains several statements, none with bound parameters.
    if filename == "ledger.sql":
        for statement in sql.split(";"):
            if statement.strip():
                conn.execute(statement)
    else:
        conn.execute(sql, parameters or [])


COUNT_COLUMNS = (
    "nonbillable_source_events", "expected_billable_units", "unique_metered_events",
    "unique_metered_units", "metered_occurrences", "duplicate_occurrences",
    "missing_count", "pending_late_count", "pricing_exceptions", "orphan_count",
    "nonbillable_metered_count",
)
MONEY_COLUMNS = ("expected_charge_usd", "observed_charge_usd", "pending_charge_usd")


def _summary(conn, dimensions: tuple[str, ...]) -> list[dict]:
    keys = ", ".join(dimensions)
    selection = ", ".join(
        [f"SUM({name})::BIGINT AS {name}" for name in COUNT_COLUMNS]
        + [f"SUM({name})::DECIMAL(18,6) AS {name}" for name in MONEY_COLUMNS]
    )
    return rows_as_dicts(conn, f"""
        WITH usage AS (
            SELECT {keys}, COUNT(*) FILTER (WHERE billable) AS expected_billable_events,
                   {selection}
            FROM recon_summary_events GROUP BY {keys}
        ), issues AS (
            SELECT {keys}, COUNT(*) AS exception_rows,
                   SUM(CASE WHEN estimated_charge_difference_usd < 0
                       THEN -estimated_charge_difference_usd ELSE 0 END)
                       ::DECIMAL(18,6) AS gross_undercharge_usd,
                   SUM(CASE WHEN estimated_charge_difference_usd > 0
                       THEN estimated_charge_difference_usd ELSE 0 END)
                       ::DECIMAL(18,6) AS gross_overcharge_usd
            FROM recon_exceptions GROUP BY {keys}
        )
        SELECT u.*, COALESCE(i.exception_rows, 0) AS exception_rows,
               COALESCE(i.gross_undercharge_usd, 0)::DECIMAL(18,6) AS gross_undercharge_usd,
               COALESCE(i.gross_overcharge_usd, 0)::DECIMAL(18,6) AS gross_overcharge_usd,
               (COALESCE(i.gross_undercharge_usd, 0) + COALESCE(i.gross_overcharge_usd, 0))
                   ::DECIMAL(18,6) AS gross_charge_difference_usd,
               (u.observed_charge_usd - u.expected_charge_usd)::DECIMAL(18,6)
                   AS snapshot_charge_difference_usd,
               (u.observed_charge_usd - u.expected_charge_usd + u.pending_charge_usd)
                   ::DECIMAL(18,6) AS net_charge_difference_usd
        FROM usage u LEFT JOIN issues i USING ({keys}) ORDER BY {keys}
    """)


def reconcile_connection(
    conn: duckdb.DuckDBPyConnection,
    snapshot: Snapshot = INITIAL,
    metering_table: str = "faulty_metering",
) -> ReconciliationResult:
    """Reconcile observable records; never consult the injected fault manifest.

    Earliest visible occurrence is the primary, ordered by availability then ID.
    Charges on additional occurrences are attributed to duplicates exactly once.
    Price mismatches on extras still have evidence, but no second monetary effect.
    """
    if metering_table not in {"faulty_metering", "metering_usage", "corrected_metering"}:
        raise ValueError("Unsupported metering table")
    for table in ("recon_summary_events", "recon_exceptions", "recon_ledger",
                  "recon_ranked", "recon_visible", "recon_expected"):
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.execute("DROP VIEW IF EXISTS recon_input")
    conn.execute("DROP VIEW IF EXISTS recon_deliveries")
    arrival = ", metered_at AS available_at" if metering_table == "metering_usage" else ""
    conn.execute(f"CREATE TEMP VIEW recon_input AS SELECT *{arrival} FROM {metering_table}")
    has_delivery = conn.execute("""
        SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'delivery_expectations'
    """).fetchone()[0]
    if has_delivery:
        conn.execute("CREATE TEMP VIEW recon_deliveries AS SELECT * FROM delivery_expectations")
    else:
        conn.execute("""
            CREATE TEMP VIEW recon_deliveries AS
            SELECT event_id, NULL::TIMESTAMP AS expected_by FROM source_usage WHERE FALSE
        """)
    parameters = {"observed_at": snapshot.observed_at, "watermark": snapshot.source_watermark}
    _run_sql(conn, "expected.sql", parameters)
    invalid = conn.execute("""
        SELECT COUNT(*) FROM recon_expected WHERE billable AND contract_matches <> 1
    """).fetchone()[0]
    if invalid:
        raise ValueError(f"{invalid} billable source events do not have exactly one effective contract")
    _run_sql(conn, "visible.sql", parameters)
    _run_sql(conn, "ledger.sql")
    _run_sql(conn, "exceptions.sql", {**parameters, "snapshot_name": snapshot.name})
    _run_sql(conn, "summary.sql", {"observed_at": snapshot.observed_at})
    exceptions = rows_as_dicts(
        conn, "SELECT * FROM recon_exceptions ORDER BY exception_type, event_id"
    )
    customers = _summary(conn, ("customer_id",))
    products = _summary(conn, ("api_product",))
    customer_products = _summary(conn, ("customer_id", "api_product"))
    totals = {key: sum((row[key] for row in customers), Decimal(0) if key.endswith("_usd") else 0)
              for key in customers[0] if key != "customer_id"} if customers else {}
    totals.update(snapshot_name=snapshot.name, observed_at=snapshot.observed_at,
                  source_watermark=snapshot.source_watermark)
    return ReconciliationResult(snapshot, exceptions, customers, products, customer_products, totals)


def read_preview(scenario_path: Path, baseline_path: Path) -> dict:
    """Return exact-value display records, detecting reports from a stale baseline."""
    with duckdb.connect(str(scenario_path), read_only=True) as conn:
        saved_signature = conn.execute("SELECT baseline_sha256 FROM scenario_metadata").fetchone()[0]
        if saved_signature != file_signature(baseline_path):
            return {"stale": True}
        snapshots = rows_as_dicts(conn, "SELECT * FROM reconciliation_snapshots ORDER BY observed_at")
        counts = rows_as_dicts(conn, """
            SELECT snapshot_name, exception_type, COUNT(*) AS exceptions,
                   SUM(excess_occurrences)::BIGINT AS excess_occurrences
            FROM reconciliation_exceptions GROUP BY snapshot_name, exception_type
            ORDER BY snapshot_name, exception_type
        """)
        samples = rows_as_dicts(conn, """
            SELECT snapshot_name, event_id, customer_id, api_product, exception_type,
                   expected_value, observed_value, estimated_charge_difference_usd,
                   pending_charge_usd, observed_at, snapshot_status, evidence
            FROM reconciliation_exceptions
            QUALIFY ROW_NUMBER() OVER (PARTITION BY snapshot_name, exception_type
                                      ORDER BY event_id) <= 3
            ORDER BY snapshot_name, exception_type, event_id
        """)
    for row in snapshots + samples:
        for key, value in row.items():
            if isinstance(value, Decimal):
                row[key] = format(value, ".6f")
    return {"stale": False, "snapshots": snapshots, "counts": counts, "samples": samples}

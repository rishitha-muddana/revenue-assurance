"""A small API over the same SQL checks.

Read the saved test run, or send your own requests, bill lines and prices to /check.
Start it with: uvicorn src.api:app
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

import duckdb
from fastapi import FastAPI, HTTPException, Query
from pydantic import AfterValidator, BaseModel, Field

from src.database import SCHEMA_SQL
from src.demo import load_demo
from src.reconciliation import Snapshot, reconcile_connection


def _utc(value: datetime) -> datetime:
    """The database keeps UTC without a zone, so turn every time into that."""
    if not 1970 <= value.year <= 2200:
        raise ValueError("Use a year from 1970 to 2200")
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


Time = Annotated[datetime, AfterValidator(_utc)]
Money = Annotated[Decimal, Field(max_digits=18, decimal_places=6)]
Price = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=6)]
Name = Annotated[str, Field(min_length=1, max_length=200)]
Kind = Literal["missing", "duplicate", "incorrect_price"]


class ApiRequest(BaseModel):
    id: Name
    customer: Name
    product: Name
    time: Time
    units: int = Field(default=1, ge=1, le=1_000_000)
    billable: bool = True


class BillLine(BaseModel):
    id: Name
    request_id: Name
    unit_price: Price
    charge: Money


class CustomerPrice(BaseModel):
    customer: Name
    product: Name
    unit_price: Price
    start: Time
    end: Time


class CheckInput(BaseModel):
    requests: list[ApiRequest] = Field(min_length=1, max_length=10_000)
    lines: list[BillLine] = Field(max_length=10_000)
    prices: list[CustomerPrice] = Field(min_length=1, max_length=10_000)
    checked_at: Time | None = Field(default=None, description="Defaults to now, in UTC.")
    wait_minutes: int = Field(default=15, ge=0, le=100_000,
                              description="How long a line may take to arrive before it counts as missing.")


class Mistake(BaseModel):
    request_id: str
    kind: str
    should_be: Decimal
    billed: Decimal
    difference: Decimal
    why: str


class CheckResult(BaseModel):
    requests: int
    billable_requests: int
    lines: int
    should_be_total: Decimal
    billed_total: Decimal
    still_waiting: int
    mistakes: list[Mistake]


app = FastAPI(title="Revenue Assurance", version="1.0.0",
              description="Finds billing mistakes by checking every request against its bill line and its price.")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/summary")
def summary() -> dict:
    """Totals of the saved test: 100,000 made-up requests with 275 planted mistakes."""
    return load_demo()["summary"]


@app.get("/mistakes")
def mistakes(
    kind: Kind | None = None,
    customer: str | None = None,
    limit: Annotated[int, Query(ge=1, le=275)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """The confirmed mistakes in the saved test."""
    rows = [row for row in load_demo()["exceptions"] if row["snapshot_name"] == "followup"
            and (kind is None or row["exception_type"] == kind)
            and (customer is None or row["customer_id"] == customer)]
    return {"total": len(rows), "mistakes": rows[offset:offset + limit]}


@app.get("/requests/{request_id}")
def one_request(request_id: str) -> dict:
    """Everything known about one request: what happened, its price, its bill lines and its repair."""
    data = load_demo()
    evidence = data["event_evidence"].get(request_id)
    if evidence is None:
        raise HTTPException(404, "The saved test keeps details only for requests that had a problem.")
    repair = next((row for row in data["actions"] if row["event_id"] == request_id), None)
    return {**evidence, "repair": repair}


def _load(conn: duckdb.DuckDBPyConnection, data: CheckInput) -> None:
    conn.execute(SCHEMA_SQL)
    conn.executemany("INSERT INTO source_usage VALUES (?, ?, ?, ?, ?, ?, 'production', ?, ?)", [
        (r.id, r.customer, r.product, r.time, r.time, "success" if r.billable else "free", r.billable, r.units)
        for r in data.requests])
    conn.executemany("INSERT INTO pricing_contracts VALUES (?, ?, ?, ?, ?, ?, 'standard')", [
        (p.customer, p.product, f"price_{n}", p.start, p.end, p.unit_price)
        for n, p in enumerate(data.prices, 1)])
    conn.execute("CREATE TEMP TABLE sent_lines (id VARCHAR PRIMARY KEY, request_id VARCHAR, "
                 "unit_price DECIMAL(12,6), charge DECIMAL(18,6))")
    if data.lines:
        conn.executemany("INSERT INTO sent_lines VALUES (?, ?, ?, ?)",
                         [(l.id, l.request_id, l.unit_price, l.charge) for l in data.lines])
    # A line with no matching request keeps its charge, so the check can report it.
    conn.execute("""
        CREATE TABLE faulty_metering AS
        SELECT l.id AS metering_id, l.request_id AS source_event_id,
               COALESCE(s.customer_id, 'unknown') AS customer_id,
               COALESCE(s.api_product, 'unknown') AS api_product,
               COALESCE(s.event_timestamp, TIMESTAMP '1970-01-01') AS event_timestamp,
               COALESCE(s.event_timestamp, TIMESTAMP '1970-01-01') AS metered_at,
               COALESCE(s.usage_units, 1) AS usage_units,
               COALESCE(s.contract_version, '') AS contract_version,
               l.unit_price AS unit_price_usd, l.charge AS charge_usd,
               COALESCE(s.event_timestamp, TIMESTAMP '1970-01-01') AS available_at
        FROM sent_lines l LEFT JOIN priced_usage s ON l.request_id = s.event_id
    """)
    conn.execute("CREATE TABLE delivery_expectations (event_id VARCHAR, expected_by TIMESTAMP)")
    conn.executemany("INSERT INTO delivery_expectations VALUES (?, ?)", [
        (r.id, r.time + timedelta(minutes=data.wait_minutes)) for r in data.requests])


@app.post("/check")
def check(data: CheckInput) -> CheckResult:
    """Check your own records. Nothing is saved: the database lives in memory for one call."""
    # Requests made at the moment of the check still count, so the cut-off is one step later.
    now = data.checked_at or datetime.now(timezone.utc).replace(tzinfo=None)
    moment = now + timedelta(microseconds=1)
    if any(r.time > now for r in data.requests):
        raise HTTPException(422, "A request is dated after the time of the check.")
    with duckdb.connect(":memory:") as conn:
        try:
            _load(conn, data)
            result = reconcile_connection(conn, Snapshot("check", moment, moment))
        except duckdb.ConstraintException:
            raise HTTPException(422, "Every request and line needs its own id, and a price must start before it ends.")
        except (duckdb.ConversionException, duckdb.OutOfRangeException):
            raise HTTPException(422, "The amounts are too large to add up.")
        except ValueError as error:
            raise HTTPException(422, f"{error}. Give each customer and product one price at a time.")
    totals = result.totals
    return CheckResult(
        requests=len(data.requests), billable_requests=sum(r.billable for r in data.requests),
        lines=len(data.lines), should_be_total=totals["expected_charge_usd"],
        billed_total=totals["observed_charge_usd"], still_waiting=totals["pending_late_count"],
        mistakes=[Mistake(
            request_id=row["event_id"], kind=row["exception_type"], should_be=row["expected_charge_usd"],
            billed=row["observed_charge_usd"], difference=row["estimated_charge_difference_usd"], why=row["evidence"],
        ) for row in result.exceptions if row["exception_type"] != "pending_late"],
    )

# How it works

This page is for people who want the details. The [README](../README.md) has the short version.

## The data

`python -m src.generate` makes one month of requests, January 2026, for 10 made-up customers and three products. It uses seed 42, so everyone gets the same 100,000 requests.

| Table | What it holds |
| --- | --- |
| `source_usage` | Every request: who, what, when, how many units, and whether it costs money |
| `pricing_contracts` | The price for each customer and product, with a start and an end date |
| `metering_usage` | The bill lines. At this point they are all correct |

- **What costs money.** Only successful requests from real use. Failed requests, health checks and evaluation runs are free. That leaves 82,767 of the 100,000.
- **Prices.** Every customer has two prices for every product. The second one starts on January 16 at midnight UTC. A start date is included and an end date is not, so exactly one price fits every moment.
- **Money.** Amounts are DuckDB `DECIMAL` values with six digits after the point. They are never floating-point numbers.

## Hiding the mistakes

`python -m src.reconcile` copies that data into a second database and breaks the copy:

| Mistake | How many | What happens |
| --- | ---: | --- |
| Missing | 200 | The line is deleted |
| Counted twice | 50 | A second line is added for the same request |
| Wrong price | 25 | The charge goes up by one cent |
| Late | 75 | The line arrives at noon on February 1. It's allowed to, until 6 p.m. |

The answers go into a table called `fault_manifest`. The check never reads it, and [a test](../tests/test_reconciliation.py) removes the answers and gets the same result.

## Finding them

The check runs twice: early on February 1, and again a day later. Each run only sees what had arrived by then.

| | First run | Second run |
| --- | ---: | ---: |
| Missing | 200 | 200 |
| Counted twice | 50 | 50 |
| Wrong price | 25 | 25 |
| Still waiting | 75 | 0 |

The rules are SQL files, in this order:

1. [`expected.sql`](../src/sql/expected.sql) works out what every request should cost, with the price from that day.
2. [`visible.sql`](../src/sql/visible.sql) keeps the bill lines that had arrived by the time of the check.
3. [`ledger.sql`](../src/sql/ledger.sql) puts each request next to its lines. The earliest line is the real one and any other is an extra.
4. [`exceptions.sql`](../src/sql/exceptions.sql) names each mistake and works out its amount. An amount is never counted under two mistakes.
5. [`summary.sql`](../src/sql/summary.sql) adds everything up by customer and product.

It also knows three problems that aren't in this test: a line with no request, a charge for a free request, and a line with the wrong customer or product.

## Repairing them

`python -m src.recover` works on its own copy of the bill. The original lines stay as they were.

- It works out the right charge for the 275 wrong requests only.
- It replaces those records in one transaction. If a price is missing or anything else fails, the whole repair is undone.
- It writes one row for each fix, with the old charge, the new charge, the reason and the evidence.
- Each fix gets an ID made from the data, the version and the request. Running the repair again finds the same ID and does nothing.
- A line that is still waiting is left alone. A line with no request is set aside for a person and is never billed.

## Checking the repair

[`recovery_full.sql`](../src/sql/recovery_full.sql) builds the whole bill again from the requests and the prices. It never looks at the broken bill. Then both bills are compared record by record, and again by customer, by product and by both. There were no differences.

## The times

Each way ran five times after one warm-up, taking turns, with one thread. The times below are the middle ones.

| | Fix only the mistakes | Redo the whole bill |
| --- | ---: | ---: |
| Repair only | 0.021390 s | 0.204319 s |
| Search and repair | 2.513676 s | 2.443425 s |

"Repair only" starts when the mistakes are already known. "Search and repair" includes finding them and, for the first way, copying the bill. Neither one includes saving files or the final comparison. This was on Windows 11 with Python 3.12.15 and DuckDB 1.5.6.

## The dashboard and the page

`python -m src.export_demo` saves the results as small JSON files in `demo_data/`, with a checksum for each. The dashboard and the API read those files, so they don't need the databases. If a file was changed by hand, the dashboard says so and stops.

`python scripts/page_data.py` makes `site/requests.json` for the live site and the video.

## What I'd do next

- **Check only what's new.** The search looks at the whole month every time. Most of it hasn't changed since the last run.
- **Split the work by day,** so a bigger bill can be checked in parts at the same time.
- **Connect to a real bill,** with someone who approves each fix before it's applied.

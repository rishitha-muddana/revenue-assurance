<div align="center">

<img src="site/icon.svg" width="88" alt="A paper bill with a green tick">

# Revenue Assurance

**Find the billing mistakes. Fix only those.**

[**Live site**](https://rishitha-muddana.github.io/revenue-assurance/) · [Demo](#demo) · [Results](#results) · [Features](#features) · [Getting started](#getting-started) · [How it works](#how-it-works) · [API](#api) · [Documentation](#documentation)

<a href="https://github.com/rishitha-muddana/revenue-assurance/actions/workflows/test.yml"><img alt="Test status" src="https://github.com/rishitha-muddana/revenue-assurance/actions/workflows/test.yml/badge.svg"></a>
<img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
<img alt="DuckDB" src="https://img.shields.io/badge/DuckDB-1.5-FFF000?logo=duckdb&logoColor=black">
<img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.170-009688?logo=fastapi&logoColor=white">
<img alt="Streamlit" src="https://img.shields.io/badge/Streamlit-1.65-FF4B4B?logo=streamlit&logoColor=white">
<img alt="Docker" src="https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white">

<a href="https://rishitha-muddana.github.io/revenue-assurance/"><img src="docs/images/page.png" width="900" alt="Four searches joined to the lines on a bill. One search has no line and another has two, but the totals are the same"></a>

</div>

Many companies charge for every search, message or API call. That makes millions of tiny charges, and some of them go wrong. Revenue Assurance checks every request against the bill, finds the mistakes and repairs only the records that need it.

In a test with 100,000 made-up requests, it found all 275 mistakes I had hidden. The repaired bill matched a bill built from zero, down to a millionth of a dollar.

## Demo

[![Watch the 48-second video](site/poster.jpg)](https://rishitha-muddana.github.io/revenue-assurance/#video)

This 48-second video explains the whole project with one small bill, from the problem to the result. It has a voice and on-screen text. You can also [open it on its own](https://rishitha-muddana.github.io/revenue-assurance/revenue-assurance.mp4) or [try the live site](https://rishitha-muddana.github.io/revenue-assurance/).

<div align="center">
<a href="https://rishitha-muddana.github.io/revenue-assurance/"><img src="docs/images/demo.gif" width="800" alt="Clip from the video: the totals match, then one search turns out to be missing and one is there twice"></a>
</div>

This clip shows how two mistakes can hide behind a correct total.

## Why Revenue Assurance?

Checking the total isn't enough. Say a customer makes four searches and the bill has four lines. The total is right, so it looks fine. But one search has no line and another has two.

Those two mistakes cancel each other out, so nobody notices. This project catches them because it checks each request, not the sum.

## Results

| | |
| --- | --- |
| Requests checked | 100,000 |
| Requests that cost money | 82,767 |
| Mistakes hidden in the bill | 275 |
| **Mistakes found** | **275** |
| Correct records flagged by accident | 0 |
| Late lines that it waited for | 75 |
| Total before the repair | $2,026.599225 |
| **Total after the repair** | **$2,029.748850** |
| Total of a bill built from zero | $2,029.748850 |

The 275 mistakes were 200 missing lines, 50 requests counted twice and 25 wrong prices.

### Was it faster?

I timed two ways to repair the bill, five times each. Partly it was.

| | Fix only the mistakes | Redo the whole bill | |
| --- | ---: | ---: | --- |
| Records changed | 275 | 82,767 | |
| **The repair step** | **0.021 s** | **0.204 s** | **9.6× faster** |
| The full run, with the search for mistakes | 2.51 s | 2.44 s | about the same |

The repair is much faster, but finding the mistakes takes most of the time. To make the full run faster, I'd work on the search next, for example by checking only new requests. I kept this result because it's what I measured.

## Features

- **Three questions for every request:** is there a line, is there only one, and is the price right?
- **Patience:** a late line gets time to arrive before it counts as missing
- **The right price for the day:** when prices change, older requests keep the older price
- **Safe to run again:** every fix has its own ID, so it can't happen twice
- **A record of every fix:** what was wrong, what changed and why
- **Nothing erased:** the original records are never changed
- **A second opinion:** a separate method builds the whole bill from zero and compares every record
- **Exact money:** amounts are decimals with six digits, never rounded floating-point numbers

<table>
<tr>
<td width="50%"><img src="docs/images/dashboard.png" alt="The dashboard with a table of billing mistakes and the details of request 994"></td>
<td width="50%"><img src="docs/images/audit.png" alt="The dashboard comparing both repairs customer by customer, with no differences"></td>
</tr>
<tr>
<td align="center"><b>The mistakes:</b> filter them, open one, download them</td>
<td align="center"><b>The proof:</b> both repairs agree for every customer</td>
</tr>
<tr>
<td colspan="2"><img src="docs/images/test.png" alt="The page with 100,000 dots, one for each request, and the 275 mistakes marked in color"></td>
</tr>
<tr>
<td colspan="2" align="center"><b>The live site:</b> one dot for each of the 100,000 requests</td>
</tr>
</table>

## Getting started

### Requirements

- [Docker](https://www.docker.com/products/docker-desktop/), or
- [Python 3.12](https://www.python.org/downloads/)

You don't need an account, an API key or a database. The test data is included.

### Installation

**With Docker**

```sh
git clone https://github.com/rishitha-muddana/revenue-assurance.git
cd revenue-assurance
docker compose up
```

Open the dashboard at http://localhost:8501 and the API at http://localhost:8000/docs.

**With Python, on Mac and Linux**

```sh
git clone https://github.com/rishitha-muddana/revenue-assurance.git
cd revenue-assurance
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

**With Python, on Windows (PowerShell)**

```powershell
git clone https://github.com/rishitha-muddana/revenue-assurance.git
cd revenue-assurance
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Then open http://localhost:8501 and try this:

1. Choose **Start guided walkthrough**. It explains the project in five short steps.
2. Choose **Explore the data and technical evidence**, then open **Discrepancy Explorer**.
3. Type `994` under **Find a request**. That request was counted twice. You can see both lines, the right price and the fix.
4. Open **Recovery & Audit** to compare both repairs.

### Hosted copy

The [live site](https://rishitha-muddana.github.io/revenue-assurance/) is a page on GitHub Pages, [published on every change](.github/workflows/site.yml). It uses the real results of the test. The dashboard and the API need Python, so they run on your computer.

### Run the full test again

The dashboard reads saved results, so it opens right away. To make the 100,000 requests and check them yourself:

```sh
python -m src.generate       # make 100,000 requests and a correct bill
python -m src.reconcile      # hide 275 mistakes in a copy, then find them
python -m src.recover        # repair them, compare with a bill built from zero, and time both
python -m src.export_demo    # save the results for the dashboard
```

The first three take about a minute. The same seed always makes the same data, so you'll get the same totals. The times depend on your computer. After the last command, run `python scripts/page_data.py` to update the page too.

## How it works

```mermaid
flowchart TD
  A([Requests]) --> C[Match each request with its bill lines]
  B([Bill lines]) --> C
  P([Prices by date]) --> C
  C --> D{Is there a line?}
  D -->|no, and time is up| M[Missing]
  D -->|not yet| W[Wait]
  D -->|yes| E{Only one?}
  E -->|no| T[Counted twice]
  E -->|yes| F{Right price?}
  F -->|no| R[Wrong price]
  F -->|yes| OK([Correct, left alone])
  M --> X[Work out the right charge]
  T --> X
  R --> X
  X --> Y[Replace only these records and write down why]
  Y --> Z[Compare with a bill built from zero]
```

1. **Make the test.** A seeded generator makes 100,000 requests from 10 customers. Some are free, like failed requests and health checks, so a missing line isn't always a mistake.
2. **Break it.** A separate step hides 275 mistakes and makes 75 lines late. It keeps the answers in a table that the check never reads.
3. **Check it.** [DuckDB](https://duckdb.org) matches every request with its lines and with the price on that day. The rules are plain SQL in [`src/sql`](src/sql).
4. **Repair it.** Only the wrong records are replaced, in one transaction. If anything fails, nothing changes.
5. **Prove it.** Another query builds the whole bill from the requests and prices alone, without looking at the broken bill. Every record has to match.

More detail is in [How it works](docs/HOW_IT_WORKS.md).

## API

The API runs the same SQL on your own records. Start it with `uvicorn src.api:app`, or with Docker as shown above.

```sh
curl http://localhost:8000/check -H "content-type: application/json" -d @examples/bill.json
```

[`examples/bill.json`](examples/bill.json) is the bill from the top of this page. The totals match, and the API still finds both mistakes:

```json
{
  "requests": 4,
  "lines": 4,
  "should_be_total": "0.020000",
  "billed_total": "0.020000",
  "mistakes": [
    { "request_id": "C", "kind": "duplicate", "should_be": "0.005000", "billed": "0.010000", "difference": "0.005000" },
    { "request_id": "B", "kind": "missing", "should_be": "0.005000", "billed": "0.000000", "difference": "-0.005000" }
  ]
}
```

The real answer has a few more fields, including the reason for each mistake.

| Address | What it does |
| --- | --- |
| `POST /check` | Checks your own requests, bill lines and prices. Nothing is saved |
| `GET /summary` | Totals of the saved test |
| `GET /mistakes` | The 275 mistakes. Filter with `kind` and `customer` |
| `GET /requests/{id}` | One request with its price, its lines and its fix |

## Built with

- **Data and rules:** Python, DuckDB, SQL, NumPy and pandas
- **Dashboard:** Streamlit and Altair
- **API:** FastAPI
- **Live site:** HTML, CSS and JavaScript, without a framework
- **Testing:** pytest and GitHub Actions
- **Video:** Python, [Cinetic Studio](https://github.com/Leonxlnx/cinetic) and [Kokoro](https://github.com/thewh1teagle/kokoro-onnx) for the voice

## Project structure

```text
app.py        The dashboard
src/          The generator, the check, the repair and the API
src/sql/      The billing rules
demo_data/    Saved results of the test
site/         The live site
film/         The video and its soundtrack, as code
examples/     A small bill for the API
tests/        133 tests
docs/         How it works, and how the video is made
```

Start with [`src/sql/exceptions.sql`](src/sql/exceptions.sql) for the rules and [`src/recovery.py`](src/recovery.py) for the repair.

## Testing

```sh
python -m pytest
```

133 tests cover the billing rules, the repair, the dashboard, the API and the page. They include mistakes on the edge of a price change, lines that arrive at the exact moment of the check, running the same repair twice, and a repair that fails halfway. GitHub Actions runs them on every push, rebuilds all 100,000 requests, and starts the Docker version.

## Data and limits

- **The data is made up.** I hid the mistakes myself, so finding all of them shows that the rules work. It doesn't show how often real bills go wrong.
- **The amounts are small.** The prices are invented, and the repair moved $3.15 in total. The point is the method, not the money.
- **It ran on one computer.** The times are from one computer, using one thread. A real company would need to split the work by day.
- **It suggests fixes.** It repairs its own copy and doesn't connect to a real billing system.

## Documentation

- [How it works, in detail](docs/HOW_IT_WORKS.md)
- [How the video is made](docs/FILM.md)
- [Font licenses](docs/licenses)

## Author

**Rishitha Muddana**: [Portfolio](https://rishitha-muddana.github.io/) · [GitHub](https://github.com/rishitha-muddana)

[MIT License](LICENSE)

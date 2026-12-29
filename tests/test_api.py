"""The API reads the saved test and runs the same SQL on records you send."""

from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from src.api import app

client = TestClient(app)


def request(name, minute=0, **extra):
    return {"id": name, "customer": "acme", "product": "search", "time": f"2026-01-10T09:{minute:02d}:00Z", **extra}


def line(name, request_id, charge="0.005", unit_price="0.005"):
    return {"id": name, "request_id": request_id, "unit_price": unit_price, "charge": charge}


CLEAN = {
    "requests": [request(name, n) for n, name in enumerate("ABCD")],
    "lines": [line(f"line-{name}", name) for name in "ABCD"],
    "prices": [{"customer": "acme", "product": "search", "unit_price": "0.005",
                "start": "2026-01-01T00:00:00Z", "end": "2026-02-01T00:00:00Z"}],
    "checked_at": "2026-01-11T00:00:00Z",
}


@pytest.fixture
def bill():
    return deepcopy(CLEAN)


def check(data):
    response = client.post("/check", json=data)
    assert response.status_code == 200, response.text
    return response.json()


def found(result):
    return {(m["request_id"], m["kind"]) for m in result["mistakes"]}


def test_a_correct_bill_has_no_mistakes(bill):
    result = check(bill)
    assert result["mistakes"] == []
    assert result["should_be_total"] == result["billed_total"] == "0.020000"


def test_matching_totals_do_not_hide_two_mistakes(bill):
    bill["lines"] = [line("1", "A"), line("2", "C"), line("3", "C"), line("4", "D")]
    result = check(bill)
    assert result["should_be_total"] == result["billed_total"] == "0.020000"
    assert found(result) == {("B", "missing"), ("C", "duplicate")}


def test_a_wrong_price_is_found_with_the_exact_difference(bill):
    bill["lines"][3] = line("line-D", "D", charge="0.015")
    result = check(bill)
    assert found(result) == {("D", "incorrect_price")}
    assert result["mistakes"][0]["difference"] == "0.010000"


def test_the_price_on_the_day_is_used(bill):
    bill["prices"] = [
        {**bill["prices"][0], "end": "2026-01-10T09:02:00Z"},
        {**bill["prices"][0], "start": "2026-01-10T09:02:00Z", "unit_price": "0.004"},
    ]
    assert found(check(bill)) == {("C", "incorrect_price"), ("D", "incorrect_price")}


def test_a_late_line_waits_before_it_counts_as_missing(bill):
    bill["lines"] = bill["lines"][:3]
    early = check({**bill, "checked_at": "2026-01-10T09:10:00Z"})
    assert (early["mistakes"], early["still_waiting"]) == ([], 1)
    later = check({**bill, "checked_at": "2026-01-10T09:18:00Z"})
    assert (found(later), later["still_waiting"]) == ({("D", "missing")}, 0)


def test_free_requests_and_unknown_lines(bill):
    bill["requests"][0]["billable"] = False
    bill["lines"].append(line("line-X", "X"))
    assert found(check(bill)) == {("A", "nonbillable_metered"), ("X", "orphan")}


def test_a_request_at_the_moment_of_the_check_counts(bill):
    assert check({**bill, "checked_at": "2026-01-10T09:03:00Z"})["should_be_total"] == "0.020000"


def test_time_zones_become_utc(bill):
    bill["requests"][0]["time"] = "2026-01-10T01:00:00-08:00"
    assert check(bill)["mistakes"] == []


@pytest.mark.parametrize("change", [
    lambda b: b["requests"].append(b["requests"][0]),
    lambda b: b["lines"].append(b["lines"][0]),
    lambda b: b["prices"].append(b["prices"][0]),
    lambda b: b["prices"][0].update(end="2026-01-05T00:00:00Z"),
    lambda b: b["requests"][0].update(time="2026-03-01T00:00:00Z"),
    lambda b: b["requests"][0].update(units=0),
    lambda b: b["lines"][0].update(charge="0.0000001"),
    lambda b: b.update(requests=[]),
])
def test_bad_input_gets_a_clear_answer(bill, change):
    change(bill)
    response = client.post("/check", json=bill)
    assert response.status_code == 422
    assert response.json()["detail"]


def test_saved_test_run():
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/summary").json()["population"]["source_events"] == 100_000
    counts = {kind: client.get("/mistakes", params={"kind": kind}).json()["total"]
              for kind in ("missing", "duplicate", "incorrect_price")}
    assert counts == {"missing": 200, "duplicate": 50, "incorrect_price": 25}
    page = client.get("/mistakes", params={"limit": 5, "offset": 272}).json()
    assert (page["total"], len(page["mistakes"])) == (275, 3)


def test_one_request_with_its_repair():
    row = client.get("/mistakes", params={"kind": "duplicate", "limit": 1}).json()["mistakes"][0]
    detail = client.get(f"/requests/{row['event_id']}").json()
    assert len(detail["metering"]) == 2
    assert detail["repair"]["corrected_charge_usd"] == row["expected_charge_usd"]
    assert client.get("/requests/evt_none").status_code == 404


@pytest.mark.parametrize("change", [
    {"checked_at": "9999-12-31T23:59:59.999999Z"},
    {"requests": [{**request("A"), "time": "0001-01-01T00:00:00+14:00"}]},
    {"lines": [line("one", "A", charge="999999999999"), line("two", "B", charge="999999999999")]},
])
def test_impossible_dates_and_amounts_get_a_clear_answer(bill, change):
    response = TestClient(app, raise_server_exceptions=False).post("/check", json={**bill, **change})
    assert response.status_code == 422

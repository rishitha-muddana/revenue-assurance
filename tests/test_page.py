"""The page and the film read one data file. It has to match the saved test, and the page has to be complete."""

from decimal import Decimal
import json
from pathlib import Path
import re

from scripts.page_data import OUTPUT, page_data
from src.demo import load_demo

SITE = Path(__file__).resolve().parents[1] / "site"


def test_page_data_matches_the_saved_test():
    data = page_data()
    assert json.loads(OUTPUT.read_text(encoding="utf-8")) == data
    assert Decimal(data["billed"]) + sum(Decimal(row["fix"]) for row in data["mistakes"]) == Decimal(data["right"])


def test_every_file_the_page_uses_exists():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    css = (SITE / "page.css").read_text(encoding="utf-8")
    used = re.findall(r'(?:src|href|poster)="([^"#:]+)"', html) + re.findall(r"url\(([^)]+)\)", css)
    assert used and [name for name in used if not (SITE / name).is_file()] == []


def test_the_numbers_written_on_the_page_are_the_measured_ones():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    rows = {(row["scope"], row["approach"]): row for row in load_demo()["benchmarks"]["summary"]}
    for scope, digits in (("repair_only", 3), ("end_to_end", 2)):
        for approach in ("full", "targeted"):
            assert f"{rows[scope, approach]['median_seconds']:.{digits}f} seconds" in html
    ratio = rows["repair_only", "full"]["median_seconds"] / rows["repair_only", "targeted"]["median_seconds"]
    assert f"{ratio:.1f} times faster" in html

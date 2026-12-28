from copy import deepcopy
from decimal import Decimal
import hashlib
import getpass
import json
import os
from pathlib import Path
import shutil
import subprocess

import duckdb
import pytest
from streamlit.testing.v1 import AppTest

from src import demo
from src.database import build_database
from src.demo import DemoDataError, benchmark_comparisons, filter_rows, format_money, load_demo, money, visible_metering
from src.export_demo import export_demo
from src.reconcile import build_scenario
from src.recover import build_recovery
from src.scenarios import file_signature

PROJECT = Path(__file__).resolve().parents[1]


def _update_asset(directory, name, payload):
    content = (json.dumps(payload, sort_keys=True) + "\n").encode()
    (directory / name).write_bytes(content)
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"][name] = {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def _app(monkeypatch, directory):
    monkeypatch.setattr(demo, "DEMO_DIR", directory)
    return AppTest.from_file(str(PROJECT / "app.py")).run(timeout=30)


def _metrics(app):
    return {metric.label: metric.value for metric in app.metric}


def _details(app, view="Discrepancy Explorer"):
    app.button(key="explore_details").click().run(timeout=30)
    app.selectbox(key="detail_view").select(view).run(timeout=30)
    return app


@pytest.fixture(scope="module")
def export_inputs(tmp_path_factory):
    root = tmp_path_factory.mktemp("demo_export")
    baseline = build_database(root / "baseline.duckdb", event_count=1_000)
    scenario = build_scenario(baseline, root / "reconciliation.duckdb")
    recovery = build_recovery(scenario, root / "recovery.duckdb", baseline, iterations=5, threads=1)
    return baseline, scenario, recovery


def test_export_is_deterministic_verified_and_preserves_inputs(export_inputs, tmp_path):
    baseline, scenario, recovery = export_inputs
    signatures = {path: file_signature(path) for path in export_inputs}
    first = export_demo(scenario, recovery, tmp_path / "first")
    second = export_demo(scenario, recovery, tmp_path / "second")
    assert {path: file_signature(path) for path in export_inputs} == signatures
    assert len(list(first.glob("*.json"))) == 7
    for file in first.glob("*.json"):
        assert file.read_bytes() == (second / file.name).read_bytes()
        assert b"C:\\Users" not in file.read_bytes()
        assert getpass.getuser().encode().lower() not in file.read_bytes().lower()
    data = load_demo(first)
    assert data["summary"]["population"]["source_events"] == 1_000
    assert data["summary"]["verification"]["original_exception_rows"] == 275
    assert data["summary"]["verification"]["corrected_unresolved_exceptions"] == 0
    assert len(data["actions"]) == 275


def test_export_refuses_corrupted_ledgers_and_preserves_existing_snapshot(export_inputs, tmp_path):
    _, scenario, recovery = export_inputs
    output = export_demo(scenario, recovery, tmp_path / "existing")
    before = {path.name: path.read_bytes() for path in output.glob("*.json")}
    corrupted = tmp_path / "corrupted.duckdb"
    shutil.copyfile(recovery, corrupted)
    with duckdb.connect(str(corrupted)) as conn:
        conn.execute("UPDATE targeted_billing_ledger SET charge_usd = charge_usd + CAST('0.000001' AS DECIMAL(18,6)) WHERE event_id = (SELECT MIN(event_id) FROM targeted_billing_ledger)")
    with pytest.raises(ValueError, match="billing results differ"):
        export_demo(scenario, corrupted, output)
    assert {path.name: path.read_bytes() for path in output.glob("*.json")} == before


def test_snapshot_required_fields_totals_precision_and_size(demo_snapshot_dir):
    data = load_demo(demo_snapshot_dir)
    summary = data["summary"]
    assert summary["population"]["source_events"] == 100_000
    assert summary["population"]["nonbillable_events"] == 17_233
    assert summary["snapshots"]["initial"]["exception_rows"] == 350
    assert summary["snapshots"]["followup"]["exception_rows"] == 275
    assert len(data["exceptions"]) == 625
    assert len(data["event_evidence"]) == 350
    assert len(data["groups"]) == 30
    assert sum((money(row["targeted_charge_usd"]) for row in data["groups"]), Decimal(0)) == Decimal("2029.748850")
    assert sum((money(row["recovery_adjustment_usd"]) for row in data["actions"]), Decimal(0)) == Decimal("3.149625")
    assert sum(path.stat().st_size for path in demo_snapshot_dir.glob("*.json")) < 2_000_000
    for row in data["actions"]:
        assert len(row["action_key"]) == 64
        assert Decimal(row["recovery_adjustment_usd"]).as_tuple().exponent == -6


@pytest.mark.parametrize("filename", demo.FILES)
def test_missing_required_file_is_readable_error(demo_snapshot_dir, filename):
    (demo_snapshot_dir / filename).unlink()
    with pytest.raises(DemoDataError, match="incomplete|missing"):
        load_demo(demo_snapshot_dir)


def test_integrity_and_schema_validation_fail_closed(demo_snapshot_dir):
    path = demo_snapshot_dir / "summary.json"
    original = json.loads(path.read_text())
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(DemoDataError, match="integrity"):
        load_demo(demo_snapshot_dir)
    original["population"]["source_events"] += 1
    _update_asset(demo_snapshot_dir, "summary.json", original)
    with pytest.raises(DemoDataError, match="eligibility totals"):
        load_demo(demo_snapshot_dir)


def test_wrong_audit_sign_rejected_even_when_hash_updated(demo_snapshot_dir):
    actions = json.loads((demo_snapshot_dir / "actions.json").read_text())
    actions[0]["recovery_adjustment_usd"] = "999.000000"
    _update_asset(demo_snapshot_dir, "actions.json", actions)
    with pytest.raises(DemoDataError, match="audit adjustment"):
        load_demo(demo_snapshot_dir)


def test_benchmark_math_uses_actual_samples(demo_snapshot_dir):
    data = load_demo(demo_snapshot_dir)
    comparison = benchmark_comparisons(data["benchmarks"]["summary"])
    actual = {(row["scope"], row["approach"]): row["median_seconds"] for row in data["benchmarks"]["summary"]}
    assert comparison["repair_only"]["full_over_targeted"] == actual["repair_only", "full"] / actual["repair_only", "targeted"]
    known = benchmark_comparisons([
        {"scope": "repair_only", "approach": "full", "median_seconds": 4},
        {"scope": "repair_only", "approach": "targeted", "median_seconds": 2},
        {"scope": "end_to_end", "approach": "full", "median_seconds": 10},
        {"scope": "end_to_end", "approach": "targeted", "median_seconds": 12},
    ])
    assert known["repair_only"]["full_over_targeted"] == 2
    assert known["end_to_end"]["targeted_change_pct"] == pytest.approx(20)
    benchmarks = deepcopy(data["benchmarks"])
    benchmarks["summary"][0]["median_seconds"] += 0.01
    _update_asset(demo_snapshot_dir, "benchmarks.json", benchmarks)
    with pytest.raises(DemoDataError, match="trial samples"):
        load_demo(demo_snapshot_dir)


def test_money_has_six_decimal_precision_and_never_accepts_float():
    assert format_money("0.000001") == "$0.000001"
    assert format_money("-3.149625", signed=True) == "−$3.149625"
    assert format_money("3.149625", signed=True) == "+$3.149625"
    assert format_money("2029.748850") == "$2,029.748850"
    with pytest.raises(DemoDataError):
        money(3.149625)


def test_late_visibility_respects_observation(demo_snapshot_dir):
    data = load_demo(demo_snapshot_dir)
    event = next(row["event_id"] for row in data["exceptions"] if row["exception_type"] == "pending_late")
    evidence = data["event_evidence"][event]
    assert visible_metering(evidence, data["summary"]["snapshots"]["initial"]["observed_at"]) == []
    assert len(visible_metering(evidence, data["summary"]["snapshots"]["followup"]["observed_at"])) == 1
    assert not any(row["event_id"] == event for row in data["actions"])


def test_dashboard_only_uses_snapshot_with_databases_unavailable(demo_snapshot_dir, monkeypatch):
    def no_database(*args, **kwargs):
        raise AssertionError("Dashboard attempted to open a local database")
    monkeypatch.setattr(duckdb, "connect", no_database)
    assert not list(demo_snapshot_dir.rglob("*.duckdb"))
    before = {path.name: path.read_bytes() for path in demo_snapshot_dir.glob("*.json")}
    app = _app(monkeypatch, demo_snapshot_dir)
    assert not app.exception
    assert not app.metric and not app.multiselect
    app = _details(app, "Overview")
    metrics = _metrics(app)
    assert metrics["Source events"] == "100,000"
    assert metrics["Proposed adjustment"] == "+$3.149625"
    app.selectbox(key="detail_view").select("Recovery & Audit").run()
    metrics = _metrics(app)
    assert metrics["Before recovery"] == "275" and metrics["After recovery"] == "0"
    assert {path.name: path.read_bytes() for path in demo_snapshot_dir.glob("*.json")} == before
    assert not any("C:\\Users" in row.value or getpass.getuser().lower() in row.value.lower() for row in app.markdown)


def test_missing_snapshot_app_never_substitutes_metrics(tmp_path, monkeypatch):
    app = _app(monkeypatch, tmp_path / "absent")
    assert not app.exception
    assert app.error
    assert not app.metric
    assert "-m src.export_demo" in app.code[0].value


def test_customer_product_filters_update_all_applicable_metrics(demo_snapshot_dir, monkeypatch):
    data = load_demo(demo_snapshot_dir)
    app = _details(_app(monkeypatch, demo_snapshot_dir), "Overview")
    customer, product = "synthetic_customer_01", "web_search"
    app.multiselect(key="customer_filter").set_value([customer]).run()
    app.multiselect(key="product_filter").set_value([product]).run()
    assert not app.exception
    group = filter_rows(data["groups"], [customer], [product])[0]
    exceptions = [row for row in filter_rows(data["exceptions"], [customer], [product]) if row["snapshot_name"] == "followup"]
    metrics = _metrics(app)
    assert metrics["Source events"] == f"{group['source_events']:,}"
    assert metrics["Proposed adjustment"] == format_money(group["recovery_adjustment_usd"], signed=True)
    app.selectbox(key="detail_view").select("Discrepancy Explorer").run()
    metrics = _metrics(app)
    assert metrics["Filtered exception rows"] == str(len(exceptions))
    assert len(app.dataframe[0].value) == len(exceptions)
    app.selectbox(key="detail_view").select("Recovery & Audit").run()
    metrics = _metrics(app)
    assert metrics["Stable audit actions"] == str(group["recovery_actions"])
    # Benchmarks remain explicitly global, not fabricated for a filtered subset.
    app.selectbox(key="detail_view").select("Performance & Tradeoffs").run()
    assert _metrics(app)["Full records repriced"] == "82,767"


@pytest.mark.parametrize("kind,count", [("missing", 200), ("duplicate", 50), ("incorrect_price", 25), ("orphan", 0)])
def test_type_filters_and_empty_results(demo_snapshot_dir, monkeypatch, kind, count):
    app = _details(_app(monkeypatch, demo_snapshot_dir))
    app.selectbox(key="exception_type").select(kind).run()
    assert not app.exception
    assert _metrics(app)["Filtered exception rows"] == str(count)
    if count == 0:
        assert any("No exceptions match" in row.value for row in app.info)


def test_pending_only_filters_and_drilldown(demo_snapshot_dir, monkeypatch):
    app = _details(_app(monkeypatch, demo_snapshot_dir))
    app.selectbox(key="observation_snapshot").select("initial").run()
    app.selectbox(key="exception_state").select("pending").run()
    assert not app.exception
    assert _metrics(app)["Filtered exception rows"] == "75"
    assert _metrics(app)["Billing difference"] == "$0.000000"
    assert _metrics(app)["Filtered pending amount"] == "$2.441475"
    assert app.dataframe[0].value["Recorded records"].sum() == 0
    app.selectbox(key="inspect_event").select_index(len(app.selectbox(key="inspect_event").options) - 1).run()
    assert not app.exception
    app.selectbox(key="observation_snapshot").select("followup").run()
    assert not app.exception
    assert _metrics(app)["Filtered exception rows"] == "0"


def test_event_search_clear_and_audit_granularities(demo_snapshot_dir, monkeypatch):
    app = _details(_app(monkeypatch, demo_snapshot_dir))
    app.text_input(key="event_search").set_value("not_a_real_event").run()
    assert not app.exception
    assert _metrics(app)["Filtered exception rows"] == "0"
    app.text_input(key="event_search").set_value("").run()
    assert not app.exception
    app.selectbox(key="detail_view").select("Recovery & Audit").run()
    for granularity in ("Product", "Customer / product", "Customer"):
        app.radio(key="group_granularity").set_value(granularity).run()
        assert not app.exception
    app.selectbox(key="inspect_action").select_index(len(app.selectbox(key="inspect_action").options) - 1).run()
    assert not app.exception


def test_missing_optional_detail_fields_do_not_crash(demo_snapshot_dir, monkeypatch):
    data = load_demo(demo_snapshot_dir)
    for evidence in data["event_evidence"].values():
        evidence.pop("contract", None)
        evidence.pop("expected_by", None)
    for action in data["actions"]:
        action.pop("reason", None)
        action.pop("retained_occurrence_id", None)
    data["benchmarks"]["parameters"].pop("platform", None)
    data["benchmarks"]["parameters"].pop("measured_at_utc", None)
    for filename, payload in (("event_evidence.json", data["event_evidence"]),
                              ("actions.json", data["actions"]), ("benchmarks.json", data["benchmarks"])):
        _update_asset(demo_snapshot_dir, filename, payload)
    app = _details(_app(monkeypatch, demo_snapshot_dir))
    assert not app.exception
    assert any("not available" in row.value.lower() for row in app.markdown)
    app.selectbox(key="detail_view").select("Recovery & Audit").run()
    assert not app.exception
    app.selectbox(key="detail_view").select("Performance & Tradeoffs").run()
    assert not app.exception


def test_clean_checkout_runs_without_generated_data_or_api_key(demo_snapshot_dir, tmp_path):
    checkout = tmp_path / "clean_checkout"
    checkout.mkdir()
    shutil.copyfile(PROJECT / "app.py", checkout / "app.py")
    (checkout / "src").mkdir()
    for filename in ("__init__.py", "demo.py", "guided.py", "presentation.py"):
        shutil.copyfile(PROJECT / "src" / filename, checkout / "src" / filename)
    shutil.copytree(demo_snapshot_dir, checkout / "demo_data")
    assert not (checkout / "data").exists()
    assert not list(checkout.rglob("*.duckdb"))
    environment = {key: value for key, value in os.environ.items() if not key.endswith("API_KEY")}
    environment["PYTHONUTF8"] = "1"
    code = """
from streamlit.testing.v1 import AppTest
a=AppTest.from_file('app.py').run(timeout=30)
assert not a.exception and not a.metric and not a.multiselect
a.button(key='start_walkthrough').click().run()
for step in range(5):
    assert not a.exception
    assert any(f'Step {step+1} of 5' == c.value for c in a.caption)
    if step < 4: a.button(key='next_step').click().run()
a.button(key='step_details').click().run()
assert len(a.get('download_button'))==1
for view in ('Overview','Discrepancy Explorer','Recovery & Audit','Performance & Tradeoffs','Methodology'):
    a.selectbox(key='detail_view').select(view).run()
    assert not a.exception
print('clean checkout passed')
"""
    import sys
    result = subprocess.run([sys.executable, "-c", code], cwd=checkout, env=environment,
                            capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stderr
    assert "clean checkout passed" in result.stdout


def test_demo_assets_eligible_for_git_and_generated_files_ignored(tmp_path):
    git = shutil.which("git")
    if git is None:
        pytest.skip("Git is not installed; inspect ignore rules locally before publishing")
    scratch = tmp_path / "ignore_verification"
    scratch.mkdir()
    shutil.copyfile(PROJECT / ".gitignore", scratch / ".gitignore")
    environment = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    subprocess.run([git, "init", "-q", str(scratch)], env=environment, capture_output=True, check=True)
    assets = [f"demo_data/{name}" for name in ("manifest.json", *demo.FILES)]
    generated = [".venv/Scripts/python.exe", "data/recovery.duckdb", "data/reconciliation_reports/exceptions.csv",
                 "data/revenue_assurance.duckdb", ".streamlit/secrets.toml"]
    result = subprocess.run([git, "-C", str(scratch), "check-ignore", "--no-index", "--stdin", "-z"],
                            input=b"\0".join(path.encode() for path in assets + generated) + b"\0",
                            capture_output=True, env=environment)
    assert result.returncode == 0, result.stderr
    assert set(filter(None, result.stdout.decode().split("\0"))) == set(generated)


def test_git_checkout_preserves_snapshot_hashes_with_windows_line_endings(tmp_path):
    """A Windows Git default must not change manifest-verified JSON bytes."""
    git = shutil.which("git")
    if git is None:
        pytest.skip("Git is not installed")
    scratch = tmp_path / "tracked_snapshot"
    checkout = tmp_path / "checkout"
    scratch.mkdir()
    checkout.mkdir()
    shutil.copyfile(PROJECT / ".gitattributes", scratch / ".gitattributes")
    shutil.copytree(PROJECT / "demo_data", scratch / "demo_data")
    environment = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    def run(*arguments):
        return subprocess.run([git, "-C", str(scratch), "-c", "core.autocrlf=true", *arguments],
                              env=environment, capture_output=True, check=True)
    run("init", "-q")
    run("add", ".gitattributes", "demo_data")
    run("checkout-index", "--all", f"--prefix={checkout.as_posix()}/")
    for file in (PROJECT / "demo_data").glob("*.json"):
        assert (checkout / "demo_data" / file.name).read_bytes() == file.read_bytes()
    assert load_demo(checkout / "demo_data")["summary"]["population"]["source_events"] == 100_000

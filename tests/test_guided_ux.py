import csv
import io
import re
from pathlib import Path

import duckdb
import pytest
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1 import app_test

from src import demo
from src.demo import load_demo
from src.guided import DETAIL_VIEWS, DISCLOSURE, EXPLORE_LABELS, EXPLORER_BUTTON, EXPLORER_INTRO, STEP_EXPLANATIONS, STEP_TITLES, WELCOME_PARAGRAPHS, WELCOME_SUBTITLE
from src.presentation import ISSUE_LABELS, customer_label, issue_options, matches_request, request_label

PROJECT = Path(__file__).resolve().parents[1]


def app(monkeypatch, directory):
    monkeypatch.setattr(demo, "DEMO_DIR", directory)
    return AppTest.from_file(str(PROJECT / "app.py")).run(timeout=30)


def metrics(ui):
    return {item.label: item.value for item in ui.metric}


def text(ui):
    return written(ui).replace("\\$", "$")


def written(ui):
    """The text as it is sent to the page, before Streamlit formats it."""
    return "\n".join(item.value for group in (ui.markdown, ui.caption, ui.info, ui.warning, ui.header, ui.subheader) for item in group)


def test_welcome_exact_copy_and_no_advanced_content(monkeypatch, demo_snapshot_dir):
    ui = app(monkeypatch, demo_snapshot_dir)
    assert not ui.exception
    assert ui.title[0].value == "Revenue Assurance"
    assert ui.subheader[0].value == WELCOME_SUBTITLE
    paragraphs = [item.value for item in ui.markdown]
    for paragraph in WELCOME_PARAGRAPHS:
        assert paragraph in paragraphs
    positions = [paragraphs.index(label) for label in EXPLORE_LABELS]
    assert positions == sorted(positions)
    assert ui.button(key="start_walkthrough").label == "Start guided walkthrough"
    assert ui.button(key="start_walkthrough").proto.type == "primary"
    assert ui.button(key="explore_details").label == "Explore the data and technical evidence"
    assert EXPLORER_INTRO in paragraphs
    assert "3 to 5 minutes" in [item.value for item in ui.caption]
    assert not ui.metric and not ui.selectbox and not ui.multiselect
    assert not ui.dataframe and not ui.table and not ui.json


def test_ordered_walkthrough_next_back_boundaries_and_saved_values(monkeypatch, demo_snapshot_dir):
    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="start_walkthrough").click().run()
    assert ui.button(key="back_step").disabled
    expected = (
        {"Source events": "100,000", "Billable events": "82,767", "Legitimate nonbillable events": "17,233"},
        {"Confirmed billing mistakes": "275", "Missing billing records": "200", "Extra usage records": "50", "Wrong price applied": "25"},
        {"Stable audit actions": "275", "Confirmed exceptions after recovery": "0", "Initial billing difference": "−$3.149625", "Total signed adjustment": "+$3.149625"},
        {}, {},
    )
    for step, title in enumerate(STEP_TITLES):
        assert not ui.exception
        assert ui.header[0].value == title
        assert f"Step {step+1} of 5" in [item.value for item in ui.caption]
        for key, value in expected[step].items():
            assert metrics(ui)[key] == value
        if step == 1:
            assert "75 late events" in text(ui) and "separate from the 275" in text(ui)
        if step == 2:
            assert "116,083 units" in text(ui) and "$2,029.748850" in text(ui)
            assert "does not create an additional correction" in text(ui)
        if step == 3:
            times = [table.value["Median time"].tolist() for table in ui.table]
            assert times == [["0.204319 seconds", "0.021390 seconds"], ["2.443425 seconds", "2.513676 seconds"]]
            assert "9.6 times faster" in text(ui) and "2.9% slower" in text(ui)
            assert "Saved local benchmark measurements" in text(ui)
            assert "What did we learn?" in text(ui)
            assert "**The key takeaway:** Targeted recovery reduces unnecessary reprocessing, but its overall efficiency depends on dataset size, discrepancy rate, and the cost of identifying and correcting errors." in text(ui)
            assert "do not establish production-scale performance, infrastructure cost savings" in text(ui)
        if step == 4:
            assert "Engineering Takeaways" in text(ui)
            assert "Across 100,000 simulated API requests, the pipeline identified and corrected 275 discrepancies using idempotent recovery, with results independently verified against a full rebuild." in text(ui)
        if step < 4:
            ui.button(key="next_step").click().run()
    assert ui.button(key="next_step").disabled
    assert DISCLOSURE in text(ui)
    ui.button(key="back_step").click().run()
    assert ui.header[0].value == STEP_TITLES[3]


def test_progress_survives_detail_and_welcome_navigation(monkeypatch, demo_snapshot_dir):
    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="start_walkthrough").click().run()
    ui.button(key="next_step").click().run()
    ui.button(key="walkthrough_details").click().run()
    assert ui.selectbox(key="detail_view").value == "Overview"
    ui.button(key="resume_walkthrough").click().run()
    assert "Step 2 of 5" in text(ui)
    ui.button(key="welcome").click().run()
    assert not ui.metric and not ui.multiselect
    ui.button(key="start_walkthrough").click().run()
    assert "Step 2 of 5" in text(ui)


def test_guidance_is_global_and_detail_filters_persist(monkeypatch, demo_snapshot_dir):
    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="explore_details").click().run()
    ui.multiselect(key="customer_filter").set_value(["synthetic_customer_01"]).run()
    filtered = metrics(ui)["Source events"]
    assert filtered != "100,000"
    ui.button(key="resume_walkthrough").click().run()
    assert metrics(ui)["Source events"] == "100,000"
    assert not ui.multiselect
    ui.button(key="walkthrough_details").click().run()
    assert ui.multiselect(key="customer_filter").value == ["synthetic_customer_01"]
    assert metrics(ui)["Source events"] == filtered


def test_example_opens_exact_original_request_and_returns_to_step(monkeypatch, demo_snapshot_dir):
    data = load_demo(demo_snapshot_dir)
    example = next(row for row in data["exceptions"] if row["snapshot_name"] == "followup" and row["exception_type"] == "missing")
    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="start_walkthrough").click().run()
    ui.button(key="next_step").click().run()
    ui.button(key="inspect_example").click().run()
    assert not ui.exception
    assert ui.selectbox(key="detail_view").value == "Discrepancy Explorer"
    assert ui.selectbox(key="inspect_event").value == example["event_id"]
    assert metrics(ui)["Filtered exception rows"] == "1"
    assert request_label(example["event_id"]) in ui.dataframe[0].value["Request"].tolist()
    assert example["event_id"] in [code.value for code in ui.code]
    ui.button(key="resume_walkthrough").click().run()
    assert "Step 2 of 5" in text(ui)


def test_friendly_aliases_are_unambiguous_and_searchable(demo_snapshot_dir):
    ids = list(load_demo(demo_snapshot_dir)["event_evidence"])
    assert len({request_label(event_id) for event_id in ids}) == len(ids)
    assert request_label("evt_000003138") == "Request #3,138"
    assert customer_label("synthetic_customer_01") == "Customer 01"
    assert request_label("evt_3138") == "evt_3138"
    for query in ("evt_000003138", "Request #3,138", "request #3138"):
        assert matches_request("evt_000003138", query)
    assert not matches_request("evt_000003138", "different")


def test_filtered_download_retains_exact_ids_values_and_headings(monkeypatch, demo_snapshot_dir):
    storages = []
    original = app_test.MemoryMediaFileStorage
    def capture(*args, **kwargs):
        storage = original(*args, **kwargs)
        storages.append(storage)
        return storage
    monkeypatch.setattr(app_test, "MemoryMediaFileStorage", capture)
    data = load_demo(demo_snapshot_dir)
    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="explore_details").click().run()
    ui.selectbox(key="detail_view").select("Discrepancy Explorer").run()
    ui.multiselect(key="customer_filter").set_value(["synthetic_customer_01"]).run()
    ui.selectbox(key="exception_type").select("incorrect_price").run()
    button = ui.get("download_button")[0]
    download = storages[-1].get_file(button.proto.url.rsplit("/", 1)[-1])
    rows = list(csv.DictReader(io.StringIO(download.content.decode())))
    originals = [row for row in data["exceptions"] if row["snapshot_name"] == "followup" and row["customer_id"] == "synthetic_customer_01" and row["exception_type"] == "incorrect_price"]
    assert {row["Request ID"] for row in rows} == {row["event_id"] for row in originals}
    assert len(rows) == len(originals) == len(ui.dataframe[0].value)
    assert all(row["Customer"] == "Customer 01" and row["Customer ID"] == "synthetic_customer_01" for row in rows)
    assert all(row["Billing issue"] == "Wrong price applied" for row in rows)
    assert all(row["Request"] == request_label(row["Request ID"]) for row in rows)
    assert all(row["Billing difference"] == "+$0.010000" for row in rows)
    assert all(row["Exception type"] == "incorrect_price" for row in rows)


@pytest.mark.parametrize("view", DETAIL_VIEWS)
def test_all_detail_views_are_read_only_and_controls_relevant(monkeypatch, demo_snapshot_dir, view):
    before = {path.name: path.read_bytes() for path in demo_snapshot_dir.glob("*.json")}
    def unavailable(*args, **kwargs):
        raise AssertionError("A UI view opened a database")
    monkeypatch.setattr(duckdb, "connect", unavailable)
    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="explore_details").click().run()
    ui.selectbox(key="detail_view").select(view).run()
    assert not ui.exception
    assert bool(ui.multiselect) == (view in DETAIL_VIEWS[:3])
    assert any(item.key == "observation_snapshot" for item in ui.selectbox) == (view in DETAIL_VIEWS[:2])
    assert {path.name: path.read_bytes() for path in demo_snapshot_dir.glob("*.json")} == before


def test_illustrative_totals_agree_while_requests_disagree(monkeypatch, demo_snapshot_dir):
    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="start_walkthrough").click().run()
    example = ui.table[0].value
    assert len(example) == 5
    assert example["Expected records"].sum() == example["Recorded records"].sum() == 4
    assert sum(example["Expected records"] != example["Recorded records"]) == 2
    assert example.iloc[-1]["Usage"] == "Free health check"
    assert example.iloc[-1]["Expected records"] == example.iloc[-1]["Recorded records"] == 0
    assert "separate from the verified dataset" in text(ui)
    assert "Matching totals do not always mean accurate billing. Reconciliation checks that the correct requests were recorded, not just that the totals agree." in text(ui)
    assert metrics(ui)["Source events"] == "100,000"
    assert metrics(ui)["Billable events"] == "82,767"
    assert "**API event:**" not in text(ui)
    for definition in ("Billable event", "Metered event", "Reconciliation"):
        assert f"**{definition}:**" in text(ui)


def test_each_step_explains_what_to_notice_before_its_metrics(monkeypatch, demo_snapshot_dir):
    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="start_walkthrough").click().run()
    for step in range(5):
        assert STEP_EXPLANATIONS[step] in text(ui)
        # Tree order verifies context appears before the first metrics or table.
        nodes = list(ui.main)
        explanation = next(i for i, node in enumerate(nodes) if node.type == "markdown" and node.value == STEP_EXPLANATIONS[step])
        content = [i for i, node in enumerate(nodes) if node.type in ("metric", "table", "dataframe")]
        assert all(explanation < index for index in content)
        assert ui.button(key="back_step").label == "Previous Step"
        assert ui.button(key="next_step").label == "Next Step"
        assert not any(button.key == "resume_walkthrough" for button in ui.button)
        if step < 4:
            ui.button(key="next_step").click().run()


def test_explorer_navigation_is_stacked_in_one_main_column(monkeypatch, demo_snapshot_dir):
    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="start_walkthrough").click().run()
    ui.button(key="next_step").click().run()
    ui.button(key="next_step").click().run()
    ui.button(key="walkthrough_details").click().run()
    nav_columns = [column for column in ui.get("column") if [button.key for button in column.button] == ["welcome", "resume_walkthrough"]]
    assert len(nav_columns) == 1
    assert [button.label for button in nav_columns[0].button] == ["Back to Welcome", "Return to Walkthrough"]
    assert not ui.sidebar.button
    ui.button(key="welcome").click().run()
    assert not any(button.key in ("welcome", "resume_walkthrough") for button in ui.button)
    assert ui.subheader[0].value == WELCOME_SUBTITLE
    ui.button(key="explore_details").click().run()
    ui.button(key="resume_walkthrough").click().run()
    assert "Step 3 of 5" in text(ui)


def test_optional_explorer_description_precedes_its_button(monkeypatch, demo_snapshot_dir):
    ui = app(monkeypatch, demo_snapshot_dir)
    for screen in ("welcome", "walkthrough"):
        if screen == "walkthrough":
            ui.button(key="start_walkthrough").click().run()
        nodes = list(ui.main)
        intro = next(i for i, node in enumerate(nodes) if node.type == "markdown" and node.value == EXPLORER_INTRO)
        action = next(i for i, node in enumerate(nodes) if node.type == "button" and node.label == EXPLORER_BUTTON)
        assert intro < action


def test_short_issue_labels_descriptions_zero_categories_and_raw_types(monkeypatch, demo_snapshot_dir):
    expected = {"missing": "Missing billing record", "duplicate": "Double-counted request", "incorrect_price": "Wrong price applied",
                "pending_late": "Awaiting usage record", "orphan": "No matching API request"}
    assert all(ISSUE_LABELS[key] == value for key, value in expected.items())
    data = load_demo(demo_snapshot_dir)
    follow = [row for row in data["exceptions"] if row["snapshot_name"] == "followup"]
    options, counts = issue_options(follow)
    assert options[0] == "all"
    zero_start = next(i for i, kind in enumerate(options[1:], 1) if not counts[kind])
    assert all(counts[kind] for kind in options[1:zero_start])
    assert all(not counts[kind] for kind in options[zero_start:])
    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="explore_details").click().run()
    ui.selectbox(key="detail_view").select("Discrepancy Explorer").run()
    assert ui.selectbox(key="exception_type").value == "all"
    assert ui.selectbox(key="exception_type").options[0] == "All billing issues"
    assert "No matching API request (0)" in ui.selectbox(key="exception_type").options
    ui.selectbox(key="exception_type").select("incorrect_price").run()
    assert not ui.exception
    assert ui.selectbox(key="exception_type").value == "incorrect_price"
    assert "Wrong price applied: The recorded charge does not match the pricing agreement active when the request occurred." in text(ui)
    assert all(value == "Wrong price applied" for value in ui.dataframe[0].value["Billing issue"])
    assert metrics(ui)["Filtered exception rows"] == "25"
    ui.selectbox(key="exception_type").select("orphan").run()
    assert metrics(ui)["Filtered exception rows"] == "0"
    assert "No matching API request:" in text(ui)


def test_snapshot_and_selected_values_have_mobile_readable_descriptions(monkeypatch, demo_snapshot_dir):
    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="explore_details").click().run()
    assert "Overview: See which requests qualify for billing" in text(ui)
    assert ui.selectbox(key="observation_snapshot").options == ["Later snapshot", "Initial snapshot"]
    ui.selectbox(key="observation_snapshot").select("initial").run()
    assert "Initial snapshot: some usage records are still legitimately awaiting delivery." in text(ui)
    ui.multiselect(key="customer_filter").set_value(["synthetic_customer_01"]).run()
    ui.selectbox(key="detail_view").select("Discrepancy Explorer").run()
    assert "Selected customers: Customer 01" in "\n".join(item.value for item in ui.sidebar.caption)
    ui.selectbox(key="exception_state").select("pending").run()
    assert "Awaiting usage record: the delivery deadline has not passed." in text(ui)


def test_primary_metadata_and_examples_use_only_synthetic_identifiers(monkeypatch, demo_snapshot_dir):
    data = load_demo(demo_snapshot_dir)
    assert all(re.fullmatch(r"synthetic_customer_(?:0[1-9]|10)", row["customer_id"]) for row in data["groups"])
    ui = app(monkeypatch, demo_snapshot_dir)
    assert ui.title[0].value == "Revenue Assurance"
    ui.button(key="start_walkthrough").click().run()
    for step in range(5):
        assert not re.search(r"https?://|www\.", text(ui))
        if step < 4:
            ui.button(key="next_step").click().run()
    assert "An audit trail is the recorded history of a correction" in text(ui)
    assert data["actions"][0]["action_key"] in [item.value for item in ui.code]


def test_no_sentence_turns_money_into_a_math_formula(monkeypatch, demo_snapshot_dir):
    def plain_dollars(ui):
        return [line for line in written(ui).splitlines() if "<" not in line and len(re.findall(r"(?<!\\)\$", line)) > 1]

    ui = app(monkeypatch, demo_snapshot_dir)
    ui.button(key="start_walkthrough").click().run()
    for step in range(5):
        assert plain_dollars(ui) == []
        if step < 4:
            ui.button(key="next_step").click().run()
    ui.button(key="step_details").click().run()
    for view in DETAIL_VIEWS:
        ui.selectbox(key="detail_view").select(view).run()
        assert plain_dollars(ui) == []

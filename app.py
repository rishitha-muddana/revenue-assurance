"""Read-only Streamlit demonstration powered entirely by portable JSON snapshots."""

from datetime import datetime
from decimal import Decimal
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from src.demo import (
    DEMO_DIR, DemoDataError, PRODUCT_LABELS, benchmark_comparisons,
    filter_rows, format_money, load_demo, money, money_text, snapshot_fingerprint, visible_metering,
)

from src.guided import (
    DETAIL_EXPLANATIONS, DETAIL_VIEWS, DISCLOSURE, remember_controls, render_navigation,
    render_walkthrough, render_welcome, restore_control,
)
from src.presentation import (
    ISSUE_DESCRIPTIONS, ISSUE_LABELS, STATE_LABELS, csv_bytes, customer_label, issue_label,
    issue_option_label, issue_options, matches_request, request_label,
)

TYPE_LABELS = ISSUE_LABELS
st.session_state.setdefault("screen", "welcome")
st.session_state.setdefault("walkthrough_step", 0)

st.set_page_config(page_title="Revenue Assurance", page_icon="site/icon.svg", layout="wide")
st.markdown("""<style>
 [data-testid="stMainBlockContainer"] {max-width:1280px;padding-top:2rem;padding-bottom:3rem;}
 h1 {letter-spacing:-.025em;font-weight:700;font-size:clamp(1.8rem,3vw,2.5rem);}
 h2 {font-size:clamp(1.35rem,2.2vw,1.9rem);} h3 {font-size:clamp(1.15rem,2vw,1.5rem);}
 [data-testid="stMetricValue"] {font-size:clamp(1.05rem,1.6vw,1.5rem);font-variant-numeric:tabular-nums;}
 [data-testid="stMetricLabel"] {font-size:.88rem;}
 [data-testid="stMetricLabel"] p {white-space:normal;overflow:visible;text-overflow:clip;}
 [data-testid="stButton"] button {min-height:2.6rem;}
 [data-testid="stButton"] button p {white-space:normal;}
 .demo-badge {font-size:.8rem;letter-spacing:.025em;padding:.6rem .8rem;border-left:4px solid #0f7f5f;
 background:rgba(15,127,95,.08);border-radius:4px;margin-bottom:1rem;}
 .flow {display:flex;align-items:center;flex-wrap:wrap;gap:.45rem;margin:.8rem 0 1.4rem;}
 .flow span {border:1px solid rgba(128,128,128,.25);padding:.55rem .7rem;border-radius:7px;font-size:.86rem;}
 .flow b {font-weight:400;opacity:.5;}
 @media (max-width:640px) {
  [data-testid="stHorizontalBlock"] {flex-wrap:wrap;}
  [data-testid="stColumn"] {min-width:100%;flex:1 1 100%;}
 }
</style>""", unsafe_allow_html=True)
st.title("Revenue Assurance")


@st.cache_data(show_spinner=False)
def cached_snapshot(directory: str, fingerprint: tuple):
    return load_demo(Path(directory))


try:
    data = cached_snapshot(str(DEMO_DIR), snapshot_fingerprint(DEMO_DIR))
except DemoDataError as error:
    st.error(str(error))
    st.write("This dashboard needs its verified synthetic demo snapshot. Refresh it locally from the repository root:")
    st.code("python -m src.export_demo", language="bash")
    st.stop()

summary = data["summary"]
comparisons = benchmark_comparisons(data["benchmarks"]["summary"])


def timestamp_label(value):
    return datetime.fromisoformat(value).strftime("%b %d, %Y · %H:%M UTC")


def sum_money(rows, key):
    return sum((money(row[key]) for row in rows), Decimal(0))


def metric_grid(items):
    for start in range(0, len(items), 2):
        for column, (label, value, help_text) in zip(st.columns(min(2, len(items) - start)), items[start:start + 2]):
            with column, st.container(border=True):
                st.metric(label, value, help=help_text)


def count_chart(rows):
    st.markdown("#### Confirmed billing mistakes by type")
    st.caption("Each bar counts confirmed exception rows in the selected snapshot; awaiting records are excluded.")
    chart_rows = [{"Billing issue": TYPE_LABELS.get(kind, kind), "Count": sum(row["exception_type"] == kind for row in rows)}
                  for kind in TYPE_LABELS if any(row["exception_type"] == kind for row in rows)]
    if not chart_rows:
        st.info("No exception rows in this selection.")
        return
    bars = alt.Chart(pd.DataFrame(chart_rows)).mark_bar(cornerRadiusEnd=5, color="#0f7f5f").encode(
        x=alt.X("Count:Q", title="Confirmed exception rows", axis=alt.Axis(format="d"),
                scale=alt.Scale(domain=[0, max(row["Count"] for row in chart_rows) * 1.18])),
        y=alt.Y("Billing issue:N", sort=None, title=None), tooltip=["Billing issue", "Count"])
    labels = bars.mark_text(align="left", dx=6).encode(text="Count:Q")
    st.altair_chart((bars + labels).properties(height=max(125, len(chart_rows) * 48)), width="stretch")


def benchmark_sentence():
    repair, end = comparisons["repair_only"], comparisons["end_to_end"]
    repair_words = (f"{repair['full_over_targeted']:.1f}× faster" if repair["targeted_change_pct"] < 0
                    else f"{repair['targeted_change_pct']:.1f}% slower")
    end_words = f"{abs(end['targeted_change_pct']):.1f}% {'slower' if end['targeted_change_pct'] > 0 else 'faster'}"
    return f"Targeted repair alone was {repair_words}; the complete detection-to-ledger path was {end_words} in the measured local run."


if st.session_state["screen"] == "welcome":
    render_welcome()
    st.stop()
if st.session_state["screen"] == "walkthrough":
    render_walkthrough(data)
    st.stop()

render_navigation("details")
st.header("Technical Explorer")
st.write("The walkthrough teaches the overall process. This optional explorer lets you investigate individual requests and the complete saved results.")
restore_control("detail_view", "Overview")
detail_view = st.selectbox("Detail view", DETAIL_VIEWS, key="detail_view", on_change=remember_controls, width="stretch")
st.caption(f"{detail_view}: {DETAIL_EXPLANATIONS[detail_view]}")

customers, products, snapshot_name = [], [], "followup"
if detail_view in ("Overview", "Discrepancy Explorer", "Recovery & Audit"):
    with st.sidebar:
        st.markdown("### Filter this view")
        restore_control("customer_filter", [])
        restore_control("product_filter", [])
        customers = st.multiselect("Customer", sorted({row["customer_id"] for row in data["groups"]}),
                                   format_func=customer_label, key="customer_filter", placeholder="All customers", on_change=remember_controls, width="stretch")
        st.caption("Selected customers: " + (", ".join(customer_label(value) for value in customers) if customers else "All customers"))
        products = st.multiselect("API product", sorted({row["api_product"] for row in data["groups"]}),
                                  format_func=lambda value: PRODUCT_LABELS.get(value, value),
                                  key="product_filter", placeholder="All API products", on_change=remember_controls, width="stretch")
        st.caption("Selected API products: " + (", ".join(PRODUCT_LABELS.get(value, value) for value in products) if products else "All API products"))
        if detail_view in ("Overview", "Discrepancy Explorer"):
            restore_control("observation_snapshot", "followup")
            snapshot_name = st.selectbox("Observation snapshot", ["followup", "initial"],
                                        format_func=lambda value: "Later snapshot" if value == "followup" else "Initial snapshot",
                                        key="observation_snapshot", on_change=remember_controls, width="stretch")
            st.caption("Later snapshot: late usage records have arrived and cleared." if snapshot_name == "followup" else "Initial snapshot: some usage records are still legitimately awaiting delivery.")
            st.caption("Records visible by " + timestamp_label(data["summary"]["snapshots"][snapshot_name]["observed_at"]))
        else:
            st.caption("Recovery uses the later snapshot after late records arrived.")
        st.caption("Leave filters empty for all customers and products.")


groups = filter_rows(data["groups"], customers, products)
scoped_exceptions = filter_rows(data["exceptions"], customers, products)
observed_exceptions = [row for row in scoped_exceptions if row["snapshot_name"] == snapshot_name]
confirmed = [row for row in observed_exceptions if row["snapshot_status"] == "unresolved"]
pending = [row for row in observed_exceptions if row["snapshot_status"] == "pending"]
actions = filter_rows(data["actions"], customers, products)
snapshot = summary["snapshots"][snapshot_name]
scope_label = f"{len({row['customer_id'] for row in groups})} customers · {len({row['api_product'] for row in groups})} products"

if detail_view == "Overview":
    st.markdown("### Every request needs a traceable outcome")
    st.markdown('<div class="flow"><span>Source API events</span><b>→</b><span>Metering</span><b>→</b><span>Historical pricing</span><b>→</b><span>Reconciliation</span><b>→</b><span>Recovery</span><b>→</b><span>Audit & reporting</span></div>', unsafe_allow_html=True)
    st.caption(f"Current selection: {scope_label} · {timestamp_label(snapshot['observed_at'])}")
    metric_grid([
        ("Source events", f"{sum(row['source_events'] for row in groups):,}", "All source requests, including legitimate nonbillable traffic."),
        ("Billable events", f"{sum(row['billable_events'] for row in groups):,}", "Successful production requests only."),
        ("Affected records", f"{len({row['event_id'] for row in confirmed}):,}", "Unique confirmed event IDs at this observation; pending records excluded."),
        ("Remaining after recovery", str(summary["verification"]["corrected_unresolved_exceptions"]), "Global verified corrected billing records; a zero result applies to every group."),
        ("Proposed adjustment", format_money(sum_money(actions, "recovery_adjustment_usd"), signed=True), "Selected customer/product follow-up adjustments: corrected minus observed. Synthetic amounts only."),
    ])
    st.info(benchmark_sentence())
    left, right = st.columns([1.25, 1], gap="large")
    with left:
        count_chart(confirmed)
    with right:
        st.markdown("#### Evidence preserved, derived state corrected")
        st.table(pd.DataFrame([
            {"State": "Pristine baseline", "Confirmed exceptions": summary["checks"]["pristine_exceptions"]},
            {"State": "Observed · selected snapshot", "Confirmed exceptions": len(confirmed)},
            {"State": "Corrected billing records", "Confirmed exceptions": summary["verification"]["corrected_unresolved_exceptions"]}]))
        initial_pending = {row["event_id"] for row in scoped_exceptions if row["snapshot_name"] == "initial" and row["snapshot_status"] == "pending"}
        follow_pending = {row["event_id"] for row in scoped_exceptions if row["snapshot_name"] == "followup" and row["snapshot_status"] == "pending"}
        st.write(f"**{len(initial_pending - follow_pending):,} delayed events resolved by follow-up.** They are not persistent errors and receive no recovery adjustment.")
        if pending:
            st.warning(f"{len(pending):,} events are pending at this observation; {money_text(sum_money(pending, 'pending_charge_usd'))} is deferred, not classified as a permanent loss.")
    financial = [money(row["estimated_charge_difference_usd"]) for row in confirmed]
    metric_grid([
        ("Gross undercharge", format_money(sum((-amount for amount in financial if amount < 0), Decimal(0))), "Magnitude of negative observed-minus-expected differences."),
        ("Gross overcharge", format_money(sum((amount for amount in financial if amount > 0), Decimal(0))), "Positive observed-minus-expected differences, including extra duplicate charges."),
        ("Billing difference", format_money(sum(financial, Decimal(0)), signed=True), "Pending amounts are excluded from this finalized difference.")])
    st.caption(f"{sum(row['nonbillable_events'] for row in groups):,} nonbillable events here are legitimate exclusions: evaluations, health checks, errors, and rate-limited requests. They are not missing billable meters.")

if detail_view == "Discrepancy Explorer":
    st.markdown("### Inspect the discrepancy, not just the count")
    st.caption(f"Customer/product filters and {timestamp_label(snapshot['observed_at'])} apply to this entire view.")
    restore_control("exception_type", "all")
    restore_control("exception_state", "all")
    restore_control("event_search", "")
    selected_state = st.session_state["exception_state"]
    option_rows = [row for row in observed_exceptions if (selected_state == "all" or row["snapshot_status"] == selected_state)
                   and matches_request(row["event_id"], st.session_state["event_search"])]
    options, counts = issue_options(option_rows)
    kind = st.selectbox("Billing issue", options, format_func=lambda value: issue_option_label(value, counts), key="exception_type",
                        on_change=remember_controls, width="stretch", help="Categories with records appear first. (0) means no occurrences in the current selection.")
    if kind == "all":
        st.caption("All billing issues: includes every issue category in the selected customers, products, snapshot, record status, and request search.")
    else:
        st.caption(f"{TYPE_LABELS[kind]}: {ISSUE_DESCRIPTIONS[kind]} {counts[kind]:,} record(s) in the current selection.")
    st.caption("Categories with records appear first. Categories marked (0) remain available but have no occurrences in this selection.")
    state = st.selectbox("Record status", ["all", "unresolved", "pending"], format_func=lambda value: {"all": "All statuses", **STATE_LABELS}[value],
                         key="exception_state", on_change=remember_controls, width="stretch")
    st.caption({"all": "All statuses: includes confirmed billing differences and usage records still within their delivery deadlines.",
                "unresolved": "Confirmed: the evidence establishes a billing discrepancy that still needs a correction.",
                "pending": "Awaiting usage record: the delivery deadline has not passed. These records are separate from confirmed discrepancies."}[state])
    search = st.text_input("Find a request", placeholder="Request #3,138 or its original ID", key="event_search", on_change=remember_controls).strip()
    rows = [row for row in observed_exceptions if (kind == "all" or row["exception_type"] == kind)
            and (state == "all" or row["snapshot_status"] == state) and matches_request(row["event_id"], search)]
    metric_grid([
        ("Filtered exception rows", f"{len(rows):,}", "One row per event/type; overlaps can create several rows for one event."),
        ("Billing difference", format_money(sum_money(rows, "estimated_charge_difference_usd"), signed=True), "Observed minus expected, with pending amounts deferred."),
        ("Filtered pending amount", format_money(sum_money(rows, "pending_charge_usd")), "Expected amounts still waiting for delivery.")])
    if not rows:
        st.info("No exceptions match these filters. Choose another type, state, customer, product, or snapshot.")
    else:
        table, export_rows = [], []
        for row in rows:
            evidence = data["event_evidence"][row["event_id"]]
            source = evidence.get("source") or {}
            meters = visible_metering(evidence, snapshot["observed_at"])
            display_row = {"Request": request_label(row["event_id"]), "Customer": customer_label(row["customer_id"]),
                           "API product": PRODUCT_LABELS.get(row["api_product"], row["api_product"]),
                           "Billing issue": TYPE_LABELS.get(row["exception_type"], row["exception_type"]),
                           "Status": STATE_LABELS.get(row["snapshot_status"], row["snapshot_status"]),
                           "Expected records": 1 if source.get("billable") else 0, "Recorded records": len(meters),
                           "Expected charge": format_money(row["expected_charge_usd"]), "Recorded charge": format_money(row["observed_charge_usd"]),
                           "Billing difference": format_money(row["estimated_charge_difference_usd"], signed=True)}
            table.append(display_row)
            export_rows.append({**display_row, "Request ID": row["event_id"], "Customer ID": row["customer_id"],
                                "API product ID": row["api_product"], "Exception type": row["exception_type"],
                                "Snapshot status": row["snapshot_status"], "Observation snapshot": snapshot_name,
                                "Observed at UTC": snapshot["observed_at"]})
        st.dataframe(table, hide_index=True, width="stretch", height=330)
        st.download_button("Download filtered billing evidence (CSV)", csv_bytes(export_rows), key="download_evidence", file_name="synthetic_billing_evidence.csv", mime="text/csv")
        event_ids = sorted({row["event_id"] for row in rows})
        restore_control("inspect_event", event_ids[0])
        if st.session_state.get("inspect_event") not in event_ids:
            st.session_state.pop("inspect_event", None)
        event_id = st.selectbox("Select a request to inspect", event_ids, format_func=request_label, key="inspect_event", on_change=remember_controls)
        st.caption(f"Selected request: {request_label(event_id)}. Inspect its original evidence and pricing agreement below.")
        event_rows = [row for row in rows if row["event_id"] == event_id]
        evidence = data["event_evidence"][event_id]
        with st.container(border=True):
            st.markdown(f"#### {request_label(event_id)}")
            for row in event_rows:
                st.markdown(f"**{TYPE_LABELS.get(row['exception_type'], row['exception_type'])}**")
                st.write(STATE_LABELS.get(row['snapshot_status'], row['snapshot_status']))
            with st.expander("Original identifiers and technical exception evidence"):
                st.write("Original request ID")
                st.code(event_id, language="text")
                st.write("Original customer ID")
                st.code(event_rows[0]["customer_id"], language="text")
                for row in event_rows:
                    st.write(row.get("evidence") or "Detailed reason is not available in this compact snapshot.")
                    st.write(f"Expected: {row.get('expected_value', 'Not available')}  \nRecorded: {row.get('observed_value', 'Not available')}")
            first, second = st.columns(2)
            with first:
                st.markdown("**Authoritative source & applicable contract**")
                if evidence.get("source"):
                    source = evidence["source"]
                    contract = evidence.get("contract") or {}
                    st.write(f"{customer_label(source['customer_id'])} · {PRODUCT_LABELS.get(source['api_product'], source['api_product'])}")
                    st.write(f"{source['usage_units']} usage units · {source['request_status']} / {source.get('request_kind', 'Not available')}")
                    st.caption(f"Event time: {timestamp_label(source['event_timestamp'])}")
                    st.write(f"Contract **{contract.get('contract_version', 'Not available')}** · {money_text(contract.get('unit_price_usd'))} per unit")
                    if contract.get("effective_start") and contract.get("effective_end"):
                        st.caption(f"Valid from {timestamp_label(contract['effective_start'])} to {timestamp_label(contract['effective_end'])}, exclusive end.")
                else:
                    st.warning("No authoritative source exists. This record requires diagnostic review and is not synthesized into billing.")
            with second:
                st.markdown("**Metering visible at this observation**")
                meters = visible_metering(evidence, snapshot["observed_at"])
                if meters:
                    headings = {"metering_id": "Metering record reference", "usage_units": "Usage units", "contract_version": "Contract version",
                                "unit_price_usd": "Price per unit", "charge_usd": "Usage charge", "available_at": "Recorded at UTC"}
                    with st.expander("Recorded usage details"):
                        st.dataframe([{headings[key]: (format_money(value) if key.endswith("_usd") else value)
                                       for key, value in meter.items() if key in headings}
                                      for meter in meters], hide_index=True, width="stretch")
                else:
                    st.write("No visible metering occurrence at this snapshot.")
                if evidence.get("expected_by"):
                    st.caption(f"Declared delivery deadline: {timestamp_label(evidence['expected_by'])}")
                action = next((row for row in data["actions"] if row["event_id"] == event_id), None)
                if action:
                    st.write(f"Follow-up proposed correction: **{money_text(action['corrected_charge_usd'])}**; adjustment **{money_text(action['recovery_adjustment_usd'], signed=True)}**.")
                elif any(row["snapshot_status"] == "pending" for row in event_rows):
                    st.write("Pending records receive no proposed adjustment. Recovery waits for the follow-up observation.")

if detail_view == "Recovery & Audit":
    st.markdown("### Correct the derived ledger. Keep the evidence.")
    st.caption("Recovery uses the saved follow-up snapshot, regardless of the sidebar observation. Customer/product filters apply below.")
    verified = summary["verification"]
    st.success(f"Verified: {verified['event_differences']} event differences and {verified['aggregate_differences']} aggregate differences between independent full rebuilding and targeted recovery.")
    follow_confirmed = [row for row in scoped_exceptions if row["snapshot_name"] == "followup" and row["snapshot_status"] == "unresolved"]
    metric_grid([
        ("Before recovery", f"{len(follow_confirmed):,}", "Confirmed billing differences in the later snapshot for this selection."),
        ("After recovery", str(verified["corrected_unresolved_exceptions"]), "Global verification of corrected billing records."),
        ("Stable audit actions", f"{len(actions):,}", "One proposed, idempotent action per affected event."),
        ("Corrected usage charges", format_money(sum_money(groups, "targeted_charge_usd")), "Illustrative usage charges, not invoices or recognized revenue.")])
    if verified["unresolved_diagnostic_events"] or verified["pending_events"]:
        st.warning("Pending or quarantined diagnostics remain outside finalized billing; review them before treating all financial differences as resolved.")
    st.markdown("#### Full rebuild and targeted recovery agree")
    restore_control("group_granularity", "Customer")
    granularity = st.radio("Compare results by", ["Customer", "Product", "Customer / product"], horizontal=True, key="group_granularity", on_change=remember_controls)
    keys = {"Customer": ("customer_id",), "Product": ("api_product",), "Customer / product": ("customer_id", "api_product")}[granularity]
    grouped = {}
    for row in groups:
        key = tuple(row[field] for field in keys)
        target = grouped.setdefault(key, {"Full records": 0, "Targeted records": 0, "Full units": 0, "Targeted units": 0,
                                          "Full charges": Decimal(0), "Targeted charges": Decimal(0)})
        for label, field in (("Full records", "full_billable_events"), ("Targeted records", "targeted_billable_events"),
                             ("Full units", "full_usage_units"), ("Targeted units", "targeted_usage_units")):
            target[label] += row[field]
        target["Full charges"] += money(row["full_charge_usd"])
        target["Targeted charges"] += money(row["targeted_charge_usd"])
    validation_rows = []
    for key, row in grouped.items():
        validation_rows.append({granularity: " · ".join(customer_label(value) if field == "customer_id" else PRODUCT_LABELS.get(value, value) for field, value in zip(keys, key)),
                                **{name: format_money(value) if isinstance(value, Decimal) else f"{value:,}" if isinstance(value, int) else value for name, value in row.items()},
                                "Validation": "Exact match" if (row["Full records"], row["Full units"], row["Full charges"]) ==
                                (row["Targeted records"], row["Targeted units"], row["Targeted charges"]) else "Difference"})
    st.dataframe(validation_rows, hide_index=True, width="stretch")
    st.markdown("#### Inspect the proposed adjustment trail")
    st.caption("Raw records and historical exceptions remain unchanged. These are simulated corrections to a new ledger, not actual customer charges or refunds.")
    if actions:
        st.dataframe([{"Request": request_label(row["event_id"]), "Billing issue": issue_label(row["anomaly_types"]), "Recorded charge": format_money(row["observed_charge_usd"]),
                       "Corrected charge": format_money(row["corrected_charge_usd"]), "Signed adjustment": format_money(row["recovery_adjustment_usd"], signed=True),
                       "Contract version": row.get("corrected_contract_version", "Not available")} for row in actions],
                     hide_index=True, width="stretch", height=300)
        action_ids = [row["event_id"] for row in actions]
        restore_control("inspect_action", action_ids[0])
        if st.session_state.get("inspect_action") not in action_ids:
            st.session_state.pop("inspect_action", None)
        audit_id = st.selectbox("Inspect a correction", action_ids, format_func=request_label, key="inspect_action", on_change=remember_controls)
        st.caption(f"Selected correction: {request_label(audit_id)}. Expand the evidence to trace the original identifiers and complete recovery reference.")
        action = next(row for row in actions if row["event_id"] == audit_id)
        with st.expander("Recovery action reference and technical evidence"):
            st.write("Original request ID")
            st.code(audit_id, language="text")
            st.write("Recovery action reference")
            st.code(action["action_key"], language="text")
            st.write("Original customer ID")
            st.code(action["customer_id"], language="text")
            st.write(action.get("reason", "Detailed action reason is not available."))
            st.json({key: action.get(key, "Not available") for key in ("action_key", "run_id", "recovery_version", "original_status",
                "original_occurrence_ids", "retained_occurrence_id", "corrected_contract_version", "corrected_unit_price_usd",
                "corrected_usage_units", "action_status", "processing_timestamp", "timestamp_semantics")})
    else:
        st.info("No recovery actions match the current customer/product selection.")

if detail_view == "Performance & Tradeoffs":
    st.markdown("### A faster repair step is not a faster complete workflow")
    st.caption("Measured on the complete synthetic dataset. Customer/product filters do not rerun or resize these measurements.")
    st.caption("Saved local benchmark measurements, not hosted-app timings or customer-cost savings.")
    st.info(benchmark_sentence())
    for column, (scope, title) in zip(st.columns(2, gap="large"), (("repair_only", "Repair operation only"), ("end_to_end", "Detection through ledger"))):
        with column, st.container(border=True):
            st.markdown(f"#### {title}")
            st.caption("These bars compare saved local median processing times; shorter means less elapsed time for this scope.")
            measurements = [row for row in data["benchmarks"]["summary"] if row["scope"] == scope]
            chart_rows = [{"Strategy": "Full rebuild" if row["approach"] == "full" else "Targeted recovery", "Seconds": row["median_seconds"]} for row in measurements]
            chart = alt.Chart(pd.DataFrame(chart_rows)).mark_bar(cornerRadiusEnd=5).encode(
                x=alt.X("Seconds:Q", title="Median elapsed seconds"), y=alt.Y("Strategy:N", title=None, sort=None),
                color=alt.Color("Strategy:N", scale=alt.Scale(domain=["Full rebuild", "Targeted recovery"], range=["#9db8b0", "#0f7f5f"]), legend=None),
                tooltip=["Strategy", alt.Tooltip("Seconds:Q", format=".6f")]).properties(height=150)
            st.altair_chart(chart, width="stretch")
            st.table([{"Strategy": row["Strategy"], "Median seconds": f"{row['Seconds']:.6f}"} for row in chart_rows])
    repair_rows = {row["approach"]: row for row in data["benchmarks"]["summary"] if row["scope"] == "repair_only"}
    metric_grid([
        ("Full records repriced", f"{repair_rows['full']['records_recomputed']:,}", "Logical records recomputed in the measured full rebuild."),
        ("Targeted records repriced", f"{repair_rows['targeted']['records_recomputed']:,}", "Affected source IDs, not measured CPU or I/O savings.")])
    st.warning("Detection, joins, and observed-ledger setup still scan substantial input. This local experiment establishes no production-scale, distributed, CPU, or monetary cost savings.")
    parameters = data["benchmarks"]["parameters"]
    with st.expander("How the timing was measured"):
        st.write(f"{parameters['measured_iterations_per_path']} timed iterations per strategy/scope, {parameters['warmups_per_path']} warm-up, {parameters['threads']} DuckDB thread(s), warm caches, and alternating execution order.")
        st.write("Repair-only includes price computation and ledger writes/merging; detection and initial copy setup are excluded. Detection-through-ledger includes fresh detection and full replacement or targeted setup/merge.")
        st.write("Both scopes exclude copying input files, audit creation, exports, and independent correctness verification. They are not the entire CLI wall time.")
        st.caption(f"Python {parameters.get('python_version', 'not recorded')} · DuckDB {parameters.get('duckdb_version', 'not recorded')} · {parameters.get('platform', 'platform not recorded')}")
        measured_label = timestamp_label(parameters["measured_at_utc"]) if parameters.get("measured_at_utc") else "time not recorded"
        st.caption(f"Measured: {measured_label}. Durations depend on hardware, caches, workload, and thread count.")
        st.dataframe([{"Scope": "Repair only" if row["scope"] == "repair_only" else "Detection through ledger",
                       "Approach": "Full rebuild" if row["approach"] == "full" else "Targeted recovery",
                       "Run": row["iteration"], "Elapsed seconds": row["elapsed_seconds"]} for row in data["benchmarks"]["trials"]], hide_index=True, width="stretch")

if detail_view == "Methodology":
    st.markdown("### Engineering principles behind the demo")
    st.write(DISCLOSURE)
    for title, explanation in (
        ("Eligibility before reconciliation", "Only successful production requests are billable. Evaluation, health-check, failed, and rate-limited traffic stays in source evidence with zero expected charge."),
        ("Late is not missing", "Absence before a declared delivery deadline is pending. Absence at or after it is missing. Correct late arrivals reconcile normally at follow-up."),
        ("Prices follow event time", "A customer/product contract is selected using event time, inclusive start and exclusive end. Charge equals eligible usage units times the effective unit price."),
        ("Repeat recovery safely", "Confirmed IDs receive deterministic action keys. Replaying recovery skips applied actions. Raw metering and historical exception reports remain intact."),
        ("Use precise signed amounts", "Observed minus expected is negative for undercharge and positive for overcharge. Adjustment is corrected minus observed. Duplicates assume extras would otherwise be billed. Money uses six-place decimals."),
        ("Finance scope stays explicit", "Illustrative usage charges and proposed adjustments are not actual invoices, recognized revenue, ARR, or MRR. Subscription and accounting inputs would be needed."),
        ("A portable, read-only snapshot", "The app loads verified synthetic JSON. It does not open databases or run generators, recovery, benchmarks, or external APIs. Refreshing the snapshot is an explicit local pipeline step."),
        ("Possible production-scale extensions", "A future system could use durable ingestion, incremental watermarks, late-data policies, idempotent sinks, versioned contracts, and independent ledger controls. These are hypothetical, not implemented or proven at scale.")):
        with st.expander(title):
            st.write(explanation)
    st.caption("The dataset is generated; benchmark durations are actual local measurements. Real API integration is a possible extension.")
    with st.expander("Snapshot provenance and checks"):
        st.json({"schema_version": data["manifest"]["schema_version"], "snapshot_version": data["manifest"]["snapshot_version"],
                 "provenance": data["manifest"]["provenance"], "verification": summary["verification"], "checks": summary["checks"]})
st.divider()
st.caption("Read-only exploration · Synthetic dataset · Simulated billing adjustments")

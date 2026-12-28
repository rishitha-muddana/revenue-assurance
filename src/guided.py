"""Native, read-only walkthrough over the verified dashboard snapshot."""

import streamlit as st

from src.demo import benchmark_comparisons, format_money
from src.presentation import customer_label, request_label

WELCOME_SUBTITLE = "Finding billing mistakes and testing smarter ways to fix them"
WELCOME_PARAGRAPHS = (
    "Imagine a business that charges customers whenever they use its API. Every billable request should be recorded once and charged at the correct price.",
    "But what happens when some requests go missing, others are counted twice, or the wrong price is applied?",
    "This project uses 100,000 simulated API requests to show how we can identify those mistakes, correct the affected billing records, and test whether fixing only what's wrong is more efficient than rebuilding everything.",
)
EXPLORE_LABELS = ("Find the billing mistakes", "See how they were corrected", "Discover the performance tradeoff")
STEP_TITLES = ("Understand the data", "Find the discrepancies", "Correct the affected records", "Compare processing efficiency", "Inspect the evidence")
STEP_EXPLANATIONS = (
    "We begin with 100,000 simulated API requests. Not every request should result in a charge. The first step is identifying which requests are billable and understanding how those requests should appear in the usage-tracking system.",
    "We compare the original API requests with the recorded usage and pricing information. This allows us to identify missing records, duplicate entries, and incorrect charges before they affect billing accuracy.",
    "After identifying the discrepancies, we correct the affected billing records while preserving the original data. We then verify that the corrected results match an independent full recalculation.",
    "We tested two ways of correcting billing mistakes: rebuilding the entire dataset or correcting only the affected records. The goal was to understand whether selective processing could reduce unnecessary work without compromising accuracy.",
    "Every correction should be explainable. This section shows how the original usage record, applicable pricing agreement, detected discrepancy, and correction are connected so the final result can be verified.",
)
EXPLORER_INTRO = "Want to dig deeper? View individual requests, investigate billing discrepancies, inspect correction history, and explore the complete results. This section is optional."
EXPLORER_BUTTON = "Explore the data and technical evidence"
DETAIL_EXPLANATIONS = {
    "Overview": "See which requests qualify for billing, where recorded charges differ, and whether corrections resolved those differences. Counts and amounts follow your selected customers, products, and snapshot.",
    "Discrepancy Explorer": "Investigate individual requests and compare their expected usage and price with the records actually received. Filter the evidence, inspect a request, or download the selected rows.",
    "Recovery & Audit": "Check that targeted corrections agree with a full recalculation, then follow a correction back to its original evidence. This view uses the later snapshot, after the late records arrived.",
    "Performance & Tradeoffs": "Compare the saved local timing measurements for full rebuilding and targeted correction. Notice the faster repair step and the slower complete measured workflow; these results cover the full dataset.",
    "Methodology": "Review the billing rules, delivery deadlines, repeat-safe corrections, and verification checks behind the results. Expand the sections for exact technical definitions and snapshot provenance.",
}
DETAIL_VIEWS = ("Overview", "Discrepancy Explorer", "Recovery & Audit", "Performance & Tradeoffs", "Methodology")
DISCLOSURE = "All customer records, API usage events, pricing contracts, and financial values are synthetic and created for demonstration purposes."
CONTROL_KEYS = ("detail_view", "customer_filter", "product_filter", "observation_snapshot", "exception_type",
                "exception_state", "event_search", "inspect_event", "group_granularity", "inspect_action")


def remember_controls():
    for key in CONTROL_KEYS:
        if key in st.session_state:
            st.session_state[f"saved_{key}"] = st.session_state[key]


def restore_control(key, default):
    if key not in st.session_state:
        st.session_state[key] = st.session_state.get(f"saved_{key}", default)


def navigate(screen, step=None, view=None, event=None):
    remember_controls()
    st.session_state["screen"] = screen
    if step is not None:
        st.session_state["walkthrough_step"] = max(0, min(4, step))
    if view is not None:
        st.session_state["detail_view"] = view
        st.session_state["saved_detail_view"] = view
    if event is not None:
        for key, value in {"customer_filter": [], "product_filter": [], "observation_snapshot": "followup",
                           "exception_type": "all", "exception_state": "all", "event_search": event,
                           "inspect_event": event}.items():
            st.session_state[key] = value
            st.session_state[f"saved_{key}"] = value


def render_navigation(screen):
    if screen == "welcome":
        return
    left, _ = st.columns([1, 2])
    with left:
        st.button("Back to Welcome", key="welcome", on_click=navigate, args=("welcome",), width="stretch")
        if screen == "details":
            st.button("Return to Walkthrough", key="resume_walkthrough", on_click=navigate, args=("walkthrough",), width="stretch")


def explorer_action(key, primary=False, view=None):
    st.write(EXPLORER_INTRO)
    st.button(EXPLORER_BUTTON, key=key, type="primary" if primary else "secondary", width="stretch",
              on_click=navigate, kwargs={"screen": "details", "view": view})


def render_welcome():
    st.subheader(WELCOME_SUBTITLE)
    for paragraph in WELCOME_PARAGRAPHS:
        st.write(paragraph)
    st.markdown("### What you'll explore")
    for column, label in zip(st.columns(3), EXPLORE_LABELS):
        with column, st.container(border=True):
            st.write(label)
    st.button("Start guided walkthrough", key="start_walkthrough", type="primary", on_click=navigate, args=("walkthrough",))
    st.caption("3 to 5 minutes")
    explorer_action("explore_details")


def metrics(items):
    # Two cards per row keep six-place currency readable on smaller screens.
    for start in range(0, len(items), 2):
        for column, (label, value, help_text) in zip(st.columns(min(2, len(items) - start)), items[start:start + 2]):
            with column, st.container(border=True):
                st.metric(label, value, help=help_text)


def render_walkthrough(data):
    step = st.session_state["walkthrough_step"]
    summary = data["summary"]
    render_navigation("walkthrough")
    st.caption(f"Step {step + 1} of 5")
    st.progress((step + 1) / 5)
    st.header(STEP_TITLES[step])
    st.write(STEP_EXPLANATIONS[step])
    if step == 0:
        population = summary["population"]
        for label, definition in (
            ("Billable event", "An API request that qualifies for a charge based on the customer's pricing agreement."),
            ("Metered event", "A usage record captured by the billing system to track how much the customer should be charged."),
            ("Reconciliation", "Checking that each billable request has the correct corresponding usage record and price."),
        ):
            st.markdown(f"**{label}:** {definition}")
        with st.container(border=True):
            st.markdown("**Illustrative example: matching totals can hide mistakes**")
            st.caption("Five fictional requests, separate from the verified dataset below. This example contains no invoices or final financial charges.")
            st.write("A customer makes five API requests. Four are chargeable searches and one is a free health check. The metering system should record each of the four chargeable requests once.")
            st.write("However, one request has no metering record and another request has two. Both systems appear to have four billable records in total, but the individual requests do not match.")
            st.table([
                {"Request": "A", "Usage": "Chargeable search", "Expected records": 1, "Recorded records": 1, "Finding": "Matches"},
                {"Request": "B", "Usage": "Chargeable search", "Expected records": 1, "Recorded records": 0, "Finding": "Missing billing record"},
                {"Request": "C", "Usage": "Chargeable search", "Expected records": 1, "Recorded records": 2, "Finding": "Double-counted request"},
                {"Request": "D", "Usage": "Chargeable search", "Expected records": 1, "Recorded records": 1, "Finding": "Matches"},
                {"Request": "E", "Usage": "Free health check", "Expected records": 0, "Recorded records": 0, "Finding": "Legitimately nonbillable"},
            ])
            st.caption("Four chargeable requests. Four expected usage records. Four recorded usage records. Two requests still disagree.")
        st.info("Matching totals do not always mean accurate billing. Reconciliation checks that the correct requests were recorded, not just that the totals agree.")
        st.caption("An event represents usage, not an invoice or a final financial charge. Pricing determines the amount associated with that usage.")
        st.subheader("The verified synthetic dataset")
        metrics([
            ("Source events", f"{population['source_events']:,}", "Every simulated API request."),
            ("Billable events", f"{population['billable_events']:,}", "Successful production requests eligible for a usage charge."),
            ("Legitimate nonbillable events", f"{population['nonbillable_events']:,}", "Evaluations, health checks, errors, and rate-limited requests."),
        ])
        st.info("Nonbillable requests are intentional exclusions. Counting them as missing billing records would create false errors.")
    elif step == 1:
        follow = summary["snapshots"]["followup"]
        st.markdown("- **Missing billing record:** a billable request has no usage record after the delivery deadline.\n- **Double-counted request:** the same request was recorded more than once.\n- **Wrong price applied:** the recorded charge does not match the pricing agreement active at the time.")
        metrics([
            ("Confirmed billing mistakes", f"{follow['exception_rows']:,}", "The later snapshot's confirmed exception rows."),
            ("Missing billing records", f"{follow['missing_count']:,}", "Eligible requests with no record after the delivery deadline."),
            ("Extra usage records", f"{follow['duplicate_occurrences']:,}", "Additional occurrences beyond the one expected record."),
            ("Wrong price applied", f"{follow['pricing_exceptions']:,}", "Recorded charges disagree with the applicable contract."),
        ])
        late = summary["snapshots"]["initial"]["pending_late_count"]
        st.info(f"{late:,} late events were initially awaiting usage records. Their delivery deadlines had not passed. They arrived before those deadlines and cleared in the later snapshot. They are separate from the {follow['exception_rows']:,} confirmed mistakes and receive no correction.")
        example = next(row for row in data["exceptions"] if row["snapshot_name"] == "followup" and row["exception_type"] == "missing")
        with st.container(border=True):
            st.markdown("**Example: a missing billing record**")
            st.write(f"{request_label(example['event_id'])} from {customer_label(example['customer_id'])} should have one metering record. The later snapshot has none.")
            st.write(f"Expected illustrative charge: {format_money(example['expected_charge_usd'])}. Recorded charge: {format_money(example['observed_charge_usd'])}. Billing difference: {format_money(example['estimated_charge_difference_usd'], signed=True)}.")
        with st.expander("Inspect this example's evidence"):
            st.caption("The explorer opens this request at the later snapshot. Original identifiers are available in technical details and the CSV.")
            st.button("Inspect this request", key="inspect_example", on_click=navigate,
                      kwargs={"screen": "details", "view": "Discrepancy Explorer", "event": example["event_id"]})
    elif step == 2:
        totals = summary["recovery_totals"]
        st.caption("These are saved simulated corrections to billing records. The app does not apply new corrections or alter original usage evidence.")
        metrics([
            ("Stable audit actions", f"{totals['recovery_actions']:,}", "One deterministic action per affected request."),
            ("Confirmed exceptions after recovery", str(summary['verification']['corrected_unresolved_exceptions']), "Verified against the corrected records."),
            ("Initial billing difference", format_money(summary['snapshots']['initial']['net_charge_difference_usd'], signed=True), "Recorded minus expected for confirmed exceptions, excluding pending late amounts."),
            ("Total signed adjustment", format_money(totals['recovery_adjustment_usd'], signed=True), "Corrected minus recorded; it offsets the confirmed billing difference."),
        ])
        st.info("If the same correction runs more than once, the system recognizes it and prevents duplicate adjustments.")
        with st.expander("What repeat-safe (idempotent) corrections mean"):
            st.write("Idempotent means applying the same correction again does not create an additional correction. Stable action references record which corrections have already been applied, so repeated runs skip them.")
        st.write(f"Targeted recovery and a full rebuild agree exactly: {totals['corrected_billable_events']:,} records, {totals['corrected_billable_units']:,} units, and {format_money(totals['corrected_charge_usd'])} in illustrative usage charges.")
        st.caption("These amounts are synthetic usage charges and simulated adjustments, not actual invoices or recognized revenue. No billing system is changed by this app.")
    elif step == 3:
        comparisons = benchmark_comparisons(data["benchmarks"]["summary"])
        st.caption("Saved local benchmark measurements, not hosted-app timings. Medians of five timed runs per strategy and scope, with one warm-up and one processing thread.")
        for column, (scope, title) in zip(st.columns(2), (("repair_only", "Repair only"), ("end_to_end", "Detection through ledger"))):
            result = comparisons[scope]
            with column, st.container(border=True):
                st.subheader(title)
                st.table([
                    {"Approach": "Full rebuild", "Median time": f"{result['full_seconds']:.6f} seconds"},
                    {"Approach": "Targeted recovery", "Median time": f"{result['targeted_seconds']:.6f} seconds"},
                ])
                if scope == "repair_only":
                    st.write(f"About **{result['full_over_targeted']:.1f} times faster** for targeted repair alone.")
                else:
                    st.write(f"About **{result['targeted_change_pct']:.1f}% slower** for the complete measured targeted path.")
        st.subheader("What did we learn?")
        st.write("Targeted recovery was significantly faster at correcting the affected records without rebuilding the entire dataset. However, identifying discrepancies, locating the affected records, and preparing those corrections introduces additional processing overhead.")
        st.write("In our experiment, that overhead made the complete targeted workflow approximately 2.9% slower, despite the repair operation itself being 9.6 times faster.")
        st.info("**The key takeaway:** Targeted recovery reduces unnecessary reprocessing, but its overall efficiency depends on dataset size, discrepancy rate, and the cost of identifying and correcting errors.")
        st.caption("These local benchmark results do not establish production-scale performance, infrastructure cost savings, or customer-cost savings.")
    else:
        st.write("An audit trail is the recorded history of a correction: what was originally received, which pricing agreement applied, what was wrong, and how the record was corrected.")
        action = data["actions"][0]
        with st.container(border=True):
            st.markdown("**Example: tracing one saved correction**")
            st.write(f"For {request_label(action['event_id'])} from {customer_label(action['customer_id'])}, the recorded charge was {format_money(action['observed_charge_usd'])}. The corrected charge is {format_money(action['corrected_charge_usd'])}, with a signed adjustment of {format_money(action['recovery_adjustment_usd'], signed=True)}. The audit trail connects these values to the original request and its pricing agreement.")
            with st.expander("Original references for this correction"):
                st.write("Original request ID")
                st.code(action["event_id"], language="text")
                st.write("Recovery action reference")
                st.code(action["action_key"], language="text")
        st.caption(DISCLOSURE)
        for title, explanation in (
            ("Pricing agreements and waiting for records", "Each request is charged using the pricing agreement that was active when the request occurred. A usage record still within its delivery deadline is awaiting delivery, rather than a confirmed missing record."),
            ("Exact contract and delivery rules", "Contract validity includes its start time and excludes its end time. A record is pending before its declared delivery deadline; absence at or after that deadline is missing."),
            ("Correction and verification rules", "If the same correction runs more than once, the system recognizes it and prevents duplicate adjustments. Verification compares corrected records with a separate source-and-contract rebuild at request, customer, product, and customer/product levels."),
        ):
            with st.expander(title):
                st.write(explanation)
        explorer_action("step_details", primary=True, view="Discrepancy Explorer")
        st.caption("Filter requests, inspect contract and metering evidence, and download the filtered CSV. The five detail views also include recovery, benchmarks, and methodology.")
        st.divider()
        st.subheader("Engineering Takeaways")
        st.write("This experiment demonstrated how API usage reconciliation can identify missing records, duplicate metering events, and pricing discrepancies while preserving data integrity and auditability.")
        st.write("Across 100,000 simulated API requests, the pipeline identified and corrected 275 discrepancies using idempotent recovery, with results independently verified against a full rebuild.")
        st.write("Targeted recovery reduced the number of records requiring recalculation, but the additional detection and preparation overhead made the complete workflow slightly slower at this scale.")
        st.info("**The key takeaway:** Reliable data pipelines require more than accurate reconciliation. They also require traceability, repeatable recovery, and an understanding of the tradeoffs between processing efficiency and computational overhead.")
    st.divider()
    back, next_button = st.columns(2)
    back.button("Previous Step", key="back_step", disabled=step == 0, on_click=navigate, args=("walkthrough", step - 1), width="stretch")
    next_button.button("Next Step", key="next_step", disabled=step == 4, type="primary" if step < 4 else "secondary",
                       on_click=navigate, args=("walkthrough", step + 1), width="stretch")
    if step < 4:
        explorer_action("walkthrough_details")

"""Display aliases and CSV formatting; original snapshot records remain intact."""

import csv
from collections import Counter
import io
import re

ISSUE_LABELS = {
    "missing": "Missing billing record",
    "duplicate": "Double-counted request",
    "incorrect_price": "Wrong price applied",
    "pending_late": "Awaiting usage record",
    "orphan": "No matching API request",
    "nonbillable_metered": "Nonbillable usage charged",
    "metering_mismatch": "Usage details mismatch",
}
STATE_LABELS = {"unresolved": "Confirmed", "pending": "Awaiting usage record"}
ISSUE_DESCRIPTIONS = {
    "missing": "A billable request has no corresponding usage record after its delivery deadline.",
    "duplicate": "The same request has extra usage records beyond the one expected record.",
    "incorrect_price": "The recorded charge does not match the pricing agreement active when the request occurred.",
    "pending_late": "The usage record has not arrived, but its delivery deadline has not passed. It is not a confirmed missing record.",
    "orphan": "A usage record has no corresponding original API request and needs diagnostic review.",
    "nonbillable_metered": "A request excluded from billing has a recorded usage charge.",
    "metering_mismatch": "Recorded customer, product, or usage details differ from the original request.",
}


def issue_options(rows):
    counts = Counter(row["exception_type"] for row in rows)
    present = [kind for kind in ISSUE_LABELS if counts[kind]]
    absent = [kind for kind in ISSUE_LABELS if not counts[kind]]
    return ["all", *present, *absent], counts


def issue_option_label(kind, counts):
    if kind == "all":
        return "All billing issues"
    return ISSUE_LABELS[kind] + (" (0)" if not counts[kind] else "")


def customer_label(value):
    match = re.fullmatch(r"synthetic_customer_(\d+)", str(value))
    return f"Customer {match[1]}" if match else str(value)


def request_label(value):
    match = re.fullmatch(r"evt_(\d{9})", str(value))
    return f"Request #{int(match[1]):,}" if match else str(value)


def matches_request(event_id, query):
    normalize = lambda value: "".join(str(value).casefold().replace(",", "").split())
    query = normalize(query)
    return not query or query in normalize(event_id) or query in normalize(request_label(event_id))


def issue_label(value):
    return ", ".join(ISSUE_LABELS.get(kind.strip(), kind.strip()) for kind in value.split(","))


def csv_bytes(rows):
    if not rows:
        return b""
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")

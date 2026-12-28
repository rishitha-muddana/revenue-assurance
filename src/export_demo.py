"""Deterministic compact export from verified Phase 2/3 outputs, without mutation."""

import argparse
from datetime import datetime
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path

import duckdb

from src.demo import DEMO_DIR, SCHEMA_VERSION, validate_demo
from src.reconcile import DEFAULT_SCENARIO_DB
from src.recover import DEFAULT_RECOVERY_DB
from src.reconciliation import FOLLOWUP, INITIAL, reconcile_connection, rows_as_dicts
from src.recovery import LEDGER_SELECTION, pricing_computation
from src.scenarios import file_signature


def _json_value(value):
    if isinstance(value, Decimal):
        return format(value, ".6f")
    if isinstance(value, datetime):
        return value.isoformat(timespec="microseconds")
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def _differences(conn, left, right):
    return conn.execute(f"""
        SELECT COUNT(*) FROM (({left} EXCEPT ALL {right}) UNION ALL ({right} EXCEPT ALL {left}))
    """).fetchone()[0]


def export_demo(
    scenario_path: Path = DEFAULT_SCENARIO_DB,
    recovery_path: Path = DEFAULT_RECOVERY_DB,
    output_dir: Path = DEMO_DIR,
) -> Path:
    scenario_path, recovery_path, output_dir = (Path(path).resolve() for path in
                                               (scenario_path, recovery_path, output_dir))
    if not scenario_path.is_file() or not recovery_path.is_file():
        raise FileNotFoundError("Run the reconciliation and recovery pipeline before exporting the demo.")
    signatures = {path: file_signature(path) for path in (scenario_path, recovery_path)}
    with duckdb.connect(str(recovery_path), read_only=True, config={"threads": 1}) as conn:
        context = rows_as_dicts(conn, "SELECT * FROM recovery_context")[0]
        if context["scenario_sha256"] != signatures[scenario_path]:
            raise ValueError("Recovery does not match the supplied Phase 2 evidence")
        escaped = str(scenario_path).replace("'", "''")
        conn.execute(f"ATTACH '{escaped}' AS phase2 (READ_ONLY)")
        for table in ("source_usage", "pricing_contracts", "faulty_metering", "delivery_expectations",
                      "reconciliation_exceptions", "reconciliation_snapshots"):
            if _differences(conn, f"SELECT * FROM {table}", f"SELECT * FROM phase2.{table}"):
                raise ValueError(f"Recovery copy differs from Phase 2 evidence: {table}")
        pristine = reconcile_connection(conn, FOLLOWUP, "metering_usage")
        if pristine.exceptions:
            raise ValueError("Pristine metering has exceptions")
        for snapshot in (INITIAL, FOLLOWUP):
            detected = reconcile_connection(conn, snapshot)
            saved = f"SELECT * FROM reconciliation_exceptions WHERE snapshot_name = '{snapshot.name}'"
            if _differences(conn, "SELECT * FROM recon_exceptions", saved):
                raise ValueError("Saved reconciliation evidence does not match fresh detection")
            saved_totals = rows_as_dicts(conn, "SELECT * FROM reconciliation_snapshots WHERE snapshot_name = ?", [snapshot.name])[0]
            for key, value in detected.totals.items():
                if saved_totals.get(key) != value:
                    raise ValueError(f"Saved snapshot totals differ: {snapshot.name}/{key}")
        pricing_computation(conn, FOLLOWUP, "export_authoritative")
        if _differences(conn, f"SELECT {LEDGER_SELECTION} FROM export_authoritative",
                        f"SELECT {LEDGER_SELECTION} FROM full_reference_ledger"):
            raise ValueError("Full rebuild no longer matches authoritative source/contract prices")
        if _differences(conn, f"SELECT {LEDGER_SELECTION} FROM finalized_reference_ledger",
                        f"SELECT {LEDGER_SELECTION} FROM targeted_billing_ledger"):
            raise ValueError("Targeted and full rebuild billing results differ")
        corrected = reconcile_connection(conn, FOLLOWUP, "corrected_metering")
        if any(row["snapshot_status"] != "pending" for row in corrected.exceptions):
            raise ValueError("Corrected derived ledger still has unresolved exceptions")
        if conn.execute("SELECT status FROM recovery_benchmark_status").fetchone()[0] != "measured":
            raise ValueError("A measured benchmark is required; run the complete recovery command")
        # Validate audit amounts against raw visible records, not just stored totals.
        if conn.execute("""
            WITH observed AS (
                SELECT source_event_id AS event_id, SUM(charge_usd)::DECIMAL(18,6) AS charge
                FROM original_observed_ledger GROUP BY source_event_id
            )
            SELECT COUNT(*) FROM recovery_actions a
            LEFT JOIN observed o ON a.event_id = o.event_id
            LEFT JOIN targeted_billing_ledger t ON a.event_id = t.event_id
            WHERE a.observed_charge_usd IS DISTINCT FROM COALESCE(o.charge, 0)
               OR a.corrected_charge_usd IS DISTINCT FROM t.charge_usd
               OR a.recovery_adjustment_usd IS DISTINCT FROM t.charge_usd - COALESCE(o.charge, 0)
        """).fetchone()[0]:
            raise ValueError("Recovery action amounts do not match actual ledger evidence")
        population = rows_as_dicts(conn, """
            SELECT COUNT(*) AS source_events, COUNT(*) FILTER (WHERE billable) AS billable_events,
                   COUNT(*) FILTER (WHERE NOT billable) AS nonbillable_events,
                   COUNT(DISTINCT customer_id) AS customers,
                   (SELECT COUNT(*) FROM pricing_contracts) AS contracts,
                   MIN(event_timestamp) AS first_event_at, MAX(event_timestamp) AS last_event_at
            FROM source_usage
        """)[0]
        snapshots = {row["snapshot_name"]: row for row in rows_as_dicts(
            conn, "SELECT * FROM reconciliation_snapshots ORDER BY observed_at"
        )}
        verification = rows_as_dicts(conn, "SELECT * FROM recovery_verification")[0]
        groups = rows_as_dicts(conn, """
            WITH source AS (
                SELECT customer_id, api_product, COUNT(*) AS source_events,
                       COUNT(*) FILTER (WHERE billable) AS billable_events,
                       COUNT(*) FILTER (WHERE NOT billable) AS nonbillable_events
                FROM source_usage GROUP BY ALL
            ), full_group AS (
                SELECT customer_id, api_product, COUNT(*) AS full_billable_events,
                       SUM(usage_units)::BIGINT AS full_usage_units,
                       SUM(charge_usd)::DECIMAL(18,6) AS full_charge_usd
                FROM finalized_reference_ledger GROUP BY ALL
            ), target_group AS (
                SELECT customer_id, api_product, COUNT(*) AS targeted_billable_events,
                       SUM(usage_units)::BIGINT AS targeted_usage_units,
                       SUM(charge_usd)::DECIMAL(18,6) AS targeted_charge_usd
                FROM targeted_billing_ledger GROUP BY ALL
            )
            SELECT r.*, s.source_events, s.billable_events, s.nonbillable_events,
                   f.full_billable_events, f.full_usage_units, f.full_charge_usd,
                   t.targeted_billable_events, t.targeted_usage_units, t.targeted_charge_usd
            FROM recovery_customer_product_summary r
            JOIN source s USING (customer_id, api_product)
            JOIN full_group f USING (customer_id, api_product)
            JOIN target_group t USING (customer_id, api_product)
            ORDER BY customer_id, api_product
        """)
        exceptions = rows_as_dicts(conn, "SELECT * FROM reconciliation_exceptions ORDER BY snapshot_name, exception_type, event_id")
        actions = rows_as_dicts(conn, "SELECT * FROM recovery_actions ORDER BY event_id")
        conn.execute("CREATE TEMP TABLE export_event_ids AS SELECT DISTINCT event_id FROM reconciliation_exceptions")
        evidence = {}
        source_rows = rows_as_dicts(conn, """
            SELECT s.*, d.expected_by FROM source_usage s JOIN export_event_ids e USING (event_id)
            LEFT JOIN delivery_expectations d USING (event_id) ORDER BY event_id
        """)
        for row in source_rows:
            event_id = row["event_id"]
            deadline = row.pop("expected_by")
            evidence[event_id] = {"source": row, "expected_by": deadline, "metering": []}
        for row in rows_as_dicts(conn, """
            SELECT s.event_id, p.* FROM source_usage s JOIN export_event_ids e USING (event_id)
            JOIN pricing_contracts p ON s.customer_id = p.customer_id AND s.api_product = p.api_product
            AND s.event_timestamp >= p.effective_start AND s.event_timestamp < p.effective_end
            ORDER BY s.event_id
        """):
            event_id = row.pop("event_id")
            evidence[event_id]["contract"] = row
        for row in rows_as_dicts(conn, """
            SELECT m.* FROM faulty_metering m JOIN export_event_ids e ON m.source_event_id = e.event_id
            ORDER BY m.source_event_id, m.available_at, m.metering_id
        """):
            evidence.setdefault(row["source_event_id"], {"source": None, "metering": []})["metering"].append(row)
        for row in exceptions:
            evidence.setdefault(row["event_id"], {"source": None, "metering": []})
        parameters = rows_as_dicts(conn, "SELECT * FROM recovery_benchmark_parameters")[0]
        payloads = {
            "summary": {"population": population, "snapshots": snapshots,
                        "recovery_totals": rows_as_dicts(conn, "SELECT * FROM recovery_totals")[0],
                        "verification": verification,
                        "checks": {"pristine_exceptions": 0, "fresh_detection_matches_saved": True,
                                   "source_contract_oracle_matches": True, "raw_evidence_preserved": True}},
            "exceptions": exceptions, "actions": actions, "groups": groups,
            "event_evidence": evidence,
            "benchmarks": {"summary": rows_as_dicts(conn, "SELECT * FROM recovery_benchmark_summary ORDER BY scope, approach"),
                           "trials": rows_as_dicts(conn, "SELECT * FROM recovery_benchmark_trials ORDER BY scope, approach, iteration"),
                           "parameters": parameters},
        }
        scenario = rows_as_dicts(conn, "SELECT * FROM scenario_metadata")[0]
    if any(file_signature(path) != signature for path, signature in signatures.items()):
        raise ValueError("Input evidence changed during export; rerun")
    payloads = _json_value(payloads)
    validate_demo(payloads)
    manifest = {"schema_version": SCHEMA_VERSION, "synthetic": True,
                "snapshot_version": "synthetic_demo_v1", "producer": "python -m src.export_demo",
                "provenance": {"phase2_sha256": signatures[scenario_path], "phase3_sha256": signatures[recovery_path],
                               "baseline_sha256": scenario["baseline_sha256"],
                               "scenario_version": scenario["scenario_version"], "seed": scenario["seed"],
                               "recovery_version": context["recovery_version"]}, "files": {}}
    encoded = {}
    for name, payload in payloads.items():
        filename = f"{name}.json"
        content = (json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode()
        encoded[filename] = content
        manifest["files"][filename] = {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
    encoded["manifest.json"] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    output_dir.mkdir(parents=True, exist_ok=True)
    # Manifest replaced last. Readers fail closed if they observe a mid-refresh mix.
    for name, content in encoded.items():
        temporary = output_dir / (name + ".tmp")
        try:
            temporary.write_bytes(content)
            os.replace(temporary, output_dir / name)
        finally:
            temporary.unlink(missing_ok=True)
    return output_dir


def main():
    parser = argparse.ArgumentParser(description="Export a verified, synthetic, database-free dashboard snapshot.")
    parser.add_argument("--scenario-db", type=Path, default=DEFAULT_SCENARIO_DB)
    parser.add_argument("--recovery-db", type=Path, default=DEFAULT_RECOVERY_DB)
    parser.add_argument("--output-dir", type=Path, default=DEMO_DIR)
    args = parser.parse_args()
    try:
        output = export_demo(args.scenario_db, args.recovery_db, args.output_dir)
    except (OSError, ValueError, duckdb.Error) as error:
        parser.exit(1, f"Demo export could not complete: {error}\n")
    files = list(output.glob("*.json"))
    print(f"Verified synthetic snapshot: {len(files)} JSON files; {sum(p.stat().st_size for p in files):,} bytes")
    print(f"Output: {output}")


if __name__ == "__main__":
    main()

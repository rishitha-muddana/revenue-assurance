CREATE TEMP TABLE recon_summary_events AS
SELECT event_id, customer_id, api_product, billable,
       CASE WHEN NOT billable THEN 1 ELSE 0 END AS nonbillable_source_events,
       CASE WHEN billable THEN usage_units ELSE 0 END AS expected_billable_units,
       CASE WHEN billable AND occurrences > 0 THEN 1 ELSE 0 END AS unique_metered_events,
       CASE WHEN billable AND occurrences > 0 THEN primary_units ELSE 0 END AS unique_metered_units,
       occurrences AS metered_occurrences,
       GREATEST(occurrences - 1, 0) AS duplicate_occurrences,
       CASE WHEN billable AND occurrences = 0 AND expected_by <= $observed_at
            THEN 1 ELSE 0 END AS missing_count,
       CASE WHEN billable AND occurrences = 0 AND expected_by > $observed_at
            THEN 1 ELSE 0 END AS pending_late_count,
       CASE WHEN billable AND pricing_bad THEN 1 ELSE 0 END AS pricing_exceptions,
       0 AS orphan_count,
       CASE WHEN NOT billable AND occurrences > 0 THEN 1 ELSE 0 END AS nonbillable_metered_count,
       expected_charge_usd, observed_charge_usd,
       CASE WHEN billable AND occurrences = 0 AND expected_by > $observed_at
            THEN expected_charge_usd ELSE 0 END::DECIMAL(18,6) AS pending_charge_usd
FROM recon_ledger
UNION ALL
SELECT m.source_event_id, MIN(m.customer_id), MIN(m.api_product), FALSE,
       0, 0, 0, 0, COUNT(*), GREATEST(COUNT(*) - 1, 0), 0, 0, 0, 1, 0, 0,
       SUM(m.charge_usd)::DECIMAL(18,6), 0
FROM recon_ranked m LEFT JOIN source_usage s ON m.source_event_id = s.event_id
WHERE s.event_id IS NULL GROUP BY m.source_event_id

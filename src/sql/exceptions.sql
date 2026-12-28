-- Each monetary component is assigned once: missing base, bad primary price,
-- extra occurrence charges, or entirely unexpected metering.
CREATE TEMP TABLE recon_exceptions AS
WITH issues AS (
    SELECT event_id, customer_id, api_product,
           CASE WHEN expected_by > $observed_at THEN 'pending_late' ELSE 'missing' END
               AS exception_type,
           '1 eligible metering occurrence' AS expected_value,
           '0 visible occurrences' AS observed_value,
           CASE WHEN expected_by > $observed_at THEN 0 ELSE -expected_charge_usd END
               ::DECIMAL(18,6) AS estimated_charge_difference_usd,
           CASE WHEN expected_by > $observed_at THEN expected_charge_usd ELSE 0 END
               ::DECIMAL(18,6) AS pending_charge_usd,
           expected_charge_usd, observed_charge_usd, 0::BIGINT AS excess_occurrences,
           occurrence_ids,
           CASE WHEN expected_by > $observed_at
                THEN 'Delivery deadline is still open: ' || expected_by::VARCHAR
                ELSE 'Eligible source event has no visible meter; delivery deadline expired: '
                     || expected_by::VARCHAR END AS evidence,
           CASE WHEN expected_by > $observed_at THEN 'pending' ELSE 'unresolved' END
               AS snapshot_status
    FROM recon_ledger WHERE billable AND occurrences = 0
    UNION ALL
    SELECT event_id, customer_id, api_product, 'duplicate',
           CASE WHEN billable THEN '1 eligible metering occurrence'
                ELSE 'No repeated nonbillable source ID' END,
           occurrences::VARCHAR || ' visible occurrences',
           CASE WHEN billable THEN duplicate_charge_usd ELSE 0 END, 0,
           expected_charge_usd, observed_charge_usd,
           occurrences - 1, occurrence_ids,
           CASE WHEN billable
                THEN 'Extra occurrences share the source ID; difference assumes all extras would be billed.'
                ELSE 'Repeated nonbillable source ID; all charges belong to the nonbillable-metered issue.' END,
           'unresolved'
    FROM recon_ledger WHERE occurrences > 1
    UNION ALL
    SELECT event_id, customer_id, api_product, 'incorrect_price',
           TO_JSON(STRUCT_PACK(contract_version := expected_contract_version,
               unit_price_usd := expected_unit_price_usd, usage_units := usage_units,
               charge_usd := expected_charge_usd))::VARCHAR, wrong_prices,
           primary_charge_usd - expected_charge_usd, 0,
           expected_charge_usd, observed_charge_usd, 0, occurrence_ids,
           'Expected source-event-time contract [' || contract_start::VARCHAR || ', '
               || contract_end::VARCHAR || '); extra-occurrence charges are counted only as duplicates.',
           'unresolved'
    FROM recon_ledger WHERE billable AND occurrences > 0 AND pricing_bad
    UNION ALL
    SELECT event_id, customer_id, api_product, 'metering_mismatch',
           TO_JSON(STRUCT_PACK(customer_id := customer_id, api_product := api_product,
               event_timestamp := event_timestamp, usage_units := usage_units))::VARCHAR,
           wrong_metadata, 0, 0, expected_charge_usd, observed_charge_usd, 0,
           occurrence_ids,
           'Metering metadata differs from source provenance; monetary effects belong to pricing/duplicate issues.',
           'unresolved'
    FROM recon_ledger WHERE billable AND occurrences > 0 AND metadata_bad
    UNION ALL
    SELECT event_id, customer_id, api_product, 'nonbillable_metered',
           '0 metered charges for nonbillable traffic', occurrences::VARCHAR || ' visible occurrences',
           observed_charge_usd, 0, expected_charge_usd, observed_charge_usd, 0,
           occurrence_ids, 'Source is nonbillable: ' || request_status || '/' || request_kind,
           'unresolved'
    FROM recon_ledger WHERE NOT billable AND occurrences > 0
    UNION ALL
    SELECT m.source_event_id, MIN(m.customer_id), MIN(m.api_product), 'orphan',
           '0 occurrences without a source event', COUNT(*)::VARCHAR || ' visible occurrences',
           SUM(m.charge_usd)::DECIMAL(18,6), 0, 0, SUM(m.charge_usd)::DECIMAL(18,6),
           0, STRING_AGG(m.metering_id, ', ' ORDER BY m.occurrence_number),
           'No matching event exists anywhere in the source table; all observed charges are unexpected.',
           'unresolved'
    FROM recon_ranked m LEFT JOIN source_usage s ON m.source_event_id = s.event_id
    WHERE s.event_id IS NULL GROUP BY m.source_event_id
    UNION ALL
    SELECT m.source_event_id, MIN(m.customer_id), MIN(m.api_product), 'duplicate',
           'No repeated orphan source ID', COUNT(*)::VARCHAR || ' visible occurrences',
           0, 0, 0, SUM(m.charge_usd)::DECIMAL(18,6), COUNT(*) - 1,
           STRING_AGG(m.metering_id, ', ' ORDER BY m.occurrence_number),
           'Repeated orphan source ID; all charges belong to the orphan issue.', 'unresolved'
    FROM recon_ranked m LEFT JOIN source_usage s ON m.source_event_id = s.event_id
    WHERE s.event_id IS NULL GROUP BY m.source_event_id HAVING COUNT(*) > 1
)
SELECT $snapshot_name::VARCHAR AS snapshot_name, $observed_at::TIMESTAMP AS observed_at,
       $watermark::TIMESTAMP AS source_watermark, *,
       'observed minus expected; pending late amounts deferred'::VARCHAR AS difference_convention
FROM issues

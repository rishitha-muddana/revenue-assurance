CREATE TEMP TABLE recon_ranked AS
SELECT m.*, ROW_NUMBER() OVER (
           PARTITION BY m.source_event_id ORDER BY m.available_at, m.metering_id
       ) AS occurrence_number,
       COALESCE(s.billable AND (
           m.unit_price_usd IS DISTINCT FROM s.expected_unit_price_usd
           OR m.contract_version IS DISTINCT FROM s.expected_contract_version
           OR m.charge_usd IS DISTINCT FROM s.expected_charge_usd
       ), FALSE) AS pricing_bad,
       s.event_id IS NOT NULL AND (
           m.customer_id IS DISTINCT FROM s.customer_id
           OR m.api_product IS DISTINCT FROM s.api_product
           OR m.event_timestamp IS DISTINCT FROM s.event_timestamp
           OR m.usage_units IS DISTINCT FROM s.usage_units
       ) AS metadata_bad
FROM recon_visible m LEFT JOIN recon_expected s ON m.source_event_id = s.event_id;

CREATE TEMP TABLE recon_ledger AS
WITH meter AS (
    SELECT source_event_id, COUNT(*) AS occurrences,
           SUM(charge_usd)::DECIMAL(18,6) AS observed_charge_usd,
           SUM(CASE WHEN occurrence_number > 1 THEN charge_usd ELSE 0 END)
               ::DECIMAL(18,6) AS duplicate_charge_usd,
           MAX(CASE WHEN occurrence_number = 1 THEN charge_usd END) AS primary_charge_usd,
           MAX(CASE WHEN occurrence_number = 1 THEN usage_units END) AS primary_units,
           BOOL_OR(pricing_bad) AS pricing_bad, BOOL_OR(metadata_bad) AS metadata_bad,
           STRING_AGG(metering_id, ', ' ORDER BY occurrence_number) AS occurrence_ids,
           '[' || STRING_AGG(CASE WHEN pricing_bad THEN TO_JSON(STRUCT_PACK(
               metering_id := metering_id, contract_version := contract_version,
               unit_price_usd := unit_price_usd, charge_usd := charge_usd
           )) END, ', ' ORDER BY occurrence_number) || ']' AS wrong_prices,
           '[' || STRING_AGG(CASE WHEN metadata_bad THEN TO_JSON(STRUCT_PACK(
               metering_id := metering_id, customer_id := customer_id,
               api_product := api_product, event_timestamp := event_timestamp,
               usage_units := usage_units
           )) END, ', ' ORDER BY occurrence_number) || ']' AS wrong_metadata
    FROM recon_ranked GROUP BY source_event_id
)
SELECT s.*, COALESCE(d.expected_by, s.ingestion_timestamp + INTERVAL '15 minutes')
           AS expected_by,
       COALESCE(m.occurrences, 0) AS occurrences,
       COALESCE(m.observed_charge_usd, 0)::DECIMAL(18,6) AS observed_charge_usd,
       COALESCE(m.duplicate_charge_usd, 0)::DECIMAL(18,6) AS duplicate_charge_usd,
       COALESCE(m.primary_charge_usd, 0)::DECIMAL(18,6) AS primary_charge_usd,
       COALESCE(m.primary_units, 0) AS primary_units,
       COALESCE(m.pricing_bad, FALSE) AS pricing_bad,
       COALESCE(m.metadata_bad, FALSE) AS metadata_bad,
       m.occurrence_ids, m.wrong_prices, m.wrong_metadata
FROM recon_expected s
LEFT JOIN meter m ON s.event_id = m.source_event_id
LEFT JOIN recon_deliveries d ON s.event_id = d.event_id

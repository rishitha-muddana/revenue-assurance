-- Independent oracle: source and contracts only; no metering or observed charges.
WITH prices AS (
    SELECT s.event_id, s.customer_id, s.api_product, s.event_timestamp, s.usage_units,
           COUNT(p.contract_version) AS contract_matches,
           MAX(p.contract_version) AS contract_version,
           MAX(p.unit_price_usd) AS unit_price_usd
    FROM source_usage s
    LEFT JOIN pricing_contracts p
      ON s.customer_id = p.customer_id AND s.api_product = p.api_product
     AND s.event_timestamp >= p.effective_start AND s.event_timestamp < p.effective_end
    WHERE s.billable AND s.event_timestamp < $watermark
      AND s.ingestion_timestamp <= $observed_at
    GROUP BY ALL
)
SELECT 'bill_' || event_id AS billing_record_id, event_id, customer_id, api_product,
       event_timestamp, usage_units, contract_version, unit_price_usd,
       (usage_units * unit_price_usd)::DECIMAL(18,6) AS charge_usd, contract_matches
FROM prices

-- Only selected, confirmed source IDs are repriced. Never read observed money.
WITH selected AS (
    SELECT s.* FROM source_usage s JOIN {targets} t ON s.event_id = t.event_id
    WHERE s.billable AND s.event_timestamp < $watermark
      AND s.ingestion_timestamp <= $observed_at
), prices AS (
    SELECT s.event_id, s.customer_id, s.api_product, s.event_timestamp, s.usage_units,
           COUNT(p.contract_version) AS contract_matches,
           MAX(p.contract_version) AS contract_version,
           MAX(p.unit_price_usd) AS unit_price_usd
    FROM selected s LEFT JOIN pricing_contracts p
      ON p.customer_id = s.customer_id AND p.api_product = s.api_product
     AND p.effective_start <= s.event_timestamp AND s.event_timestamp < p.effective_end
    GROUP BY ALL
)
SELECT 'bill_' || event_id AS billing_record_id, event_id, customer_id, api_product,
       event_timestamp, usage_units, contract_version, unit_price_usd,
       (unit_price_usd * usage_units)::DECIMAL(18,6) AS charge_usd, contract_matches
FROM prices

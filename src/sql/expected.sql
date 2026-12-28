-- Source event time defines pricing and the exclusive source watermark.
-- Source ingestion must also be visible at the observation timestamp.
CREATE TEMP TABLE recon_expected AS
WITH matches AS (
    SELECT s.*, COUNT(p.contract_version) AS contract_matches,
           MAX(p.contract_version) AS expected_contract_version,
           MAX(p.unit_price_usd) AS expected_unit_price_usd,
           MAX(p.effective_start) AS contract_start,
           MAX(p.effective_end) AS contract_end
    FROM source_usage s
    LEFT JOIN pricing_contracts p
      ON s.customer_id = p.customer_id AND s.api_product = p.api_product
     AND s.event_timestamp >= p.effective_start AND s.event_timestamp < p.effective_end
    WHERE s.event_timestamp < $watermark AND s.ingestion_timestamp <= $observed_at
    GROUP BY ALL
)
SELECT *, CAST(CASE WHEN billable THEN usage_units * expected_unit_price_usd
                   ELSE 0 END AS DECIMAL(18,6)) AS expected_charge_usd
FROM matches

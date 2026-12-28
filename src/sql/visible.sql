-- A known source outside the watermark is out of scope, not an orphan.
CREATE TEMP TABLE recon_visible AS
SELECT m.*
FROM recon_input m LEFT JOIN source_usage s ON m.source_event_id = s.event_id
WHERE m.available_at <= $observed_at
  AND ((s.event_id IS NOT NULL AND s.event_timestamp < $watermark
        AND s.ingestion_timestamp <= $observed_at)
       OR (s.event_id IS NULL AND m.event_timestamp < $watermark))

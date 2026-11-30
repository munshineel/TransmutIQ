-- =============================================================================
-- Stage 3 Gold: discovery quality report and run summary.
-- discovery.extraction_log has one row per examined e-mail / ticket;
-- discovery.run_info holds run metadata, thresholds and pm4py model metrics
-- written by the pipeline. 'observed' timestamps are recorded by a system or are
-- the communication's own time; 'stated' ones come from the text; 'bounded' and
-- 'unknown' ones are not precise enough for mining.
-- =============================================================================

-- dataset: gold.process_discovery_quality
-- description: Discovery quality metrics: records examined, extraction outcomes, validation status counts, timestamp quality, confidence and log coverage.
-- grain: one row per metric
CREATE OR REPLACE TABLE gold.process_discovery_quality AS
WITH e AS (SELECT * FROM discovery.event_log),
x AS (SELECT * FROM discovery.extraction_log),
m(section, metric, value, description) AS (
    SELECT 'sources', 'source_records_examined', count(*), 'E-mails and support tickets examined by the extractor' FROM x
    UNION ALL SELECT 'sources', 'emails_processed', count(*), 'E-mails examined' FROM x WHERE source_type = 'email'
    UNION ALL SELECT 'sources', 'tickets_processed', count(*), 'Support tickets examined' FROM x WHERE source_type = 'support_ticket'
    UNION ALL SELECT 'sources', 'records_with_events', count(*), 'Records from which at least one event was extracted' FROM x WHERE status = 'extracted'
    UNION ALL SELECT 'sources', 'records_without_events', count(*), 'Records with no AP process event (kept, logged)' FROM x WHERE status = 'no_events'
    UNION ALL SELECT 'sources', 'records_failed', count(*), 'Records whose extraction failed (kept for the next run)' FROM x WHERE status = 'failed'
    UNION ALL SELECT 'sources', 'records_skipped', count(*), 'Records not attempted after the LLM circuit breaker opened (kept for the next run)' FROM x WHERE status = 'skipped'
    UNION ALL SELECT 'sources', 'records_from_cache', count(*), 'Records whose LLM result was reused from the extraction cache' FROM x WHERE from_cache
    UNION ALL SELECT 'events', 'original_process_events', count(*), 'Events recorded by operational systems (silver.process_events)' FROM e WHERE source_type = 'process_event'
    UNION ALL SELECT 'events', 'extracted_events', count(*), 'Events extracted from e-mails and tickets (all statuses)' FROM e WHERE source_type <> 'process_event'
    UNION ALL SELECT 'events', 'extracted_events_groq', count(*), 'Extracted events produced by the Groq LLM' FROM e WHERE extraction_method = 'groq_llm'
    UNION ALL SELECT 'events', 'extracted_events_rules', count(*), 'Extracted events produced by the deterministic rules (mock mode)' FROM e WHERE extraction_method = 'deterministic_rules'
    UNION ALL SELECT 'validation', 'accepted', count(*), 'Events accepted without warnings' FROM e WHERE validation_status = 'accepted'
    UNION ALL SELECT 'validation', 'accepted_with_warnings', count(*), 'Events accepted with warnings' FROM e WHERE validation_status = 'accepted_with_warnings'
    UNION ALL SELECT 'validation', 'rejected', count(*), 'Events rejected (e.g. no case link); kept in gold.discovered_events' FROM e WHERE validation_status = 'rejected'
    UNION ALL SELECT 'validation', 'duplicate_candidates', count(*), 'Events flagged as duplicates of another event (not mined)' FROM e WHERE validation_status = 'duplicate_candidate'
    UNION ALL SELECT 'validation', 'extracted_accepted', count(*), 'Extracted events accepted (with or without warnings)' FROM e WHERE source_type <> 'process_event' AND validation_status IN ('accepted', 'accepted_with_warnings')
    UNION ALL SELECT 'validation', 'extracted_rejected', count(*), 'Extracted events rejected' FROM e WHERE source_type <> 'process_event' AND validation_status = 'rejected'
    UNION ALL SELECT 'timestamps', 'events_observed_timestamp', count(*), 'Recorded system time or the communication''s own time' FROM e WHERE timestamp_quality IN ('recorded', 'source_record')
    UNION ALL SELECT 'timestamps', 'events_stated_timestamp', count(*), 'Date (and time) stated in the text' FROM e WHERE timestamp_quality IN ('explicit_datetime', 'explicit_date')
    UNION ALL SELECT 'timestamps', 'events_missing_precise_timestamp', count(*), 'Date-only, upper-bound or unknown time: kept, never mined' FROM e WHERE timestamp_quality IN ('explicit_date', 'upper_bound', 'unknown')
    UNION ALL SELECT 'timestamps', 'events_upper_bound_only', count(*), 'Only an upper bound is known (e.g. ticket closure)' FROM e WHERE timestamp_quality = 'upper_bound'
    UNION ALL SELECT 'timestamps', 'events_unknown_timestamp', count(*), 'Event time could not be established' FROM e WHERE timestamp_quality = 'unknown'
    UNION ALL SELECT 'confidence', 'events_low_confidence', count(*), 'Extracted events below the confidence threshold' FROM e WHERE confidence < getvariable('min_confidence')
    UNION ALL SELECT 'confidence', 'mean_extracted_confidence', avg(confidence), 'Mean confidence of extracted events' FROM e WHERE source_type <> 'process_event'
    UNION ALL SELECT 'log', 'events_in_mining_log', count(*), 'Events in the pm4py event log' FROM gold.process_event_log
    UNION ALL SELECT 'log', 'extracted_events_in_mining_log', count(*), 'Extracted events that entered the pm4py event log' FROM gold.process_event_log WHERE source_type <> 'process_event'
    UNION ALL SELECT 'log', 'unique_cases', count(DISTINCT case_id), 'Cases (invoices) in the event log' FROM gold.process_event_log
    UNION ALL SELECT 'log', 'unique_activities', count(DISTINCT activity), 'Distinct activities in the event log' FROM gold.process_event_log
    UNION ALL SELECT 'log', 'process_variants', count(*), 'Distinct process variants' FROM gold.process_variants
)
SELECT section, metric, CAST(value AS DOUBLE) AS value, description FROM m;

-- dataset: gold.process_discovery_summary
-- description: Run metadata, thresholds, pm4py model metrics and headline discovery results of the latest run.
-- grain: one row per metric
CREATE OR REPLACE TABLE gold.process_discovery_summary AS
SELECT section, metric, value_numeric, value_text, description FROM discovery.run_info
UNION ALL
SELECT 'results', 'top_variant_share', share_of_cases, variant, 'Share of cases following the most frequent variant'
FROM gold.process_variants WHERE variant_rank = 1
UNION ALL
SELECT 'results', 'variants_covering_80pct', CAST(min(variant_rank) AS DOUBLE), NULL,
       'Number of variants needed to cover 80% of cases'
FROM gold.process_variants WHERE cumulative_share_of_cases >= 0.8
UNION ALL
SELECT 'results', 'bottlenecks_identified', CAST(count(*) AS DOUBLE), string_agg(item, '; ' ORDER BY bottleneck_rank),
       'Transitions/segments meeting the documented bottleneck rule'
FROM gold.process_bottlenecks WHERE is_bottleneck
UNION ALL
SELECT 'results', 'cases_with_rework_share', round(count(CASE WHEN has_rework THEN 1 END) * 1.0 / count(*), 4), NULL,
       'Share of cases with at least one repeated activity'
FROM gold.process_cases
UNION ALL
SELECT 'results', 'median_case_throughput_hours', round(median(throughput_hours), 2), NULL,
       'Median observed elapsed hours from first to last event per case'
FROM gold.process_cases;

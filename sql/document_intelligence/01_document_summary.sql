-- =============================================================================
-- Stage 5: summary views over the document intelligence tables.
--   The doc_* tables are written by src/transmutiq/document_intelligence/outputs.py
--   (one row per document / field / line / finding, replaced per document_id).
--   These views aggregate them in SQL; they never read Stage 2-4 schemas and never
--   approve, reject or match invoices.
-- =============================================================================

-- dataset: document_intelligence.doc_extraction_summary
-- description: Documents, extraction methods, statuses, mean confidence and validation counts per detected format.
-- grain: one row per detected_format and processing_status
CREATE OR REPLACE VIEW document_intelligence.doc_extraction_summary AS
SELECT detected_format,
       processing_status,
       count(*)                                   AS documents,
       string_agg(DISTINCT extraction_method, ', ' ORDER BY extraction_method) AS extraction_methods,
       round(avg(confidence_score), 4)            AS mean_confidence,
       sum(validation_errors)                     AS validation_errors,
       sum(validation_warnings)                   AS validation_warnings,
       sum(discrepancies)                         AS discrepancies,
       sum(CASE WHEN ocr_attempted THEN 1 ELSE 0 END) AS ocr_documents
FROM document_intelligence.doc_documents
GROUP BY detected_format, processing_status;

-- dataset: document_intelligence.doc_field_coverage
-- description: Share of processed documents in which each header field was found, by extraction method and field status, with mean confidence.
-- grain: one row per field, method and status
CREATE OR REPLACE VIEW document_intelligence.doc_field_coverage AS
WITH processed AS (
    SELECT document_id
    FROM document_intelligence.doc_documents
    WHERE processing_status IN ('completed', 'completed_with_warnings', 'partial')
)
SELECT f.field,
       f.method,
       f.status,
       count(*)                                                  AS documents,
       round(count(*) / (SELECT count(*) FROM processed), 4)     AS share_of_processed_documents,
       round(avg(f.confidence), 4)                               AS mean_confidence,
       sum(CASE WHEN f.validation_status = 'invalid' THEN 1 ELSE 0 END) AS invalid_values
FROM document_intelligence.doc_fields AS f
JOIN processed AS p USING (document_id)
GROUP BY f.field, f.method, f.status;

-- dataset: document_intelligence.doc_validation_summary
-- description: Validation findings per code and severity across all processed documents.
-- grain: one row per severity and code
CREATE OR REPLACE VIEW document_intelligence.doc_validation_summary AS
SELECT severity, code, count(*) AS findings, count(DISTINCT document_id) AS documents
FROM document_intelligence.doc_validation_findings
GROUP BY severity, code;

# Stage 3 process discovery (Groq extraction + pm4py)

> All data describes the fictional company NordWerk GmbH and is synthetic (Stage 1, seed 42).
> The discovered process describes this synthetic event log, not a real AP department.

Stage 3 discovers how NordWerk's accounts-payable process actually runs. It combines the 7,584 recorded
process events from Silver with events extracted from the 835 e-mails and support tickets, validates them,
mines the combined log with pm4py, and writes the results to Gold (in SQL), to export files and to charts.

## Run it

```bash
python scripts/run_data_pipeline.py --full-refresh     # Stage 2 warehouse first (if not built yet)
python scripts/run_process_discovery.py --mock          # full run, deterministic rules, no credentials (~11 s)
python scripts/run_process_discovery.py --groq --limit 40 --llm-min-interval 20   # bounded live Groq sample
python scripts/run_process_discovery.py                 # Groq if GROQ_API_KEY is set, otherwise mock
python scripts/run_process_discovery.py --help
```

Also available as `python -m transmutiq.discovery.cli` and the `transmutiq-discover` console script.

| Option | Meaning |
|---|---|
| `--mock` / `--groq` | force the deterministic rules / require Groq (fails clearly without `GROQ_API_KEY`) |
| `--force` | ignore the LLM extraction cache and call the model again |
| `--limit N` | examine at most N communications (deterministic stratified sample) |
| `--output-dir`, `--db-path` | output folder (default `exports/process_discovery/`), DuckDB file |
| `--skip-visualizations`, `--skip-exports` | no maps/charts; no CSV/Parquet/XES/report files |
| `--fallback-to-rules` | extract records the LLM failed or skipped with the rules (labelled as such) |
| `--noise-threshold` | Inductive Miner noise threshold (default 0.2) |
| `--min-confidence` | minimum confidence for an extracted event to be mined (default 0.6) |
| `--llm-min-interval` | seconds between Groq calls (default 1.0; use ~20 on the free tier) |
| `--log-level` | DEBUG, INFO, WARNING, ERROR |

Exit codes: 0 success, 2 invalid arguments, 3 failure (the message says which step and why). A run
fails if any of the 38 output checks fails.

## Flow

```
silver.process_events (7,584)          silver.emails (675) + silver.support_tickets (160)
        │                                        │  load_communication_records (text never altered)
        │                                        ▼
        │                         extractor: Groq (strict JSON schema)  or  deterministic rules (mock)
        │                                        │  EventCandidate (Pydantic) per supported event
        │                                        ▼
        │                         resolve_candidates: case link, timestamp quality, employee, evidence check
        │                                        │  ExtractedEvent (Pydantic, full provenance)
        ▼                                        ▼
            build_event_log: normalise, validate, mark duplicates (nothing dropped)
                        │  discovery.event_log  (accepted / accepted_with_warnings / rejected / duplicate_candidate)
                        ▼
            pm4py log: include_in_mining events only (case + precise timestamp + accepted + confidence)
                        │  DFG, performance DFG, variants, Inductive Miner -> process tree -> Petri net,
                        │  token-based replay fitness and precision
                        ▼
            discovery.pm4py_* staging tables  ──►  sql/discovery/*.sql  ──►  gold.discovered_events,
                                                                         gold.process_*  (25 datasets)
                        ▼
            38 output checks ─► process maps (Graphviz) + 8 charts ─► CSV, Parquet, XES, JSON, Markdown
```

## Code layout

| Module | Responsibility |
|---|---|
| `discovery/vocabulary.py` | closed activity list (20 operational + 26 communication activities), synonyms, equivalent pairs, outcomes, exception categories, rework categories and waiting-time segments (mirrored by the SQL and tested) |
| `discovery/models.py` | Pydantic models: `SourceRecord`, `EventCandidate` (extractor output), `CommunicationExtraction`, `ExtractedEvent` (resolved, with provenance), `RecordExtractionLog`; enums for source type, extraction method, timestamp quality, validation status, case-link method |
| `discovery/sources.py` | read-only access to Silver: process events, communications, reference lookups (invoice → case, invoice number → invoice, employee by name) |
| `discovery/rules.py` | deterministic extractor (mock mode), about 45 phrase rules for the synthetic correspondence |
| `discovery/extraction.py` | system prompt, `LLMEventExtractor` (pacing, circuit breaker), `resolve_candidates`, `extract_records`, stratified sampling |
| `discovery/normalization.py` | unified event-log schema, validation, duplicate candidates, approval levels, mining eligibility |
| `discovery/mining.py` | pm4py log construction, log diagnostics, discovery algorithms, process maps |
| `discovery/visualizations.py` | 8 matplotlib charts from Gold |
| `discovery/quality.py` | 38 output checks, category consistency, Groq-vs-rules comparison |
| `discovery/pipeline.py`, `cli.py` | orchestration, staging tables, exports, summary; command line |
| `integrations/llm_provider.py` | extended (not duplicated): `strict_json_schema`, `complete_structured(strict=True)`, `last_response` for token accounting |
| `sql/discovery/01…08_*.sql` | all 25 Stage 3 Gold datasets |

## Groq integration

The existing `GroqProvider` is reused. Stage 3 adds Groq's strict structured-output mode: the
`CommunicationExtraction` schema is converted by `strict_json_schema` (every property required, nullable
fields as `anyOf [..., null]`, `additionalProperties: false`, unsupported keywords such as ranges and
patterns removed) and sent as `response_format={"type": "json_schema", "strict": true}`. The decoded
response is validated again by the Pydantic model, which keeps the removed constraints.

* Model: `openai/gpt-oss-120b` (Groq's current production model for structured outputs, confirmed against
  Groq's model and structured-output documentation on 2026-11-30), fallback `openai/gpt-oss-20b`,
  `temperature=0`.
* The prompt shows only the record's direction or channel, subject, body and resolution. It never shows the
  mailbox or service-desk category, the linked invoice or supplier id, or anything from the label store.
* Reliability: transport retries, `retry-after`-aware rate-limit back-off, timeout and fallback model come
  from the provider (`LLM_MAX_RETRIES`, `LLM_TIMEOUT_SECONDS`). Invalid structured output is sent back once
  with the validation error, then the record is marked `failed`. After 5 consecutive failures (or a
  configuration error) the circuit opens and the remaining records are logged as `skipped`. Every examined
  record gets exactly one row in `discovery.extraction_log`; failed and skipped records are retried on the
  next run.
* Pacing: `--llm-min-interval` spaces calls. A call uses about 1,700 prompt and 575 completion tokens, so the
  free tier's 8,000 tokens per minute allows roughly three calls a minute.
* Cache: validated responses are stored in `discovery.extraction_cache`, keyed by record, SHA-256 of the
  record content, model and prompt version. Cached payloads are re-validated on read. `--force` bypasses it.

## Mock extraction (deterministic rules)

`RuleBasedExtractor` applies phrase rules to the same records and returns the same `EventCandidate` model,
which then goes through the identical resolution and validation. Same input gives the same output. Every
event carries `extraction_method = 'deterministic_rules'`, `extraction_model = NULL` and
`prompt_version = 'rules-v1'`; the run summary says "Mock mode: events extracted by deterministic rules; no
LLM was called." The rules were written for the phrasing of the synthetic correspondence, so unfamiliar
wording yields no event rather than a guess. They never read the record's category.

## Event schemas and provenance

`discovery.event_log` (and `gold.discovered_events`) has one row per event, operational or extracted:

| Group | Columns |
|---|---|
| identity and case | `event_id`, `case_id`, `invoice_id`, `supplier_id`, `case_link_method` (operational_record, source_link, text_invoice_number, none) |
| activity | `activity` (canonical), `activity_raw`, `outcome`, `exception_category`, `approval_level` |
| time | `event_timestamp`, `event_date`, `timestamp_quality`, `timestamp_upper_bound` |
| people | `department_id`, `employee_id`, `employee_role`, `performer_type` (employee, system, supplier, unknown) |
| provenance | `source_type` (process_event, email, support_ticket), `source_record_id`, `source_system`, `extraction_method` (operational_record, groq_llm, deterministic_rules), `extraction_model`, `prompt_version`, `extraction_timestamp`, `evidence`, `confidence` |
| validation | `validation_status`, `validation_messages`, `duplicate_of_event_id`, `include_in_mining`, `source_priority` |

Extracted event ids are `XEV-` plus a SHA-256 prefix of record, activity, timestamp basis and method, so a
rerun produces the same ids and the same counts.

## Normalisation and validation

Activity names map to the closed vocabulary; text columns use one missing-value representation; the approval
level is read from "Stufe N" / "level N". Each event then gets a status:

* **rejected**: unknown activity, no case, missing or out-of-range precise timestamp, confidence below 0.3;
* **duplicate_candidate**: the same business event as a higher-priority event of the same case (operational
  records first) within 120 minutes, on the same date (date-only events) or within the 30 days before an
  upper bound;
* **accepted_with_warnings**: valid but with a warning (imprecise timestamp, low confidence 0.3 to 0.6,
  invoice-reference conflict, timestamp after the snapshot, before the case start);
* **accepted**: no finding.

Nothing is deleted. Only accepted events (with or without warnings) that have a case, a precise timestamp
(`recorded`, `source_record`, `explicit_datetime`) and confidence of at least 0.6 enter the mining log.

## pm4py integration and algorithms

`to_pm4py_dataframe` orders events by case, timestamp, source priority and event id (stable on timestamp
ties) and calls `pm4py.format_dataframe`. `diagnose` checks the log first (events, at least two cases and two
activities, no missing timestamps); if it is unsuitable, discovery is not run and the reason is reported.
Algorithms, each timed and recorded in `discovery.pm4py_algorithms`:

1. `pm4py.discover_dfg` (frequency directly-follows graph, with start and end activities);
2. `pm4py.discover_performance_dfg` (elapsed-time DFG);
3. `pm4py.get_variants`;
4. `pm4py.discover_process_tree_inductive` (Inductive Miner, infrequent variant, noise threshold 0.2);
5. `pm4py.convert_to_petri_net` (process tree to Petri net);
6. `pm4py.fitness_token_based_replay` and `pm4py.precision_token_based_replay` on the discovered net.

The Gold SQL recomputes variants and transitions independently; two checks require them to reconcile with
pm4py exactly.

## Gold integration

Stage 3 Gold lives in `sql/discovery/` with the same `-- dataset / description / grain` headers as Stage 2.
The Stage 2 Gold runner treats `sql/discovery` as a later-stage directory: it never runs those files and does
not flag their tables as undeclared, and the data dictionary only documents Stage 2 Gold. Stage 2 reruns
(incremental or with changed parameters) leave all Stage 3 tables unchanged; a test proves it. Staging tables
live in the `discovery` schema (`event_log`, `extraction_log`, `extraction_cache`, `runs`, `pm4py_dfg`,
`pm4py_endpoints`, `pm4py_variants`, `pm4py_algorithms`, `run_info`, `category_consistency`,
`quality_checks`). Each run replaces its outputs (no appends), so reruns never inflate counts; the cache and
the run history persist.

Row counts from the reference mock run (2026-11-30):

| Dataset | SQL file | Grain | Rows |
|---|---|---|---:|
| `gold.discovered_events` | 01_event_log.sql | one row per event (event_id) | 8,578 |
| `gold.process_event_log` | 01_event_log.sql | one row per mined event (event_id) | 7,711 |
| `gold.process_variants` | 02_cases_variants.sql | one row per variant (variant_id) | 84 |
| `gold.process_cases` | 02_cases_variants.sql | one row per case (case_id) | 720 |
| `gold.process_activity_statistics` | 03_activity_statistics.sql | one row per activity | 27 |
| `gold.process_activity_monthly` | 03_activity_statistics.sql | one row per activity and event month | 371 |
| `gold.process_activity_department` | 03_activity_statistics.sql | one row per activity, department and performer type | 38 |
| `gold.process_activity_outcomes` | 03_activity_statistics.sql | one row per activity and outcome | 30 |
| `gold.process_activity_supplier_category` | 03_activity_statistics.sql | one row per activity and supplier category | 203 |
| `gold.process_department_summary` | 03_activity_statistics.sql | one row per department (department_id) | 5 |
| `gold.process_transitions` | 04_transitions_waiting_times.sql | one row per from_activity and to_activity | 79 |
| `gold.process_waiting_times` | 04_transitions_waiting_times.sql | one row per segment and case with an observed start event | 4,339 |
| `gold.process_waiting_time_summary` | 04_transitions_waiting_times.sql | one row per segment | 7 |
| `gold.process_bottlenecks` | 05_bottlenecks.sql | one row per scope ('transition' or 'segment') and item | 85 |
| `gold.process_approval_delays` | 05_bottlenecks.sql | one row per 'Approval completed' event (event_id) | 545 |
| `gold.process_approval_backlog_monthly` | 05_bottlenecks.sql | one row per month end | 18 |
| `gold.process_exception_delays` | 05_bottlenecks.sql | one row per exception category (including 'none') | 17 |
| `gold.process_rework_analysis` | 06_rework.sql | one row per activity | 27 |
| `gold.process_rework_loops` | 06_rework.sql | one row per loop type, from_activity and to_activity | 5 |
| `gold.process_rework_department` | 06_rework.sql | one row per department and rework category | 2 |
| `gold.process_rework_summary` | 06_rework.sql | one row per rework category | 2 |
| `gold.process_deviations` | 07_deviations.sql | one row per case, deviation type and triggering event | 157 |
| `gold.process_deviation_summary` | 07_deviations.sql | one row per deviation type | 4 |
| `gold.process_discovery_quality` | 08_summary.sql | one row per metric | 30 |
| `gold.process_discovery_summary` | 08_summary.sql | one row per metric | 39 |

Thresholds used by the SQL are passed as DuckDB variables from `DiscoveryOptions` (see the methodology).

## Visualisations and exports

`exports/process_discovery/` (generated, not committed):

| Folder | Content |
|---|---|
| `maps/` | pm4py process maps as Graphviz `.dot` plus PNG and SVG: DFG (frequency), DFG main paths (edges in at least 2% of cases), DFG (median elapsed time), Inductive Miner process tree, Inductive Miner Petri net |
| `charts/` | 8 PNG charts from Gold: variant frequency, activity frequency (operational vs extracted), waiting times per segment, bottleneck indicators, rework, approval delays by level, department-activity heatmap, transition matrix |
| `csv/`, `parquet/` | every Stage 3 Gold dataset (Parquet files read back and row-checked) |
| `reports/` | `extraction_log.csv`, `quality_checks.csv`, `category_consistency.csv`, `pm4py_algorithms.csv`, `event_log.xes` (the mined log), `discovery_quality_report.md`, and in Groq runs `extraction_groq_vs_rules.csv` |
| root | `discovery_summary.json` (counts, algorithms, metrics, extraction mode, validation statistics, notes, limitations), `export_manifest.json` |

**Graphviz is optional.** pm4py's map renderers need the Graphviz `dot` program. Without it the pipeline
writes the `.dot` sources only and records a note; everything else is unaffected. Install on Windows with
`winget install graphviz` (or the installer from graphviz.org, then add its `bin` folder to `PATH`), on
macOS with `brew install graphviz`, on Debian/Ubuntu with `apt install graphviz`.

## Ground-truth protection

* The discovery package reads only DuckDB (`silver.*`) and its own `discovery.*` and `gold.*` tables. It
  never names the label folder or label tables; label names come only from `config/data_access.py`.
* Checks and tests prove that no discovery or Gold table or column carries a label name, that no label
  identifier appears in any discovery value or export, that a run in a project containing the label folder
  never opens a file in it (Python `open` spy), and that discovery runs in a project without that folder.
* The category-consistency report compares extracted activities with the operational mailbox and
  service-desk categories (operational fields the extractor never sees). It is a plausibility check, not an
  accuracy measure against labels.

## Known limitations

* Synthetic data: the maps describe the generated log, whose correspondence follows templates.
* Events are instantaneous, so active processing time is not observable; all durations are elapsed time.
* Mock rules are tuned to the synthetic phrasing; category consistency of 1.0 in mock mode is expected by
  construction and says nothing about real-world accuracy.
* Live Groq extraction is non-deterministic across model versions and was run on a bounded 40-record sample
  (free-tier rate limit); the full-dataset run uses mock mode.
* Cross-source duplicate detection uses a time window; genuinely separate identical events inside it would be
  flagged (never deleted).
* pm4py is AGPL-3.0 licensed (ADR-032).

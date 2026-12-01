# Architecture Decision Log

Short records of important technical decisions. Newest decisions are appended
at the end. Format: context → decision → consequences.

---

### ADR-001 — DuckDB for local analytics
*2026-11-30 · Stage 0 · Accepted*

**Context.** The platform must run on a Windows laptop without servers, yet
needs fast SQL over medallion layers and Parquet files.
**Decision.** Use DuckDB (embedded, in-process) as the local analytical engine.
**Consequences.** Zero setup, native Parquet/CSV reading, SQL portable to
Databricks SQL with minor dialect changes. Database files (`*.duckdb`) are
build outputs and are git-ignored; they are rebuilt from versioned inputs.

### ADR-002 — Groq for LLM functionality
*2026-11-30 · Stage 0 · Accepted*

**Context.** Event extraction, document understanding, agent explanations and
the chatbot need a fast, affordable LLM API with structured output.
**Decision.** Use the Groq API behind an `LLMProvider` abstraction
(`src/transmutiq/integrations/llm_provider.py`). The Groq SDK is used only there.
Default model `openai/gpt-oss-120b`, fallback `openai/gpt-oss-20b`, both
confirmed via `GET https://api.groq.com/openai/v1/models` on 2026-11-30 (active,
131,072-token context). A live structured-output call with the default model
succeeded on that date. Models are configurable via `GROQ_MODEL` /
`GROQ_FALLBACK_MODEL` because Groq's catalogue changes over time.
**Consequences.** Retries, back-off and rate-limit handling are implemented in
our code (SDK retries disabled) so behaviour is explicit and unit-tested.
Structured output uses `response_format=json_schema` with `strict: false`; the
Pydantic model is the authoritative validator, with one repair attempt.

### ADR-003 — Pydantic for validation
*2026-11-30 · Stage 0 · Accepted*

**Context.** Synthetic records, LLM outputs and configuration all need typed,
validated structures.
**Decision.** Pydantic v2 models everywhere; `pydantic-settings` for
configuration with secrets as `SecretStr`. Monetary values use `Decimal`.
**Consequences.** Models enforce *structural* validity (formats, checksums of
IBAN and German VAT IDs, non-negative 2-decimal amounts, date order, printed
totals adding up). *Business* errors (wrong VAT rate, PO mismatch) are
intentionally allowed by the models so they can be planted and detected later.

### ADR-004 — pm4py for process mining
*2026-11-30 · Stage 0 · Accepted (dependency added in Stage 3)*

**Decision.** Use pm4py for process discovery, variants, performance and
conformance analysis. Process maps are produced only from the discovered event
log, never drawn by hand. Not installed in Stage 0.

### ADR-005 — SQL for Gold transformations
*2026-11-30 · Stage 0 · Accepted*

**Decision.** All Gold-layer transformations are written as SQL files under
`sql/gold/` and executed by DuckDB. Python orchestrates but does not implement
Gold business logic in Pandas.
**Consequences.** Logic is reviewable by analysts and portable to Databricks SQL.

### ADR-006 — Streamlit for the working dashboard
*2026-11-30 · Stage 0 · Accepted (built in Stage 8)*

**Decision.** Streamlit + Plotly for the interactive application under `app/`.
Installed in Stage 0 to fix the environment early; no dashboard exists yet.

### ADR-007 — Databricks as a future, optional integration
*2026-11-30 · Stage 0 · Accepted*

**Decision.** Keep `sql/databricks/` and `transmutiq.integrations` ready for a
Databricks Free Edition integration, but everything must run locally without it.

### ADR-008 — Power BI-compatible exports
*2026-11-30 · Stage 0 · Accepted (built in Stage 4)*

**Decision.** Produce flat CSV and Parquet exports under `exports/` plus
dashboard specifications. Power BI is not required to run the project.

### ADR-009 — Synthetic company with separate ground truth
*2026-11-30 · Stage 0 · Accepted*

**Context.** Real AP data is confidential; evaluation needs known answers.
**Decision.** Use the fictional company NordWerk GmbH with fully synthetic
data, generated from a fixed seed. Planted errors are labelled in
`data/ground_truth/` and never stored in operational files under `data/raw/`.
The generator is checked by an oracle (`data_generation/validation.py`) that
verifies every label is true in the data and that no unlabelled invoice shows a
planted pattern. Generated files are committed so results are reproducible;
a test asserts that the committed dataset equals the generator's output.
**Consequences.** Detection quality can be measured honestly (precision/recall)
from Stage 6 onward. The README discloses that all data is synthetic.

### ADR-010 — Deterministic mock mode for external API independence
*2026-11-30 · Stage 0 · Accepted*

**Decision.** `LLM_MODE=auto|groq|mock`. In `auto`, Groq is used when
`GROQ_API_KEY` is set, otherwise `MockLLMProvider`. The mock is fully
deterministic (SHA-256 of the prompt), supports canned responses, and builds
schema-valid objects for structured calls.
**Consequences.** All tests and demos run offline and in CI without a key.
Mock output is clearly labelled and is never presented as real model output.
Live Groq tests are opt-in (`RUN_LIVE_LLM_TESTS=1`).

### ADR-011 — Packaging and Python version
*2026-11-30 · Stage 0 · Accepted*

**Decision.** `src/` layout installed with `pip install -e ".[dev]"`;
`requires-python >= 3.11` (pandas 3 needs 3.11+). Developed and tested on
Python 3.13 in the cloud; the owner's Windows machine can use 3.11–3.13.
Dependencies use lower bounds that were tested plus an upper bound at the
next major version.

### ADR-012 — Stage 0 planted-error design
*2026-11-30 · Stage 0 · Accepted*

**Decision.** Seed 42 produces 20 base invoices plus 2 duplicates. Ten distinct
base invoices carry exactly one planted error each (2 per type), so labels do
not overlap: incorrect VAT (16% rate; miscalculated 19% amount), missing PO
(no reference; non-existent reference), amount mismatch (+8% price variance;
billed quantity above goods received), delayed approval (12–20 days vs.
normal 4–40 hours; threshold 5 days), duplicate (exact resend; near-duplicate
with reformatted invoice number). Stage 1 may extend or replace this design.

### ADR-013 — Stage 1 generator as a separate package; validation philosophy
*2026-11-30 · Stage 1 · Accepted*

**Decision.** Build Stage 1 in `src/transmutiq/data_generation/stage1/` next to
the Stage 0 generator instead of rewriting it. Stage 0 code, tests and data
(`data/raw/stage0`, `data/ground_truth/stage0`) stay unchanged; Stage 1 reuses
Stage 0's base record, checksum helpers and enums (two supplier categories,
office supplies and catering, were added). Pydantic models enforce structural
validity (ID formats, Decimal money, arithmetic of printed totals, date and
status consistency) but accept business errors that are planted on purpose.
NordWerk-controlled records are validated strictly.
**Consequences.** Stage 0 keeps working and its tests still pass; later stages
use the Stage 1 dataset. Detectors cannot rely on the models to reject bad
invoices — that is their job.

### ADR-014 — Physical and programmatic separation of ground truth
*2026-11-30 · Stage 1 · Accepted*

**Decision.** Operational tables go to `data/raw/<table>/`; labels,
communication links, generation metadata and quality reports go to
`data/ground_truth/`. No operational model has a label field.
`load_operational()` refuses `ground_truth` paths (`GroundTruthAccessError`).
Tests forbid label-like columns, ground-truth IDs and label wording in
operational files and sample documents, and forbid any package outside
`data_generation` and `config` from referencing ground-truth names.
**Consequences.** Leakage into Stage 2–7 inputs would fail the test suite.
Evaluation code must call `load_ground_truth()` explicitly.

### ADR-015 — Planted and emergent labels, checked by an independent oracle
*2026-11-30 · Stage 1 · Accepted*

**Decision.** Data errors are labelled when injected. Outcome categories that
also arise as consequences (overdue invoices, rework loops, some supplier
inconsistencies) are labelled exhaustively after simulation as emergent
(`planted = false`, `injection_method = "emergent:<cause>"`). Delayed approvals
are only ever planted (natural waits stay below the SLA). An oracle re-derives
every category from operational data and must agree exactly with the labels in
both directions; the quality report separates expected (labelled) findings from
generator defects and fails on any defect.
**Consequences.** Ground truth is complete, so precision and recall are
meaningful (a perfect detector scores 1.0, which is tested). Emergent labels
make the overdue and rework categories larger than their planted rates.

### ADR-016 — Simulated as-is AP team and snapshot date
*2026-11-30 · Stage 1 · Accepted*

**Decision.** Process events, approvals, holds, e-mails and payments are
produced by simulating the current manual AP process per invoice (category
catch rates, false positives, supplier clarification, approval matrix at
10k/50k EUR, 5-day SLA with reminder, escalation after 10 days, bottleneck
approver on CC-1200, Tue/Fri payment runs, returned payments for invalid
vendor IBANs). The synthetic world ends at a snapshot date (default
2026-06-30, the period end); work in progress stays open.
**Consequences.** Process mining in Stage 3 finds real variants, waiting times
and a bottleneck; Stage 7 has open cases to answer about. The
`baseline_detected` label column records what the as-is team caught, giving
Stage 8 a baseline.

### ADR-017 — Export formats, layout and reproducibility
*2026-11-30 · Stage 1 · Accepted*

**Decision.** CSV (UTF-8, ISO dates, dot decimals, `;`-joined lists) is always
written and is byte-reproducible, with SHA-256 hashes in the manifest. Parquet
is written when pyarrow is installed (added as `pyarrow>=17,<24`; pandas
already needs it for Parquet); its bytes depend on the pyarrow version, so it
is not hashed. One folder per table. Identifier columns are written first.
Non-deterministic run information lives only in
`ground_truth/generation_metadata/run_metadata.json`. Each domain uses its own
seeded random stream. The generated dataset is committed and a test asserts it
equals the generator's output.
**Consequences.** Anyone can regenerate and diff the data; CSV works without
pyarrow.

### ADR-018 — Configurable sizes and CLI
*2026-11-30 · Stage 1 · Accepted*

**Decision.** All sizes, the period, error rates, SLA, price tolerance and seed
live in a validated `GenerationConfig`, with a `small` profile for fast tests.
`scripts/generate_synthetic_data.py` (also `python -m
transmutiq.data_generation.stage1.cli` and the `transmutiq-generate-stage1`
console script) exposes them. Invalid arguments exit with code 2 and write
nothing; a failed quality gate exits with code 1.
**Consequences.** Larger or different datasets need no code change. The
default configuration exceeds every Stage 1 minimum.

### ADR-019 — Byte-exact data checkouts on every platform
*2026-11-30 · Stage 1 fix · Accepted*

**Context.** On Windows, Git's default `core.autocrlf=true` rewrote the LF line
endings of the committed CSVs to CRLF on checkout. The CSV reader keeps line
breaks inside quoted fields verbatim, so every multi-line e-mail body loaded
with `\r\n` instead of `\n`, and `test_committed_dataset_matches_generator`
failed (675 records in `emails`, field `body`; all other fields matched). The
CSV SHA-256 hashes in `data/raw/manifest.json` no longer matched either.
Dependency versions, pandas, pyarrow, timestamps and hash randomisation were
ruled out: the test reads CSV only, and generation is identical under
different `PYTHONHASHSEED` values.
**Decision.** (1) `.gitattributes` marks `data/**` as `-text`, so Git never
converts line endings in generated data on any platform. (2) The CSV loader
normalises `\r\n` to `\n` inside fields; this is lossless because the
generator never writes `\r` (enforced by a test). (3) Regression tests: a
CRLF-converted copy loads identically, the git attribute is set, and the
committed CSVs match the manifest hashes. The seed-42 dataset was not
regenerated or changed.
**Consequences.** Fresh clones are byte-identical everywhere. An existing
Windows checkout still holds CRLF files until it restores them once with
`git rm -r -q --cached data && git checkout HEAD -- data`; until then the
hash test fails with that instruction, while the loaded data is already
correct.

### ADR-020 — Medallion warehouse in one DuckDB file
*2026-11-30 · Stage 2 · Accepted*

**Context.** Stage 2 needs Bronze, Silver and Gold layers that run on a
laptop, are easy to rebuild and can later move to Databricks.
**Decision.** One DuckDB file (`data/transmutiq.duckdb`, configurable with
`DUCKDB_PATH` or `--db-path`) with the schemas `bronze`, `silver`, `gold` and
`metadata`. Parquet is an export format, not the storage layer. Orchestration
is Python (`transmutiq.data_platform`); Silver and Gold logic is SQL files run
in name order.
**Consequences.** A full rebuild takes about 4 seconds and needs no server.
The schema split maps 1:1 to Unity Catalog schemas (`sql/databricks/`).

### ADR-021 — Bronze: all-VARCHAR landing with replace semantics
*2026-11-30 · Stage 2 · Accepted*

**Context.** Bronze must keep source data exactly as delivered and must
never double-count records when the pipeline is re-run.
**Decision.** CSV is read with the manifest's explicit column list, every
column `VARCHAR`, no type detection; Parquet keeps its stored types. Each
dataset is one Bronze table holding exactly one snapshot, replaced in a
transaction when the file changes (Stage 1 files are full extracts). Lineage
columns record row number, file, format, SHA-256, ingestion ID and time.
Bronze counts are reconciled against an independent count and the manifest.
**Consequences.** Malformed values reach Silver unchanged, where they are
measured (`type_cast_failures`). Duplicate appends are impossible
(`single_snapshot` check). History is kept in `metadata.ingestion_log`, not as
multiple snapshots.

### ADR-022 — Silver flags business anomalies and never corrects them
*2026-11-30 · Stage 2 · Accepted*

**Context.** The planted and emergent errors are what later stages must find
and automate. Correcting them in Silver would remove the evidence.
**Decision.** Silver standardises format only (trim, case, empty→NULL, IBAN and
VAT ID format, CRLF→LF, typed casts). Suspicious content becomes boolean
`dq_*` / `flag_*` columns; no row is corrected, dropped or deduplicated.
Checks are classified as `technical_defect` (blocking when high or critical)
or `business_anomaly` (reported, never blocking).
**Consequences.** Silver row counts always equal Bronze. A run with many
business anomalies still passes; a run with a broken key or reference fails.

### ADR-023 — Gold only in SQL, with metadata headers
*2026-11-30 · Stage 2 · Accepted*

**Decision.** Every Gold dataset is created by a file in `sql/gold/` that
starts with `-- dataset:`, `-- description:` and `-- grain:` comments. The
pipeline parses these headers for the export manifest, Power BI model and
data dictionary, and refuses files that create undeclared tables or declare
tables they do not create. Monetary grains always include `currency`.
Integer sums use `count(CASE ...)` or explicit `BIGINT` casts.
**Consequences.** Gold logic is reviewable and portable (only `date_diff`,
`strftime`, `range`, `isodow` need translation for Databricks). No HUGEINT
columns reach Parquet or Power BI (`portable_column_types` check).

### ADR-024 — Label protection routed through `config/data_access.py`
*2026-11-30 · Stage 2 · Accepted*

**Context.** The Stage 1 test that forbids ground-truth names outside
`data_generation` and `config` (ADR-014) must keep passing, yet the pipeline
needs to know which location to refuse.
**Decision.** `transmutiq.config.data_access` is the only module that names
the evaluation-only location and label markers. Source discovery and
ingestion call `assert_operational_path()`, which refuses any path inside the
protected directories or containing the protected folder name, even if a
manifest lists it. Gold checks fail on label-like column names. Tests prove no
label table, column or `GT-` identifier reaches DuckDB, reports or exports, a
project without the label folder builds the same warehouse, and a full run
never opens a file in it.
**Consequences.** The Stage 1 rule stays unweakened. Precision and recall of
the Stage 2 checks against the labels are measured only in a later,
controlled evaluation.

### ADR-025 — Generated warehouse, exports and reports are not committed
*2026-11-30 · Stage 2 · Accepted*

**Decision.** `*.duckdb`, `exports/csv|parquet|powerbi/*`, `exports/reports/`
and `exports/export_manifest.json` are git-ignored (folders kept with
`.gitkeep`). They are rebuilt in seconds from the committed data and SQL.
The data dictionary is committed, and a test fails when it differs from the
generated output.
**Consequences.** No binary churn in Git. Anyone reproduces the exports with
`python scripts/run_data_pipeline.py --full-refresh`.

### ADR-026 — Incremental runs by checksum and transform fingerprint
*2026-11-30 · Stage 2 · Accepted*

**Decision.** In incremental mode a source is skipped when its SHA-256 and
format equal the last successful load and its Bronze row count is intact.
Silver and Gold are rebuilt when any source was reloaded, when a table is
missing, or when the transform fingerprint (SHA-256 over all Silver and Gold
SQL files plus parameters) differs from the last successful run. Checks and
exports always run. `--full-refresh` deletes and rebuilds the database;
`--validate-only` only re-checks.
**Consequences.** Re-runs are fast and idempotent (tested: identical counts,
16 `skipped_unchanged` log rows). Silver and Gold rebuilds are whole-layer,
which is fine at this volume.

### ADR-027 — DuckDB `>=1.3,<3` and the `lambda` syntax
*2026-11-30 · Stage 2 · Accepted*

**Context.** DuckDB 2.0 deprecates the arrow lambda (`x -> ...`) and removed
`DuckDBPyRelation.fetchone()`.
**Decision.** The IBAN and VAT ID macros use the `lambda x: ...` syntax
(available from DuckDB 1.3), and Python code uses `con.execute().fetchone()`.
The dependency floor is raised from `duckdb>=1.1,<3` to `duckdb>=1.3,<3`. No
other dependency was added.
**Consequences.** Tested with DuckDB 1.3.2 (Python 3.11) and 2.0.1 (Python
3.11 and 3.13).

### ADR-028 — Simplified expected VAT rate
*2026-11-30 · Stage 2 · Accepted*

**Decision.** `vat_rate_unexpected` compares the invoice rate with a simple
rule: German supplier 19 %, or 7 % for the catering category; foreign
supplier 0 % (EU reverse charge or non-EU supply). VAT IDs are validated by
format for their own country prefix, plus the German MOD 11,10 check digit;
VIES is not queried.
**Consequences.** Good enough for the synthetic NordWerk data; real VAT
determination (goods type, place of supply, special schemes) is out of scope
and documented as a limitation.

### ADR-029 — Databricks prepared, not required
*2026-11-30 · Stage 2 · Accepted*

**Decision.** `sql/databricks/` holds schema DDL, a Bronze `read_files`
template, SQL UDF equivalents of every Silver macro, a translated Gold
example and a mapping of every DuckDB-specific construct. PySpark is not
installed; the approach is documented only.
**Consequences.** Nothing in that folder is tested; the README says so. The
DuckDB pipeline remains the reference implementation.

## Stage 3 — Process discovery

### ADR-030 — Event model with explicit timestamp quality
*2026-11-30 · Stage 3 · Accepted*

**Context.** Communications describe events whose time is often not the send
time ("waiting since 07.03.", "the bank returned the payment"). Mining needs
precise times; inventing them would fabricate process behaviour.
**Decision.** The extractor reports only a *timestamp basis*; code resolves the
time. `timestamp_quality` is one of recorded, source_record, explicit_datetime
(mined) or explicit_date, upper_bound, unknown (kept, not mined). Stated dates
must be written in the text and must not lie after the message. Every event
carries full provenance (source type and record, method, model, prompt
version, evidence, case-link method) and a validation status: accepted,
accepted_with_warnings, rejected or duplicate_candidate. Nothing is deleted.
**Consequences.** Only 127 of 994 extracted events (mock run) are mined; the
rest stay visible in `gold.discovered_events` with the reason.

### ADR-031 — Deterministic rules as mock mode; Groq with strict JSON schema
*2026-11-30 · Stage 3 · Accepted*

**Context.** The pipeline must run without credentials, reproducibly, and must
never present mock output as LLM output. The generic `MockLLMProvider`
fills strings with placeholders, which cannot represent real events.
**Decision.** Mock mode uses a deterministic phrase-rule extractor
(`discovery/rules.py`) that returns the same `EventCandidate` model as Groq and
passes the same resolution and validation; events are labelled
`deterministic_rules` with no model. The existing `GroqProvider` is extended
(not duplicated) with strict structured outputs (`strict_json_schema`,
`complete_structured(strict=True)`), model `openai/gpt-oss-120b`, temperature 0,
one validation retry, a circuit breaker after 5 consecutive failures, pacing
(`--llm-min-interval`) and a content-hashed DuckDB cache. The extractor never
sees the mailbox/ticket category, which is used afterwards only for a
category-consistency plausibility check. Groq runs also run the rules on the
same records and report agreement.
**Consequences.** Full-dataset runs use mock mode; live Groq is run on a
bounded sample because of the free-tier limit (8,000 tokens per minute). The
rules fit the synthetic phrasing and would need rework for real mail.

### ADR-032 — pm4py for discovery, Graphviz optional
*2026-11-30 · Stage 3 · Accepted*

**Decision.** Add `pm4py>=2.7.11,<2.8` (tested 2.7.23.15) for log
construction, DFG, performance DFG, variants, Inductive Miner, Petri net
conversion and token-based replay. pm4py is AGPL-3.0; TransmutIQ is a
non-distributed portfolio project, and this is recorded so the licence is
reviewed before any commercial use. pm4py's map renderers need the Graphviz
`dot` binary, which is not a Python package: when it is missing the pipeline
writes `.dot` sources only and notes how to install it (`winget install
graphviz` on Windows).
**Consequences.** Maps render as PNG/SVG where Graphviz is installed (it is in
the build container); all other outputs never depend on it.

### ADR-033 — matplotlib for static charts
*2026-11-30 · Stage 3 · Accepted*

**Context.** Plotly is already planned for the Stage 8 dashboard, but writing
static PNGs with Plotly needs Kaleido and a headless browser.
**Decision.** Add `matplotlib>=3.8,<4` (tested 3.11.2; already a transitive
dependency of pm4py) with the non-interactive Agg backend for the 8 Stage 3
charts.
**Consequences.** No browser dependency; charts render identically on Windows,
macOS and Linux.

### ADR-034 — Stage 3 Gold in `sql/discovery/`, coexisting with Stage 2
*2026-11-30 · Stage 3 · Accepted*

**Decision.** All 25 Stage 3 Gold datasets are SQL files in `sql/discovery/`
with the Stage 2 metadata headers; Python writes only `discovery.*` staging
tables (event log, extraction log and cache, pm4py results, run info). The
Stage 2 Gold runner lists `discovery` as a later-stage directory: it neither
runs those files nor flags their tables as undeclared, and the data dictionary
documents Stage 2 Gold only. Each run replaces its outputs; the extraction cache
and run history persist.
**Consequences.** Stage 2 reruns leave Stage 3 tables untouched (tested);
Stage 3 reruns do not inflate counts (tested). After a Stage 2 full refresh,
rerun Stage 3 to refresh its tables.

### ADR-035 — Duplicates across sources and approval levels
*2026-11-30 · Stage 3 · Accepted*

**Decision.** An extracted event is a duplicate candidate of a higher-priority
event (operational first) of the same case and the same business event within
120 minutes (same date for date-only events; 30 days before the bound for
upper-bound events). Two pairs of activities count as the same business event
(goods-receipt request/confirmation vs internal clarification
request/received). The approval level ("Stufe N") is parsed so that
sequential approval levels are not counted as rework.
**Consequences.** Without the level, 135 multi-level cases were wrongly
reported as repeated approvals. Identical genuine events inside the window
would be flagged (never deleted).

### ADR-036 — Documented bottleneck rule with term-driven waits
*2026-11-30 · Stage 3 · Accepted*

**Decision.** `is_bottleneck = affected cases >= 20 AND (median >= 48 h OR
(P90 >= 120 h AND share over 72 h >= 25 %)) AND NOT term_driven_wait`, where a
payment step is term-driven if at least 90 % of payments are made on or before
the due date. Thresholds are `DiscoveryOptions` fields passed to SQL as
variables and recorded in the run summary; bottlenecks are ranked by elapsed
case-hours. Durations are labelled observed elapsed time, never processing
time.
**Consequences.** Posting to payment (median 531 h, 96 % paid on time) is not
reported as a bottleneck; supplier clarification waits and payment chases are.

### ADR-037 — Measured metric library in SQL, assumptions in validated configuration
*2026-11-30 · Stage 4 · Accepted*

**Decision.** Every measured input of the prioritisation is computed by SQL into
`gold.automation_metric_library` (one row per metric key with numerator, denominator,
sources and definition) from Stage 2 and Stage 3 tables only. Every non-measured input
(handling minutes, pool shares, automation shares, feasibility, complexity, costs,
labour cost, realizable factor, scenario multipliers, weights) lives in a Pydantic-validated
configuration (`transmutiq.prioritization.catalogue`, overridable by JSON) and is published
with its basis in `gold.automation_scoring_assumptions`. Opportunities reference evidence by
metric key, so the catalogue never contains a measured number.
**Consequences.** Measured and estimated values are separable in every output
(`evidence_type`). New opportunities need configuration only, unless they need a new metric.

### ADR-038 — Manual effort from effort pools; claims capped at 100 % per pool
*2026-11-30 · Stage 4 · Accepted*

**Decision.** Event timestamps are instantaneous, so handling time is derived: measured
units per month × assumed minutes per unit form nine effort pools (registration, supplier
identification, validation, PO matching, GR matching, exception handling, supplier
correspondence, status inquiries, approval administration). Opportunities claim shares of
pools; assumed shares are validated at load time and measured shares (the exception mix) at
run time; the sum per pool may not exceed 100 % (`DoubleCountingError`, plus a blocking
output check). Overlapping artefacts were assigned to one pool only (e.g. *Supplier
contacted* events are the same work as correspondence e-mails and are not counted).
**Consequences.** Portfolio totals are plain sums without double counting. Manual hours are
labelled `derived`, never `measured`.

### ADR-039 — Normalisation and default weights
*2026-11-30 · Stage 4 · Accepted*

**Decision.** Each dimension maps to 0–100 by a configurable rule: `minmax` (manual time,
error, rework, bottleneck, cost inverted), `minmax_log` (volume) or `fixed` bounds
(standardisation 0–1, feasibility and complexity 1–5, complexity inverted). Ties get 50.
Default weights: volume 15, manual time 20, error 10, rework 10, bottleneck 10,
standardisation 10, feasibility 10, complexity 7.5, cost 7.5 (non-negative, sum 100 %
validated). Bottleneck severity reuses the Stage 3 rule (ADR-036): only flagged linked steps
contribute their elapsed case-hours. Ranks come from `rank()` over the score in SQL.
**Consequences.** Measured evidence carries 75 % of the weight (manual time half-credited as
derived). Min-max scores are relative to the evaluated set; a weight sensitivity table shows
rank stability.

### ADR-040 — Missing metrics are excluded and the weights renormalised
*2026-11-30 · Stage 4 · Accepted*

**Decision.** Default `missing_policy = renormalize`: a missing dimension is excluded and the
remaining weights are rescaled to 100 %; `score_coverage`, `missing_dimensions`, an evidence
quality index (measured 1, derived 0.5, estimated/missing 0) and a confidence label
(high ≥ 0.60, medium ≥ 0.40) are published. `neutral` (50) and `zero` are configurable
alternatives and flag the value as imputed.
**Consequences.** No value is invented. Supplier communication and status inquiries (no
defined error rate) are scored on 90 % of the weight with medium confidence.

### ADR-041 — Financial formulas, benefit layers and edge cases
*2026-11-30 · Stage 4 · Accepted*

**Decision.** Implement the owner's formulas exactly: annual hours = monthly × 12; gross
benefit = annual hours × hourly cost × realizable factor; net = gross − recurring;
ROI = (gross − recurring − implementation) / implementation × 100 (documented as a
**first-year ROI**, net of the investment); payback = implementation / (net / 12). Keep four
layers apart: capacity released (hours, FTE), potential cost avoidance (hours × cost),
realizable savings (× factor) and net benefit. Edge cases carry explicit statuses:
`not_defined_zero_investment` / `immediate` (zero cost), `no_payback` (net ≤ 0, including
zero volume), `missing_labour_estimate`, `missing_cost_assumption`. A break-even view adds the
maximum implementation cost recovered within 36 months and the volume multiplier needed.
**Consequences.** Released capacity is never presented as cash. With tiny benefits the
first-year ROI is not monotonic across scenarios, so net benefit and payback are the
comparison measures.

### ADR-042 — Scenarios move assumptions only; feasibility uncertainty as a haircut
*2026-11-30 · Stage 4 · Accepted*

**Decision.** Conservative / base / optimistic scenarios multiply handling minutes (0.8/1/1.2),
automation shares (0.8/1/1.1, capped at 0.95), costs (1.3/1/0.9 implementation, 1.2/1/0.9
recurring) and set the realizable factor (0.3/0.5/0.7). Measured volumes never change.
Uncertain feasibility is a confidence adjustment of the automation share (base: low 0.8;
conservative: medium 0.85, low 0.6; optimistic none). One-way ± 20 % financial sensitivity and
± 5-point weight sensitivity are published as Gold tables.
**Consequences.** Scenario spread reflects assumption uncertainty only, not sampling error.

### ADR-043 — Stage 4 Gold folder and exports alongside Stage 2
*2026-11-30 · Stage 4 · Accepted*

**Decision.** Stage 4 Gold SQL lives in `sql/prioritization/`, built from the staging schema
`prioritization` written by Python. The Stage 2 pipeline lists `prioritization` with
`discovery` as a later-stage Gold folder so incremental Stage 2 runs accept the Stage 4
tables (regression-tested; without this, Stage 2 failed on "Gold tables without a header").
Exports go to the shared `exports/csv|parquet|powerbi/` folders with the distinct prefix
`automation_`, a separate `prioritization_export_manifest.json`, Power BI model and dashboard
specification; the same read-back verification as Stage 2 is reused.
**Consequences.** After a Stage 2 full refresh, rerun Stage 3 and then Stage 4.

### ADR-044 — Stage 5: structured XML first, content-based format detection
*2026-11-30 · Stage 5 · Accepted*

**Decision.** The document format is decided from the bytes (PDF/image/ZIP/OLE signatures, XML root and
namespace, specification identifier BT-24, embedded attachments, text-layer density), never from the
extension; a mismatch is reported. Whenever invoice XML exists (stand-alone UBL 2.1 / CII D16B, or embedded
in a ZUGFeRD/Factur-X PDF), it is the primary source and is read directly; PDF text and OCR are fallbacks or
cross-checks. In Factur-X, a disagreement between the XML and the visible text keeps the XML value, marks the
field `conflicting`, keeps the text value as an alternative and records a discrepancy. ZUGFeRD 1.0 is
recognised but not parsed.
**Consequences.** Structured values carry the highest confidence; layout-dependent text rules are needed
only for PDFs without XML.

### ADR-045 — Hardened parsing of untrusted documents
*2026-11-30 · Stage 5 · Accepted*

**Decision.** XML with DOCTYPE/ENTITY declarations is rejected before parsing; lxml runs without entity
resolution, network or DTD loading; size, element, attachment, page and line limits apply; symbolic links
are refused; encrypted PDFs are opened only with an empty user password; active PDF content is detected and
reported, never executed; archives are never unpacked; Tesseract runs as a separate process with a timeout.
The tree parsed securely is handed to the XSD validator so untrusted bytes are parsed once.
**Consequences.** Some legitimate files (password-protected PDFs, XML with an internal DTD) are rejected with
a reason instead of being processed.

### ADR-046 — XSD validation only; no conformance claim
*2026-11-30 · Stage 5 · Accepted*

**Decision.** XML is validated against the official OASIS UBL 2.1 and Factur-X 1.0 (CII D16B subset) XSDs
bundled with the BSD-licensed `factur-x` package; XRechnung CII is checked against the Factur-X EN 16931 XSD.
Schematron business rules and the KoSIT validator are not run. Results are stored per document as
`valid` / `invalid` / `not_available`.
**Consequences.** Stage 5 never claims XRechnung or EN 16931 conformance. Adding the KoSIT validator (Java)
would be a separate decision.

### ADR-047 — Provenance and rule-based confidence for every field
*2026-11-30 · Stage 5 · Accepted*

**Decision.** Every field is a `FieldValue` with method (xml, embedded_xml, pdf_text, ocr, llm, derived),
status (extracted, inferred, missing, invalid, uncertain, conflicting), confidence, validation status,
evidence (XPath or page + bounding box + snippet, OCR confidence) and alternatives. Confidence is a
documented rule (method prior × validation and status adjustments, capped by method and status), not a
calibrated probability.
**Consequences.** Downstream stages can filter by method, status and confidence; the confidence values
must not be read as probabilities.

### ADR-048 — Decimal validation that flags and never corrects; VAT rates by country
*2026-11-30 · Stage 5 · Accepted*

**Decision.** All financial checks use `Decimal` with configurable tolerances (0.01 for totals, per line and
per VAT rate). Allowed VAT rates come from a per-country table chosen by the supplier's country (German rates
are never assumed; DE 16 % / 5 % only for July–December 2020). Findings store stated value, computed value
and tolerance; extracted values are never changed. Findings use `stated_value` / `computed_value` rather than
expected/actual names so they cannot be confused with evaluation-label columns.
**Consequences.** Documents with errors still complete (`completed_with_warnings`); deciding what to do with
them is Stage 6's job.

### ADR-049 — Optional, grounded, redacted LLM assistance
*2026-11-30 · Stage 5 · Accepted*

**Decision.** LLM assistance is off by default (`--mock` / `--groq` enable it) and runs only for text
documents with missing or uncertain eligible fields; XML-sourced documents, IBANs and VAT IDs never go to it.
Text is redacted (IBAN, VAT ID, e-mail, phone) and truncated before sending. Suggestions must quote verbatim
evidence containing the value; accepted values only fill missing fields, as `uncertain` with confidence at
most 0.5, and never override deterministic values or validation results. A call limit, pacing and a circuit
breaker bound usage.
**Consequences.** The LLM can only add low-confidence values to gaps, which is safe but limits its benefit.

### ADR-050 — Synthetic samples from Stage 1 data; Tesseract and pypdfium2 for OCR
*2026-11-30 · Stage 5 · Accepted*

**Decision.** Stage 5 samples are generated from the Stage 1 operational tables (`data/raw/`, never the label
folder), reusing the Stage 1 UBL renderer; Factur-X PDFs are built with `factur-x`, visual PDFs with
reportlab (dev dependency only), scans by rendering and degrading those PDFs. Expected values live in a test
fixture the pipeline never reads. OCR calls the Tesseract program via subprocess (no `pytesseract`), and pages
are rendered with pypdfium2 so no Poppler installation is needed. Without Tesseract, scans get the status
`ocr_unavailable`.
**Consequences.** New runtime dependencies: lxml, pdfplumber, pypdf, pypdfium2, factur-x, Pillow (licences in
the Stage 5 architecture document). Tesseract is an optional system program.

## Stage 6 — Intelligent AP exception agent

### ADR-051 — Rule catalogue in configuration; deterministic decision precedence
*2026-12-01 · Stage 6 · Accepted*

**Decision.** Every control result is a `Finding` of a rule from a configurable catalogue (`AgentConfig.rules`:
severity, points, blocks approval, critical control, hard reject, supplier-correctable, e-mail template,
recommended action). The decision engine applies a fixed precedence: critical control → escalate; hard reject
→ reject; score ≥ `reject_at` with a supplier-correctable finding → reject; score ≥ `escalate_at` → escalate;
blocking finding or missing approval evidence → review; score ≥ `approve_below` → review; else approve. The
validator requires critical rules to be severity `critical` and blocking, and the thresholds to be ordered.
**Consequences.** Decisions are reproducible and explainable (rule name and reasons are stored); an invoice is
never approved while a blocking or critical finding exists, whatever its score. Points are expert defaults,
not calibrated.

### ADR-052 — Additive, capped risk score counted once per rule
*2026-12-01 · Stage 6 · Accepted*

**Decision.** Risk score = min(100, Σ points of distinct rules that fired); per-rule contributions are stored.
**Alternatives.** Weighted probabilities or a trained model — rejected: no outcome data to calibrate, and an
additive score can be explained line by line to an auditor. Counting each rule once stops an invoice with many
lines from inflating the score through one repeated problem.

### ADR-053 — Retrospective replay over the Stage 1 half-year
*2026-12-01 · Stage 6 · Accepted*

**Decision.** Duplicate detection and PO consumption only see invoices received before the invoice under review
(by received date, then invoice ID). Goods receipts, master data and payments use the snapshot. Stage 5
documents use a configurable processing date and see all recorded invoices and earlier processed documents;
`document_link_policy = link_exact_match` treats a document identical to a recorded invoice as that invoice.
**Consequences.** The first copy of a duplicate is never flagged as a duplicate of its later copy. A receipt
posted after the invoice arrived still matches (documented limitation).

### ADR-054 — Hash-chained, append-only audit log in DuckDB
*2026-12-01 · Stage 6 · Accepted*

**Decision.** Each assessment and human review is appended to `exception_agent.agent_audit_log` with
`record_hash = SHA-256(previous_hash | payload_hash | metadata)`; `verify_audit_chain` runs after every run and
on demand. No update/delete API exists; re-assessment appends. Payloads mask IBANs and contain no secrets.
A run is one transaction. Run IDs are made unique when two runs start in the same second.
**Consequences.** Tamper-evident, not tamper-proof (someone with file access can rebuild the chain; production
would anchor the last hash externally). A Stage 2 `--full-refresh` deletes the warehouse file, including the
audit log, like the Stage 3–5 schemas.

### ADR-055 — Behavioural indicators without scikit-learn
*2026-12-01 · Stage 6 · Accepted*

**Decision.** Anomaly indicators are deterministic statistics on the supplier's earlier invoices (robust z on
log amounts with ≥ 5 history, frequency spike, first invoice, round amount, weekend date). They are low-weight,
never block, and the weekend indicator scores 0 points (208 of 720 synthetic invoices are dated on weekends).
**Alternatives.** Isolation Forest / LOF via scikit-learn — rejected: 720 invoices from 120 suppliers are too
few to train and validate an unsupervised model credibly, there is no outcome data, and an opaque score would
weaken the explainable decision. No dependency added.

### ADR-056 — Potential duplicates need a real number variant, never reject
*2026-12-01 · Stage 6 · Accepted*

**Decision.** Exact duplicates (same supplier and all five business signals, or identical file) are hard
rejects. Potential duplicates (same number with other differences; same gross and date under another number;
number *variant* with the same gross; number extension with the same date) go to review. A variant is an
appended suffix, an adjacent transposition or an OCR confusable — not a single different digit.
**Context / disclosure.** An earlier version treated any one-character difference as similar and produced 22
false-positive pairs on consecutive invoice numbers with equal amounts; the rule was narrowed after inspecting
evaluation output. The change has a business reason (consecutive invoices often have equal amounts), but the
reported precision is therefore not from an untouched hold-out.

### ADR-057 — Ground-truth evaluation as a separate package
*2026-12-01 · Stage 6 · Accepted*

**Decision.** `transmutiq.evaluation` reads the stored operational assessments read-only and only then loads
labels through `transmutiq.config.data_access.load_evaluation_labels` (the only place allowed to name the label
files). The agent package never imports it (tested by source scan, a file-access spy during a run and a schema
check). Metrics: label-level recall per category; precision over (subject, category) finding pairs; planted vs
emergent and independent vs interacting breakdowns; invoice-level confusion matrix of the simulated decision.
Approval delays, rework loops and overdue invoices are reported as out of scope.
**Consequences.** Labels cannot leak into decisions; nothing from the evaluation is written to the warehouse.

### ADR-058 — LLM narrative after the decision; German drafts from templates; human review rules
*2026-12-01 · Stage 6 · Accepted*

**Decision.** The optional LLM (off/mock/groq) writes an advisory narrative after the decision from redacted
findings; the decision function has no LLM input. Supplier e-mails are deterministic German templates for seven
cases with English explanations, masked IBANs and status `draft_not_sent`; the agent package imports no mail or
HTTP library. Human reviews need a non-reserved reviewer ID, an override needs a reason, the agent assessment is
never changed, and approving over critical findings keeps them listed with the review
(`approved_simulated_with_open_critical_findings`).
**Consequences.** Works fully offline; drafts need human editing before any use.

### ADR-059 — Chatbot facts come only from whitelisted, read-only query templates
*2026-12-01 · Stage 7 · Accepted*

**Context.** The chatbot must answer from the warehouse without any path for user text or LLM output to become
SQL, write data or read the isolated ground truth.
**Decision.** `transmutiq.chatbot.query_templates` holds 27 constant `SELECT` templates, validated at import
(single statement, no write/DDL/file keywords, only `ALLOWED_TABLES`, placeholders = declared parameters). The
router picks templates by name; `ParamSpec` validates every value, which is bound as a named parameter. The
connection is `read_only` with `enable_external_access=false` and `lock_configuration=true`, so even a faulty
template could not write, attach or read files; queries are interrupted after 10 s and row-limited.
**Consequences.** Questions outside the templates cannot be answered (by design). New question types need a
reviewed template. Bank details and employee names are not selected by any template.

### ADR-060 — Deterministic language handling and rule-based intents; the LLM is optional and validated
*2026-12-01 · Stage 7 · Accepted*

**Decision.** Language detection uses German/English marker scores; a UI/CLI choice locks the language,
otherwise the first clear message sets it and only an explicit request changes it. Intents come from weighted
bilingual patterns with a priority tie-break. Groq (or the mock provider) is used only (a) for `unknown_intent`,
where its evidence and references must occur verbatim in the message, and (b) to reword the deterministic
answer, accepted only if it introduces no number/date/identifier, keeps all identifiers and the simulated
notice and keeps the language. Without a key the mode is `off`.
**Consequences.** Fully offline and reproducible; paraphrases far from the patterns fall back to the help text
unless Groq is enabled. Live Groq was not exercised in Stage 7 (blocked in the build environment).

### ADR-061 — Reference date defaults to the warehouse snapshot
*2026-12-01 · Stage 7 · Accepted*

**Context.** The synthetic history ends on 30.06.2026; using today's date would make every open invoice overdue
and every approval months old.
**Decision.** Overdue and waiting-time calculations use an injectable date provider; by default the chatbot reads
`silver.company.snapshot_date`. The date is printed in every date-dependent answer; `--reference-date` overrides.
**Consequences.** Deterministic tests and plausible answers; users must not read the answers as "today".

### ADR-062 — Payment-status rules and simulated-decision labelling
*2026-12-01 · Stage 7 · Accepted*

**Decision.** Paid (status or payment date) beats everything and is never overdue; recorded rejections are "not
payable"; overdue = unpaid, not rejected, no payment date, due before the reference date; a scheduled payment
quotes a date only from a payment record with status `scheduled` and says it is planned, not confirmed; a due date
is never called a payment date. Stage 6 outcomes are always shown as simulated recommendations and kept separate
from operational statuses; a question about a rejection that is not recorded says so.
**Consequences.** Answers never promise payments; the chatbot never overrides or reinterprets Stage 6 decisions.

### ADR-063 — Minimal Streamlit entry point now, dashboard in Stage 8
*2026-12-01 · Stage 7 · Accepted*

**Decision.** `app/streamlit_app.py` is a small landing page and `app/pages/1_Invoice_Assistant.py` the chatbot
page (component `app/components/chat.py`). Stage 8 extends this app instead of creating a second one.
**Consequences.** `streamlit run app/streamlit_app.py` works now; Stage 8 adds pages to the same app.

### ADR-064 — Stage 5 sample reproducibility test independent of the zlib build
*2026-12-01 · Stage 7 · Accepted*

**Context.** The Stage 7 baseline run (Python 3.13 with zlib-ng 1.3.1) failed
`test_sample_generation_is_reproducible`: the two regenerated digital PDFs differed in bytes from the committed
samples. Decompressing them showed identical content streams; only the Flate-compressed bytes (and the derived
`/Length` and xref offsets) differ between zlib builds.
**Decision.** XML samples are still compared byte for byte; for the PDFs the test first compares bytes and, only
if they differ, compares the decompressed content streams plus the PDF structure outside the streams (lengths and
xref offsets removed), requiring at least one stream. No generator code or committed sample changed.
**Consequences.** The test still detects any change in sample content or structure, but no longer depends on the
compressor implementation of the machine running it.

### ADR-065 — German label patterns tolerate OCR umlaut variants
*2026-12-01 · Stage 5 fix (after Stage 7) · Accepted*

**Context.** On the owner's Windows machine (Tesseract 5.5.3, `deu.traineddata` from the tessdata repository) the
real-OCR test on `scanned_de.pdf` failed: Tesseract read `Fällig am: 27.01.2025` as `Fallig am: 27.01.2025`, so
the due date was not extracted. Tesseract 5.3.4 in the Linux build container reads the umlaut correctly.
**Decision.** The due-date label (`Fällig`, `Fälligkeitsdatum`), the language hint and the recipient labels
(`…empfänger`) accept `ä`, `ae`, `a` and the accented OCR confusions `á à é è`. A label without the vowel
(`Fllig`) or a different word (`Fall am`) still does not match.
**Consequences.** Same extraction on both Tesseract versions; covered by new text-rule tests. The Windows OCR
test itself has to be re-run by the owner (not executable in the build container).

### ADR-066 — Stage 8 application as a package with st.navigation and a service layer
*2026-12-01 · Stage 8 · Accepted*

**Decision.** The application lives in `src/transmutiq/app/` (entry `main.py`): `navigation.py` builds an
`st.navigation` menu of 8 pages in 4 sections; page modules are in `views/` (not `pages/`, to avoid Streamlit's
automatic multipage discovery); pages call `services/` which wrap the existing Stage 2–8 modules and constant
read-only SQL. `app/streamlit_app.py` (ADR-063) is now a launcher; the Stage 7 chat component moved to
`transmutiq.app.components.chat` with a compatibility import at the old path. `.streamlit/config.toml` sets the
theme and disables usage statistics (offline).
**Consequences.** Testable pages (each `render(ctx)` runs under `streamlit.testing`), no duplicated business logic,
one app for Stage 9 to polish. No new dependency.

### ADR-067 — Simulation reuses Stage 4 assumptions and replays Stage 5/6 outcomes per invoice
*2026-12-01 · Stage 8 · Accepted*

**Decision.** `transmutiq.simulation` measures baseline work per invoice from recorded manual events, e-mails and
tickets (Stage 4 effort-pool definitions) and prices it with the Stage 4 minutes; the assisted scenario uses each
invoice's format (Stage 5 capture route) and actual Stage 6 decision, findings and drafts, plus documented
assisted-processing assumptions (review minutes, field checks, effect of drafts, chatbot deflection, exception
effort reduction). Approval administration and approvers' decisions are unchanged. Costs default to the Stage 4
implementation/recurring costs of OPP-01..07.
**Consequences.** Stage 4 and Stage 8 agree on minutes and costs; every metric is tagged measured / estimated /
derived; the default result is honest (no payback at 40 invoices/month; break-even ≈ 707/month).

### ADR-068 — Capacity, realizable savings and potential avoidance kept apart; accuracy without labels
*2026-12-01 · Stage 8 · Accepted*

**Decision.** Released capacity (hours × cost) is not cash; realizable savings apply the Stage 4 factor; the value
of baseline-paid duplicates the agent flags is reported as *potential cost avoidance* and excluded from ROI.
Processing accuracy is computed from operational records only (downstream payment problems), counting a problem as
prevented only when the agent withheld approval with a pre-payment blocking finding (payment-history and anomaly
findings excluded). No evaluation labels are used anywhere in the app or simulation.
**Consequences.** No double counting and no label leakage; accuracy is a proxy, documented as such.

### ADR-069 — Append-only simulation runs and deterministic results
*2026-12-01 · Stage 8 · Accepted*

**Decision.** Results depend only on the measured inputs (dataset fingerprint) and the configuration (config
hash); the metrics signature proves identical results. Runs are saved only on an explicit action (button / CLI)
into schema `simulation` and `exports/simulation/`; an existing run ID is refused, nothing is updated or deleted.
**Consequences.** Reproducible comparisons of saved and current assumptions; history is preserved.

### ADR-070 — Optional Power BI layer next to the existing exports
*2026-12-01 · Stage 8 · Accepted*

**Decision.** `scripts/export_powerbi.py` writes Stage 3/6/8 datasets into the existing `exports/csv|parquet|powerbi`
folders with its own manifest (so the Stage 2/4 stale-file cleanup never touches them), a cross-stage semantic
model, DAX measures marked [actual]/[estimate], a dashboard specification and import notes. Only approved
analytical data; no Bronze/Silver, bank details, labels or credentials (tested).
**Consequences.** Power BI stays optional; files are generated, git-ignored and documented in
docs/powerbi/POWER_BI_INTEGRATION.md. Not tested in Power BI Desktop.

### ADR-071 — MIT licence for the project code; pm4py stays AGPL-3.0
*2026-12-01 · Stage 9 · Accepted*

**Context.** The repository is public for portfolio use. pm4py, a runtime dependency, is AGPL-3.0 (ADR-032). The
repository contains only TransmutIQ's own source code, and no third-party code is vendored.
**Decision.** License the project's own code under **MIT** (copyright Neel Munshi). LICENSE carries a
third-party notice: whoever distributes TransmutIQ together with pm4py, or offers it as a network service, must meet
pm4py's AGPL-3.0 obligations for that combined work. MIT is compatible with being combined into AGPL works. The
alternative, AGPL for everything, was rejected because it would restrict reuse of the parts that do not depend
on pm4py. This is an engineering decision, not legal advice; review it before any commercial use.
**Consequences.** `LICENSE` added; README and the licence tables point to this ADR.

### ADR-072 — One offline demo command that never depends on a previous database
*2026-12-01 · Stage 9 · Accepted*

**Decision.** `scripts/run_demo.py` runs the existing stage CLIs in order: pipeline `--full-refresh`, discovery
`--mock`, prioritisation, documents `--llm off`, agent `run --full-refresh`, simulation, Power BI export. It forces
`LLM_MODE=mock` and strips Groq/Databricks credentials from child processes. `--regenerate-data` regenerates the
synthetic data with seed 42 first, and `--launch` starts Streamlit. Windows wrappers: `run_demo.bat`,
`setup_windows.ps1`, `run_tests.bat`; `run_app.bat`/`.sh` call the demo builder when the database is missing.
**Consequences.** A clean clone on Python 3.11 rebuilt everything in 53 s; the regenerated data matched the
committed files byte for byte, and the simulation metrics signature (`09cad5ac50dfd810`) matched the main
workspace. CI runs the demo and checks that no tracked file changes.

### ADR-073 — CI on tested versions only; correctness-focused lint
*2026-12-01 · Stage 9 · Accepted*

**Decision.** GitHub Actions `tests.yml` runs on Ubuntu with Python 3.11 and 3.13 and on Windows with 3.11, the
combinations actually run before. Steps: install, `pip check`, compile, ruff, secret scan, pytest, demo build,
repository-integrity check. `security.yml` runs pip-audit and the secret scan, also weekly. No secrets and no
deployment workflow. Ruff enforces `E4, E7, E9, F, B` only. Style rules would churn working code, and `B905`
(`zip(strict=)`) would change runtime behaviour. Type checking (mypy: 221 findings) is reported, not enforced.
The untested Python 3.12 classifier was removed. Version set to 1.0.0; `requirements.txt` (runtime) and
`requirements-dev.txt` mirror `pyproject.toml`, and a test enforces this.
**Consequences.** The first CI run (`a009934`) passed on all three jobs and the security workflow.

### ADR-074 — Diagrams as Mermaid sources; screenshots captured by script
*2026-12-01 · Stage 9 · Accepted*

**Decision.** Architecture diagrams are Mermaid files in `docs/architecture/diagrams/`, embedded verbatim in
`SYSTEM_ARCHITECTURE.md` (a test enforces this) and exported to SVG/PNG with mermaid-cli. The 15 gallery
screenshots are captured from the running app by `scripts/capture_screenshots.py` (Playwright, which is not a
project dependency) on the demo data, with no review submitted. They replace the 8 Stage 8 captures. The business
impact charts are generated from the engine by `scripts/generate_business_impact_report.py`, and a test checks the
report against `metrics.json`.
**Consequences.** Documentation figures can be regenerated and checked. The screenshot review found two real
issues, both fixed: an unmasked IBAN in the evidence column, and a visible "Deploy" toolbar entry.

### ADR-075 — Power BI primary keys verified at export; documentation consolidated
*2026-12-01 · Stage 9 · Accepted*

**Decision.** `export_service.PRIMARY_KEYS` documents the key of every table in the semantic model. The Stage 8
datasets are checked for uniqueness and nulls at export (`primary_key_verified`). `agent_findings` now exports its
`finding_id`, because invoice + rule is not unique when a rule fires per line item. The model JSON gains
`primary_keys` and `foreign_keys`. The guide moved to `docs/guides/POWER_BI_GUIDE.md`, and the old path is a pointer.
**Consequences.** All ten Stage 8 keys were verified on the demo export. Still no `.pbix` and no test in Power BI Desktop.

### ADR-076 — Re-running setup or the demo never destroys user data
*2026-12-01 · Stage 10 · Accepted*

**Context.** In Stage 9, `setup_windows.ps1` ran `run_demo.py` on every invocation. That deletes and rebuilds the
warehouse, which silently discarded saved simulation runs and human reviews on a re-run.
**Decision.** `setup_windows.ps1` creates `.env` only if it is missing, reuses `.venv`, and builds the demo warehouse
only if `data/transmutiq.duckdb` is missing (`-RebuildDemo` forces it, `-SkipDemo` skips it). It reports the
Python version it uses, ends every failure with a recovery hint, and works from any working directory.
`run_demo.py` copies an existing warehouse to `data/backups/` before rebuilding and keeps the newest five
(`--no-backup` opts out). The `.bat` launchers check for `.venv` and the installed package and point to setup.
**Consequences.** Setup is idempotent, as verified by the Windows CI job: the `.env` edit and the warehouse hash
survive a re-run. `data/backups/` is git-ignored.

### ADR-077 — Reproducibility manifest, tested constraints and a reference build
*2026-12-01 · Stage 10 · Accepted*

**Decision.** `scripts/build_reproducibility_manifest.py` (the last step of every demo build) records the commit,
Python and platform, the installed versions of the declared packages, seed, configured and effective LLM mode (key
presence only), the SHA-256 of the synthetic-data manifest, warehouse row counts, the latest simulation's metrics
signature, and size + SHA-256 of every export. The project keeps version ranges as the install contract;
`constraints/py311-tested.txt` and `constraints/py313-tested.txt` hold the exact versions of the fresh-clone
verification for optional `-c` use. `docs/reproducibility/` holds the reference manifest and its explanation.
**Consequences.** A build can be compared with the reference by one value (metrics signature `09cad5ac50dfd810`)
plus row counts. The same signature was obtained on Linux 3.11 and 3.13, offline, and on Windows CI.

### ADR-078 — Windows verification: scripts executed in CI, desktop run still owner-verified
*2026-12-01 · Stage 10 · Accepted*

**Decision.** A `windows-setup` CI job on `windows-latest` executes `setup_windows.ps1` (first run, idempotent re-run,
`-RebuildDemo`), `run_tests.bat`, a Streamlit start that serves all eight pages, and the offline chatbot. The
documentation separates CI-verified behaviour (Windows Server runner, Python 3.11.9, without Graphviz/Tesseract)
from the owner's desktop runs (Windows 11, Python 3.11.3, Stage 8 suite). It does not claim a desktop run of the
Stage 9/10 scripts.
**Consequences.** The scripts are verified on real Windows in CI. A click-through on the owner's laptop stays a
listed manual check.

### ADR-079 — Licence review: MIT kept for project code; AGPL/GPL implications documented
*2026-12-01 · Stage 10 · Accepted*

**Decision.** A metadata-based inventory (`scripts/generate_dependency_inventory.py`,
`docs/DEPENDENCY_LICENSE_AUDIT.md`) found pm4py (AGPL-3.0-or-later), cvxopt (GPL-3.0-or-later, via pm4py),
python-stdnum (LGPL, via factur-x) and MPL-2.0 parts (certifi, tqdm). Everything else is permissive. MIT stays
the licence of the project's own source code. LICENSE and the audit state explicitly that MIT does not override
third-party licences and that distributing a bundle, or offering a modified version as a network service, carries
AGPL/GPL obligations for the combined work. No dependency was removed: all are used, and removing python-dotenv
would change nothing because pydantic-settings depends on it.
**Consequences.** An engineering reading, not legal advice. Commercial closed-source use would need pm4py's
commercial licence or a replacement for the process-mining module.

### ADR-080 — Keep the published v1.0.0; release Stage 10 as v1.0.1
*2026-12-01 · Stage 10 · Accepted*

**Context.** After Stage 9, the owner published the GitHub release `v1.0.0` (a lightweight tag on `1d6db04`, the
last code commit verified by CI; it excludes the documentation-only commit `7b03e23`). That was correct for the
Stage 9 state.
**Decision.** Do not move, delete or re-create `v1.0.0`, because moving a published tag would rewrite what users
downloaded. Stage 10 changes code (setup scripts, demo backups, the manifest, chatbot error handling), so it is a
patch release: version **1.0.1** in `pyproject.toml` and `transmutiq.__version__`, a CHANGELOG entry, and a tag
`v1.0.1` on the final Stage 10 commit after green CI.
**Consequences.** If the session cannot push tags or create releases, the exact manual steps are in
`docs/FINAL_RELEASE_CHECKLIST.md`.

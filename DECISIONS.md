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

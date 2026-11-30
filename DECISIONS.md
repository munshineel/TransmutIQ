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

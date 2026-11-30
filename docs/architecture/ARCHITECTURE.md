# TransmutIQ Architecture

Status: Stages 0–3 implemented. Components marked *(planned)* do not exist yet.

## Closed-loop flow

```
               ┌──────────────────────────────────────────────────────────────┐
               │                      LAYER 1 — DATA PLATFORM                 │
 synthetic ──▶ │ data/raw ──▶ Bronze ──▶ Silver ──▶ Gold (SQL)  ──▶ exports/   │
 generator     │            (DuckDB + Parquet)        (Stage 2, implemented)  │
 (Stage 0/1)   └───────────────┬───────────────────────────┬──────────────────┘
                               │                           │
               ┌───────────────▼─────────────┐   ┌─────────▼──────────────────┐
               │ LAYER 2 — DISCOVER (St. 3)  │   │ LAYER 3 — PRIORITIZE (4)   │
               │ LLM event extraction        │──▶│ opportunity scoring, ROI,  │
               │ pm4py process mining        │   │ payback, ranked backlog    │
               └─────────────────────────────┘   └─────────┬──────────────────┘
                                                           │
               ┌───────────────────────────────────────────▼──────────────────┐
               │ LAYER 4 — AUTOMATE                                           │
               │ A. document intelligence (5)  B. exception agent (6)         │
               │ C. DE/EN invoice-status chatbot (7)                          │
               └───────────────────────────────────────────┬──────────────────┘
                                                           │
               ┌───────────────────────────────────────────▼──────────────────┐
               │ BUSINESS IMPACT (8): baseline vs assisted on same workload,  │
               │ scored against data/ground_truth → Streamlit dashboard       │
               └──────────────────────────────────────────────────────────────┘
```

## Package map (`src/transmutiq/`)

| Package | Stage | Status |
|---|---|---|
| `config` | 0 | Implemented: typed settings, logging with secret redaction; `data_access` names protected label locations (Stage 2) |
| `integrations` | 0 | Implemented: `LLMProvider`, `GroqProvider` (strict structured outputs since Stage 3), `MockLLMProvider` |
| `data_generation` | 0 → 1 | Initial generator implemented; full scale in Stage 1 |
| `data_platform` | 2 | Implemented: Bronze/Silver/Gold pipeline, quality checks, exports ([details](STAGE_2_DATA_PLATFORM.md)) |
| `discovery` | 3 | Implemented: Groq or rule-based event extraction, validation, pm4py discovery, Gold in `sql/discovery`, charts and exports ([details](STAGE_3_PROCESS_DISCOVERY.md)) |
| `prioritization` | 4 | Planned |
| `document_intelligence` | 5 | Planned |
| `agents` | 6 | Planned |
| `chatbot` | 7 | Planned |
| `simulation` | 8 | Planned |

## LLM provider

```
caller ──▶ LLMProvider.complete / complete_structured(schema)
              │
              ├── GroqProvider  (LLM_MODE=groq, or auto with key)
              │     retries: rate limit (honours retry-after) / 5xx / timeouts
              │     exponential back-off with jitter, then fallback model
              │     non-retryable (401/400): fail fast, message never contains the key
              │
              └── MockLLMProvider (LLM_MODE=mock, or auto without key)
                    deterministic SHA-256 based output, canned responses,
                    schema-valid objects for structured calls
   structured output → Pydantic validation → one repair attempt → error
```

Guardrail for later stages: LLM output is advisory. Financial controls are
deterministic and an LLM can never override a failed control.

## Data contracts (Stage 0)

Operational records (`data/raw/stage0/`): `suppliers`, `purchase_orders`,
`goods_receipts`, `invoices`, `process_events` (+ `manifest.json` with seed,
counts and SHA-256 per file).
Ground truth (`data/ground_truth/stage0/`): `ground_truth_labels` (+ manifest).
Process events use `case_id = invoice_id`, i.e. an invoice-centric event log
ready for pm4py (`case:concept:name`, `concept:name`, `time:timestamp`,
`org:resource` mappings in Stage 3).

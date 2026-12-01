# TransmutIQ — System Architecture

*Stage 9 · verified against the code on 2026-12-01 · all data synthetic (fictional NordWerk GmbH).*

The diagrams below show implemented functionality only. Their Mermaid sources are in [`diagrams/`](diagrams/) and render independently (GitHub renders the blocks below; `mmdc -i file.mmd -o file.svg` with [`@mermaid-js/mermaid-cli`](https://github.com/mermaid-js/mermaid-cli) regenerates the exports). SVG and PNG exports were rendered with mermaid-cli and headless Chrome on 2026-12-01.

| Diagram | Source | SVG | PNG |
|---|---|---|---|
| Complete system architecture | [01_system_architecture.mmd](diagrams/01_system_architecture.mmd) | [svg](diagrams/01_system_architecture.svg) | [png](diagrams/01_system_architecture.png) |
| Data architecture | [02_data_architecture.mmd](diagrams/02_data_architecture.mmd) | [svg](diagrams/02_data_architecture.svg) | [png](diagrams/02_data_architecture.png) |
| AI architecture | [03_ai_architecture.mmd](diagrams/03_ai_architecture.mmd) | [svg](diagrams/03_ai_architecture.svg) | [png](diagrams/03_ai_architecture.png) |
| Invoice processing journey | [04_invoice_processing.mmd](diagrams/04_invoice_processing.mmd) | [svg](diagrams/04_invoice_processing.svg) | [png](diagrams/04_invoice_processing.png) |
| Deployment architecture | [05_deployment.mmd](diagrams/05_deployment.mmd) | [svg](diagrams/05_deployment.svg) | [png](diagrams/05_deployment.png) |
| Application navigation | [06_app_navigation.mmd](diagrams/06_app_navigation.mmd) | [svg](diagrams/06_app_navigation.svg) | [png](diagrams/06_app_navigation.png) |

## Component map

| Layer | Package / location | Entry point | Main outputs |
|---|---|---|---|
| Synthetic data | `src/transmutiq/data_generation/stage1/` | `scripts/generate_synthetic_data.py` | `data/raw/`, `data/invoices/`, `data/ground_truth/` |
| Data platform | `src/transmutiq/data_platform/`, `sql/silver`, `sql/gold` | `scripts/run_data_pipeline.py` | `bronze`, `silver`, `gold`, `metadata` schemas; `exports/csv`, `exports/parquet`, `exports/powerbi` |
| LLM provider | `src/transmutiq/integrations/llm_provider.py` | settings `LLM_MODE`, `GROQ_API_KEY` | Groq or deterministic mock |
| Process discovery | `src/transmutiq/discovery/`, `sql/discovery` | `scripts/run_process_discovery.py` | `discovery` schema, Gold `process_*` marts, pm4py maps |
| Prioritization | `src/transmutiq/prioritization/`, `sql/prioritization` | `scripts/run_prioritization.py` | `prioritization` schema, Gold `automation_*` marts |
| Document intelligence | `src/transmutiq/document_intelligence/` | `scripts/process_invoice_documents.py` | `document_intelligence` schema, `exports/document_intelligence` |
| Exception agent + review | `src/transmutiq/agents/` | `scripts/run_exception_agent.py` | `exception_agent` schema (assessments, findings, drafts, reviews, audit log) |
| Evaluation (labels) | `src/transmutiq/evaluation/` | `scripts/evaluate_exception_agent.py` | precision / recall / F1 report |
| Chatbot | `src/transmutiq/chatbot/` | `scripts/run_chatbot.py`, app page | answers from read-only views |
| Simulation | `src/transmutiq/simulation/` | `scripts/run_simulation.py` | `simulation` schema, `exports/simulation/*.json` |
| Application | `src/transmutiq/app/` | `streamlit run src/transmutiq/app/main.py` | 8 pages |
| Demo mode | `scripts/run_demo.py` | `scripts/run_demo.bat` (Windows) | complete offline rebuild |
| Databricks (prepared) | `sql/databricks/` | manual, see [DATABRICKS_SETUP](../guides/DATABRICKS_SETUP.md) | untested |

## 1. Complete system architecture

Everything in this diagram is implemented and tested, except the Databricks node, which is a set of prepared SQL scripts that have never been run against a workspace. Groq is optional; every LLM step has a deterministic mock and the demo runs without a key. The evaluation labels in `data/ground_truth/` are read only by the separate Stage 6 evaluation (`scripts/evaluate_exception_agent.py`), never by the warehouse, agent, chatbot, simulation, app or exports.

```mermaid
flowchart LR
  subgraph SRC["Synthetic sources (fictional NordWerk GmbH, seed 42)"]
    GEN["Stage 1 generator<br/>data_generation"]
    RAW[("data/raw<br/>16 CSV/Parquet tables")]
    DOCS[("data/invoices<br/>XRechnung, ZUGFeRD, PDF, scans")]
    GT[("data/ground_truth<br/>evaluation labels only")]
  end
  subgraph WH["DuckDB warehouse (data/transmutiq.duckdb)"]
    BR["Bronze<br/>16 tables"] --> SI["Silver<br/>17 tables + validation"] --> GO["Gold<br/>60 tables (SQL)"]
    META["metadata<br/>runs, reconciliation, DQ"]
  end
  subgraph AI["LLM provider (integrations.llm_provider)"]
    GROQ["Groq API<br/>optional, key in .env"]
    MOCK["Deterministic mock<br/>default offline"]
  end
  subgraph INT["Intelligence modules"]
    DISC["Stage 3 process discovery<br/>event extraction + pm4py"]
    PRIO["Stage 4 prioritization<br/>scoring, ROI, payback"]
    DI["Stage 5 document intelligence<br/>XML / PDF / OCR"]
    AG["Stage 6 exception agent<br/>rules, risk, simulated decision"]
    HR["Human review<br/>override + audit chain"]
    CB["Stage 7 DE/EN chatbot<br/>parameterised read-only SQL"]
    SIM["Stage 8 before/after simulation<br/>append-only runs"]
  end
  subgraph OUT["Consumers"]
    APP["Streamlit app<br/>8 pages"]
    PBI["Power BI package<br/>CSV + Parquet + model + DAX"]
    DBX["Databricks SQL scripts<br/>prepared, not deployed"]
  end
  EVAL["Stage 6 evaluation<br/>precision / recall"]
  GEN --> RAW & DOCS & GT
  RAW --> BR
  BR -.-> META
  GO --> DISC & PRIO & AG & CB & SIM
  DOCS --> DI --> AG
  DISC --> PRIO
  AG --> HR
  AI -. "advisory only (Stages 3, 5, 6, 7)" .-> INT
  INT --> APP
  GO & AG & SIM --> PBI
  RAW -. same logic .-> DBX
  GT --> EVAL
  AG --> EVAL
```

Exports: [SVG](diagrams/01_system_architecture.svg) · [PNG](diagrams/01_system_architecture.png)

## 2. Data architecture

Medallion layers in one DuckDB file. Bronze keeps the source rows plus ingestion metadata; Silver types, cleans and conforms them and adds `invoice_validation`; Gold is built only with SQL files in `sql/gold/` (star schema, KPIs, exceptions) and extended by the Stage 3 and Stage 4 marts. Reconciliation against the SHA-256 manifest of `data/raw` and the data-quality rules write to the `metadata` schema. Table counts are from the demo warehouse built on 2026-12-01 (Bronze 16, Silver 17, Gold 60).

```mermaid
flowchart TB
  subgraph RAW["data/raw (operational sources, SHA-256 manifest)"]
    R1["suppliers · supplier_master_records"]
    R2["purchase_orders · purchase_order_line_items"]
    R3["goods_receipts · goods_receipt_line_items"]
    R4["invoices · invoice_line_items · payments · approvals"]
    R5["emails · support_tickets · process_events"]
    R6["company · departments · employees"]
  end
  subgraph BRONZE["Bronze: raw copy + ingestion metadata"]
    B["16 tables<br/>_ingested_at, _source_file, _row_hash"]
  end
  subgraph SILVER["Silver: typed, cleaned, conformed"]
    S["16 conformed tables<br/>types, trimmed text, normalised IBAN/VAT, currency"]
    SV["invoice_validation<br/>matching + rule flags per invoice"]
  end
  subgraph GOLD["Gold: analytics marts (SQL only)"]
    G1["Star schema<br/>fact_invoice · dim_supplier · dim_employee · dim_date"]
    G2["KPIs and finance<br/>ap_kpis · monthly_finance · monthly_payments"]
    G3["Exceptions and approvals<br/>invoice_exceptions · approval_performance"]
    G4["Process mining marts (Stage 3)<br/>process_event_log · variants · waiting times · bottlenecks"]
    G5["Automation marts (Stage 4)<br/>opportunity_scores · roi_comparison · payback"]
  end
  subgraph DQ["Data-quality controls (metadata schema)"]
    Q1["bronze_reconciliation<br/>row counts + hashes vs manifest"]
    Q2["data_quality_results<br/>not-null, unique, referential integrity, ranges"]
    Q3["pipeline_runs · pipeline_steps · ingestion_log"]
  end
  subgraph EXP["Exports"]
    E1["exports/csv · exports/parquet"]
    E2["exports/powerbi<br/>friendly CSV + model JSON + DAX"]
  end
  RAW --> B --> S --> SV
  S --> G1 & G2 & G3
  SV --> G1 & G3
  G1 --> G4 & G5
  B -.-> Q1
  S -.-> Q2
  G1 -.-> Q2
  B & S & G1 -.-> Q3
  GOLD --> E1 --> E2
```

Exports: [SVG](diagrams/02_data_architecture.svg) · [PNG](diagrams/02_data_architecture.png)

## 3. AI architecture

Every LLM use is narrow and validated. Stage 3 accepts an extracted event only if it passes the Pydantic schema and never invents a timestamp. In Stage 6 the decision is made by deterministic rules; the optional narrative is generated afterwards from redacted findings and is never read by the decision engine. The chatbot answers only through fixed, parameterised SQL templates against approved read-only views; the optional LLM may pick an intent when the rules fail or reword the answer, and both are rejected unless all numbers and identifiers match the database answer. All decisions are simulated; nothing pays an invoice or sends an e-mail.

```mermaid
flowchart TB
  subgraph PROV["LLM provider abstraction"]
    CFG["Settings: LLM_MODE auto / groq / mock<br/>GROQ_API_KEY from .env (SecretStr)"]
    GROQ["Groq chat completions<br/>JSON output, retries, rate limit"]
    MOCK["MockLLMProvider<br/>deterministic, offline"]
    CFG --> GROQ & MOCK
  end
  PYD["Pydantic schemas<br/>strict validation of every LLM answer"]
  subgraph S3["Stage 3: event extraction"]
    E1["E-mails / tickets"] --> E2["Rules or LLM extraction"] --> PYD
    PYD --> E3["Accepted events<br/>no invented timestamps"] --> E4["pm4py discovery"]
  end
  subgraph S6["Stage 6: exception agent"]
    A1["Deterministic checks<br/>supplier, IBAN, VAT, duplicates, PO/GR/3-way"]
    A2["Explainable risk score"]
    A3["Decision engine<br/>APPROVE_SIMULATED · FLAG_FOR_REVIEW<br/>REJECT_SIMULATED · ESCALATE_TO_HUMAN"]
    A4["Optional LLM narrative<br/>redacted input, never read by the decision"]
    A1 --> A2 --> A3 --> A4
  end
  subgraph HITL["Human in the loop"]
    H1["Review queue"] --> H2["Reviewer decision + reason<br/>override history"]
  end
  AUD[("Hash-chained audit log<br/>agent_audit_log")]
  subgraph S7["Stage 7: chatbot"]
    C1["Language + intent rules<br/>DE / EN"] --> C2["Entity extraction"] --> C3["Query router<br/>fixed SQL templates, bound parameters"]
    C3 --> C4[("Read-only DuckDB<br/>approved views")] --> C5["Deterministic answer"]
    C6["Optional LLM: intent fallback + rephrasing<br/>numbers/IDs must match"] -.-> C5
  end
  GROQ -. optional .-> E2 & A4 & C6
  MOCK -.-> E2 & A4 & C6
  A3 --> H1
  A3 & H2 --> AUD
```

Exports: [SVG](diagrams/03_ai_architecture.svg) · [PNG](diagrams/03_ai_architecture.png)

## 4. Invoice processing journey

The batch path is `scripts/process_invoice_documents.py` followed by `scripts/run_exception_agent.py run`; in the app the same code runs from the Invoice Intelligence page (one upload or sample) and the AI Exception Agent page (one invoice). Every decision except `APPROVE_SIMULATED` enters the human review queue; supplier-facing findings of non-approved invoices produce German e-mail drafts that are stored, never sent. Reviews and decisions are appended to a hash-chained audit log (`run_exception_agent.py verify-audit`).

```mermaid
flowchart LR
  U["Upload or sample<br/>.xml / .pdf / image"] --> V{"Upload checks<br/>type, size, empty,<br/>path, XXE-safe XML"}
  V -- rejected --> X["Error shown,<br/>nothing stored"]
  V -- ok --> D{"Format detection"}
  D --> X1["XRechnung UBL / CII<br/>lxml parser"]
  D --> X2["ZUGFeRD / Factur-X<br/>embedded XML"]
  D --> X3["Digital PDF<br/>pdfplumber text layer"]
  D --> X4["Scan / image<br/>Tesseract OCR if installed"]
  X1 & X2 & X3 & X4 --> F["Fields + line items<br/>provenance, confidence"]
  F --> VAL["Validation<br/>Decimal totals, VAT, dates,<br/>IBAN checksum, XSD"]
  VAL --> M["Matching<br/>supplier master, PO, goods receipt,<br/>three-way"]
  M --> R["Exception analysis<br/>duplicates, anomalies,<br/>risk contributions"]
  R --> DEC{"Simulated decision"}
  DEC -- low risk --> AP["APPROVE_SIMULATED"]
  DEC -- issues --> FL["FLAG_FOR_REVIEW"]
  DEC -- severe --> RJ["REJECT_SIMULATED"]
  DEC -- high risk --> ES["ESCALATE_TO_HUMAN"]
  FL & ES & RJ --> HR["Human review queue<br/>every non-approved decision<br/>confirm or override + reason"]
  FL & ES & RJ --> EM["German supplier e-mail draft<br/>supplier-facing findings, never sent"]
  AP & HR --> AUD[("Audit trail<br/>hash chain")]
```

Exports: [SVG](diagrams/04_invoice_processing.svg) · [PNG](diagrams/04_invoice_processing.png)

## 5. Deployment architecture

TransmutIQ is a local, single-user application. It was run on Linux (Python 3.11.18 and 3.13.18, build environment) and on the owner's Windows 11 laptop (Python 3.11.3). No cloud deployment exists. Groq, Power BI and Databricks are optional and never required for the demo; GitHub Actions workflows are defined in `.github/workflows/`.

```mermaid
flowchart TB
  subgraph PC["Windows 10/11 laptop (local, single user)"]
    subgraph VENV[".venv - Python 3.11 / 3.13"]
      APP["Streamlit server<br/>localhost:8501"]
      CLI["CLI scripts<br/>run_demo.py, pipeline, agent, simulation"]
      PKG["transmutiq package (src/)"]
    end
    DB[("data/transmutiq.duckdb<br/>local file, rebuilt by demo")]
    FILES[("data/raw · data/invoices<br/>committed synthetic data")]
    EXP[("exports/<br/>CSV, Parquet, Power BI package")]
    ENV[".env (not committed)<br/>optional GROQ_API_KEY"]
    BROWSER["Web browser"]
    TOOLS["Optional system tools<br/>Graphviz dot · Tesseract OCR"]
  end
  subgraph EXT["Optional external services (not required for the demo)"]
    GROQ["Groq API<br/>used only with a key"]
    PBI["Power BI Desktop<br/>imports exported files"]
    DBX["Databricks workspace<br/>SQL scripts prepared, untested"]
    GH["GitHub Actions<br/>tests + security workflows"]
  end
  BROWSER <--> APP
  APP & CLI --> PKG --> DB
  CLI --> FILES
  CLI --> EXP
  ENV -.-> PKG
  TOOLS -.-> PKG
  PKG -. HTTPS, optional .-> GROQ
  EXP -. manual import .-> PBI
  FILES -. manual upload .-> DBX
```

Exports: [SVG](diagrams/05_deployment.svg) · [PNG](diagrams/05_deployment.png)

## 6. Application navigation

Eight pages in four sidebar sections (`src/transmutiq/app/navigation.py`). Arrows between pages show which outputs one page reuses from another stage; navigation itself is free via the sidebar.

```mermaid
flowchart LR
  START(["streamlit run src/transmutiq/app/main.py"]) --> NAV["Sidebar navigation<br/>status: warehouse, LLM mode, synthetic data"]
  subgraph OV["Overview"]
    P1["Executive Overview"]
  end
  subgraph AN["Discover and prioritise"]
    P2["Process Discovery"]
    P3["Automation Opportunities"]
  end
  subgraph AU["Automate"]
    P4["Invoice Intelligence"]
    P5["AI Exception Agent"]
    P6["Invoice Chatbot"]
  end
  subgraph ME["Measure and govern"]
    P7["Business Impact"]
    P8["Data Platform"]
  end
  NAV --> P1 & P2 & P3 & P4 & P5 & P6 & P7 & P8
  P1 -. KPIs from .-> P2
  P2 -- bottlenecks feed scoring --> P3
  P4 -- extracted invoice --> P5
  P5 -- review queue, decisions --> P6
  P3 -- assumptions reused --> P7
  P5 -- agent outcomes --> P7
  P8 -- export Power BI package --> EXP[("exports/powerbi")]
```

Exports: [SVG](diagrams/06_app_navigation.svg) · [PNG](diagrams/06_app_navigation.png)

## Related documents

- Stage architecture notes: [STAGE_1](STAGE_1_DATA_MODEL.md) · [STAGE_2](STAGE_2_DATA_PLATFORM.md) · [STAGE_3](STAGE_3_PROCESS_DISCOVERY.md) · [STAGE_5](STAGE_5_DOCUMENT_INTELLIGENCE.md) · [STAGE_6](STAGE_6_EXCEPTION_AGENT.md) · [STAGE_7](STAGE_7_CHATBOT.md) · [STAGE_8](STAGE_8_BUSINESS_APPLICATION.md)
- Original design overview: [ARCHITECTURE.md](ARCHITECTURE.md)
- Decisions: [DECISIONS.md](../../DECISIONS.md)

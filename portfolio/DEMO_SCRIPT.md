# TransmutIQ — Live Demo Script (5–7 minutes)

All data is **synthetic** (fictional NordWerk GmbH). Agent decisions are **simulated** and the money figures are
**estimates**. Say this once at the start.

## Before the call (2 minutes, once)

```powershell
cd TransmutIQ
.venv\Scripts\activate
python scripts\run_demo.py          # offline rebuild, about 1 minute; no Groq key needed
python -m streamlit run src\transmutiq\app\main.py
```

Open http://localhost:8501 at 100 % browser zoom, 1600 px wide or more. Close other tabs. Keep this script open on a
second screen.

## Timeline

| Time | Page and actions | What to say |
|---|---|---|
| **0:00–0:40** | **Executive Overview** (opens by default). Point at the badges *Measured / Estimate / Derived / Simulated* and at the sidebar status (mock LLM, simulated decisions, Databricks not connected). | "NordWerk is a fictional manufacturer that processes 720 invoices over 18 months. The question is where AP time goes, what is worth automating, and how to automate safely before the 2027 e-invoicing mandate. Every number is tagged by how it was obtained." |
| **0:40–1:40** | Sidebar → **Process Discovery**. Show the KPIs (720 cases, 84 variants). Tab **Process map**: the directly-follows graph; move the *Hide edges below* slider. Tab **Waiting times & bottlenecks**: the bottleneck ranking. | "This is the real process, mined with pm4py from system events plus events an LLM extracted from e-mails and tickets. Here is the happy path; here are the clarification loops. The bottleneck rule is documented: median wait and share over a threshold, excluding contractual payment terms." |
| **1:40–2:20** | **Automation Opportunities**. Ranking chart (purchase-order matching first, score 72.4). Tab **Financial comparison**. | "Eight opportunities scored on measured volumes and effort. The ROI chart separates released capacity from cash; capacity is not money." |
| **2:20–3:20** | **Invoice Intelligence** → *…or choose a synthetic sample* → `xrechnung_cii_de.xml` → **Run extraction**. Scroll to *Extracted fields* (method, confidence, masked IBAN) and *Validation results*. | "Format detection is content-based. Each field has provenance and a confidence. The validation uses Decimal and flags, never corrects. Here it flags a 16 % VAT rate as unusual for Germany. Extraction never approves anything." |
| **3:20–4:40** | **AI Exception Agent** → Overview (72 % straight-through, 200 to review). Tab **Invoice investigation** → *Select an invoice*: type `INV-000341` → findings (duplicate, PO amount exhausted) → expand **✉️ duplicate_invoice** (the German draft, status `draft_not_sent`) → scroll to **Human review (simulated)**: explain the fields: an override (a decision different from the agent's) is refused without a reason. Do not submit, so the demo database stays clean. | "Sixty-six deterministic rules and an explainable risk score. A changed IBAN always goes to a human, never to an automatic rejection. The LLM may write a narrative afterwards but cannot influence the decision. The agent drafts the supplier e-mail in German; nothing is sent. Every assessment and review is appended to a hash-chained audit log." |
| **4:40–5:30** | **Invoice Chatbot**: type `Wie ist der Status der Rechnung INV-000341?`, then switch *Language* to English and ask `Which suppliers have the most exceptions?`. Open *Show underlying data*. | "The chatbot answers in German or English, but only through 27 fixed, parameterised read-only SQL templates. The LLM can at most reword, and the rewording is rejected if any number changes." |
| **5:30–6:30** | **Business Impact**: KPI cards (automation 0.3 % → 29.2 %, handling 27.7 → 9.2 min). Tab **Financial impact**. Optionally open *Simulation assumptions*, change *Hourly labour cost (EUR)* or *Volume multiplier (hypothetical)* and click **Apply assumptions**. | "Same workload before and after, with measured inputs and documented assumptions. And the honest part: at 40 invoices a month the net benefit is negative, minus 17,000 euros a year. Payback within three years needs about 700 invoices a month. At this size the case is about control quality: six duplicates were paid before, and 15 duplicates and 56 bank-detail anomalies are flagged now." |
| **6:30–7:00** | **Data Platform** → tab **Lineage**, then **Exports**. | "Underneath is a DuckDB medallion warehouse, rebuilt offline in a minute, with quality checks and a Power BI package. There are over a thousand tests, running in CI on Linux and Windows. Questions?" |

## If something goes wrong

- *Warehouse not built* message → run `python scripts\run_demo.py` and refresh.
- A page is slow the first time → pm4py renders on the first visit; wait a few seconds.
- Port busy → `python -m streamlit run src\transmutiq\app\main.py --server.port 8502`.
- Stop the app with **Ctrl+C** in PowerShell.

## Likely follow-up questions

See [TECHNICAL_INTERVIEW_PREPARATION.md](TECHNICAL_INTERVIEW_PREPARATION.md): Q22 (what the LLM cannot do),
Q29 (EN 16931 compliance), Q33 (IBAN changes), Q36 (agent quality), Q44 (negative ROI).

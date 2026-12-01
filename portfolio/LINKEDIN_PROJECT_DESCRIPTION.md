# LinkedIn — TransmutIQ

## Projects section

**Title:** TransmutIQ — AI-assisted Accounts Payable Transformation
**Associated with:** Personal portfolio project
**Link:** https://github.com/munshineel/TransmutIQ

**Description (≈ 1,300 characters):**
How would you modernise accounts payable at a mid-sized German manufacturer before the e-invoicing mandate of
2027/2028? TransmutIQ answers that end to end, on synthetic data for the fictional NordWerk GmbH.

• Discover: a DuckDB Bronze/Silver/Gold warehouse plus LLM-assisted event extraction (Groq, with a deterministic
offline mock) and pm4py process mining show where invoices really wait.
• Prioritise: 8 automation opportunities scored on measured volumes, with ROI and payback that keep capacity and
cash apart.
• Automate: XRechnung, ZUGFeRD and PDF extraction with provenance; an explainable exception agent (supplier, IBAN,
VAT, duplicates, PO / goods-receipt matching) with human review and a tamper-evident audit trail; a German/English
status chatbot that only runs parameterised, read-only SQL.
• Measure: a reproducible before/after simulation. At this small volume the honest result is a negative
business case. The value lies in control quality, not labour savings.

Stack: Python, SQL, DuckDB, Pydantic, pm4py, Groq, Streamlit, Plotly, pytest, GitHub Actions. More than 1,000
automated tests, an offline demo mode and full documentation.

Skills: Python · SQL · Data Engineering · Process Mining · LLM Engineering · Streamlit · Finance Transformation

## Short post (optional)

I just finished TransmutIQ, a portfolio project that takes accounts payable from "where does the time go?" to an
explainable exception agent with human review, all on synthetic data for a fictional German manufacturer.
My favourite lesson: the simulation said the business case is negative at 40 invoices a month, and I kept it.
Controls such as catching changed bank details matter more than minutes saved at that size.
Code, screenshots and architecture: https://github.com/munshineel/TransmutIQ

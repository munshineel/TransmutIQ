// TransmutIQ technical interview presentation - editable source.
// Rebuild from the repository root:
//   node portfolio/presentation/build_presentation.js
// Requires pptxgenjs (npm). Images come from docs/screenshots and docs/architecture/diagrams; all numbers are
// the synthetic demo results verified on 2026-12-01 (see docs/BUSINESS_IMPACT_REPORT.md).
// The theme helper (scripts/apply_theme.js of the pptx tooling) is optional: pass its path as the first argument.

const path = require("path");
const pptxgen = require("pptxgenjs");

const ROOT = path.resolve(__dirname, "..", "..");
const OUT = path.join(__dirname, "TransmutIQ_Technical_Presentation.pptx");
const IMG = (...p) => path.join(ROOT, ...p);
const SHOT = (n) => IMG("docs", "screenshots", n);

const THEME = {
  name: "TransmutIQ",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "111827", lt1: "FFFFFF", dk2: "14213D", lt2: "EEF2F8",
    accent1: "2563EB", accent2: "16A34A", accent3: "D97706", accent4: "DC2626",
    accent5: "64748B", accent6: "93C5FD", hlink: "2563EB", folHlink: "1E40AF",
  },
};
const HEX = THEME.colors;

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5 in
pres.author = "Neel Munshi";
pres.title = "TransmutIQ - Technical Presentation";
pres.subject = "AI-assisted accounts payable transformation (synthetic data)";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;

const FOOT = "TransmutIQ · fictional NordWerk GmbH · synthetic data · simulated decisions";

pres.defineSlideMaster({
  title: "TITLE_DARK",
  background: { color: C.text2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.8, y: 2.2, w: 11.7, h: 1.4, fontSize: 54, bold: true,
      color: C.background1, valign: "bottom", align: "left", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.8, y: 3.75, w: 11.7, h: 1.6, fontSize: 22,
      color: C.accent6, valign: "top", margin: 0 }, text: "" } },
  ],
});

pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: C.background1 },
  margin: [0.5, 0.6, 0.6, 0.6],
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.85, fontSize: 36, bold: true,
      color: C.text2, valign: "middle", align: "left", margin: 0 }, text: "" } },
    { text: { text: FOOT, options: { x: 0.6, y: 7.0, w: 9.5, h: 0.3, fontSize: 10, color: C.accent5, margin: 0 } } },
  ],
  slideNumber: { x: 12.2, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: C.accent5, align: "right" },
});

pres.defineSlideMaster({
  title: "CLOSING_DARK",
  background: { color: C.text2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.85, fontSize: 36, bold: true,
      color: C.background1, valign: "middle", align: "left", margin: 0 }, text: "" } },
    { text: { text: FOOT, options: { x: 0.6, y: 7.0, w: 9.5, h: 0.3, fontSize: 10, color: C.accent6, margin: 0 } } },
  ],
  slideNumber: { x: 12.2, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: C.accent6, align: "right" },
});

// ---------- helpers ----------
const shadow = () => ({ type: "outer", blur: 6, offset: 2, angle: 90, color: "000000", opacity: 0.12 });

function card(slide, x, y, w, h, fill = C.background2) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.12, fill: { color: fill }, line: { color: fill },
    shadow: shadow(), objectName: "card" });
}

function stat(slide, x, y, w, value, label, color = C.accent1) {
  card(slide, x, y, w, 1.55);
  slide.addText(value, { x: x + 0.25, y: y + 0.15, w: w - 0.5, h: 0.8, fontSize: 36, bold: true, color,
    fontFace: THEME.headFontFace, margin: 0, isTextBox: true, objectName: "stat value" });
  slide.addText(label, { x: x + 0.25, y: y + 0.95, w: w - 0.5, h: 0.5, fontSize: 13, color: C.text1, margin: 0,
    isTextBox: true, objectName: "stat label" });
}

function bullets(slide, items, opts) {
  slide.addText(items.map((t, i) => ({ text: t, options: { bullet: true, breakLine: i < items.length - 1 } })),
    { fontSize: 16, color: C.text1, paraSpaceAfter: 8, valign: "top", isTextBox: true, ...opts });
}

function picture(slide, file, x, y, w, ratio, name) {
  slide.addImage({ path: file, x, y, w, h: w / ratio, objectName: name, altText: name,
    shadow: shadow() });
}

function badge(slide, text, x, y, w, color) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h: 0.42, rectRadius: 0.2, fill: { color }, line: { color },
    objectName: "badge" });
  slide.addText(text, { x, y, w, h: 0.42, fontSize: 13, bold: true, color: C.background1, align: "center",
    valign: "middle", margin: 0, isTextBox: true });
}

function notes(slide, text) { slide.addNotes(text); }

// ---------- 1. Title ----------
pres.addSection({ title: "Introduction" });
let s = pres.addSlide({ masterName: "TITLE_DARK", sectionTitle: "Introduction" });
s.addText("TransmutIQ", { placeholder: "title" });
s.addText("AI-assisted accounts payable transformation: discover, prioritise, automate, measure\n" +
  "Neel Munshi · Technical presentation · December 2026", { placeholder: "body" });
s.addText("Portfolio project on synthetic data for the fictional NordWerk GmbH. Agent decisions are simulated; financial figures are estimates.",
  { x: 0.8, y: 6.3, w: 11.7, h: 0.6, fontSize: 13, color: C.accent6, italic: true, margin: 0, isTextBox: true });
notes(s, "Introduce TransmutIQ as an end-to-end AP transformation platform built in ten stages. Say up front that all data is synthetic, the company is fictional, decisions are simulated and money figures are estimates.");

// ---------- 2. Business problem ----------
pres.addSection({ title: "Problem and case" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Problem and case" });
s.addText("Accounts payable is still manual, slow and risky", { placeholder: "title" });
stat(s, 0.6, 1.5, 3.8, "27.7 min", "estimated manual handling per invoice (baseline)");
stat(s, 4.75, 1.5, 3.8, "99.7 %", "of invoices touched by a person (measured)", C.accent3);
stat(s, 8.9, 1.5, 3.8, "6", "duplicate invoices paid in the baseline (measured)", C.accent4);
bullets(s, [
  "Registration, supplier lookup, PO and goods-receipt matching and VAT checks are done by hand",
  "Clarification e-mails and \"where is my invoice?\" calls consume capacity",
  "Fraud and error risk: duplicates, changed bank details, wrong VAT",
  "German e-invoicing (§ 14, § 27 (38) UStG): receive since 2025, issue from 2027 (> EUR 800k turnover) and from 2028 for all",
], { x: 0.6, y: 3.45, w: 12.1, h: 3.3 });
notes(s, "Frame the problem the way a finance transformation consultant would: time, risk and a regulatory deadline. The three numbers are from the synthetic baseline; handling time is an estimate from Stage 4 minutes, the other two are counted.");

// ---------- 3. NordWerk case ----------
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Problem and case" });
s.addText("Case study: the fictional NordWerk GmbH", { placeholder: "title" });
const facts = [["720", "invoices"], ["120", "suppliers"], ["18", "months of history"], ["7,584", "process events"],
  ["283", "evaluation labels, kept separate"], ["seed 42", "byte-exact, reproducible"]];
facts.forEach(([v, l], i) => {
  const col = i % 3, row = Math.floor(i / 3);
  stat(s, 0.6 + col * 2.75, 1.5 + row * 1.85, 2.5, v, l, i === 4 ? C.accent3 : C.accent1);
});
card(s, 9.05, 1.5, 3.65, 3.4, C.background2);
s.addText([
  { text: "Why synthetic?", options: { bold: true, fontSize: 18, color: C.text2, breakLine: true } },
  { text: "Real AP data is confidential. A generator with planted errors (176 planted + 107 follow-on effects in 16 categories) allows honest precision/recall, because the labels never enter the pipeline.", options: { fontSize: 14, color: C.text1 } },
], { x: 9.3, y: 1.7, w: 3.15, h: 3.0, valign: "top", margin: 0, isTextBox: true });
s.addText("Bremen-based manufacturer, Accounts Payable team, EUR and GBP invoices, German and English suppliers",
  { x: 0.6, y: 5.35, w: 12.1, h: 0.5, fontSize: 14, color: C.accent5, italic: true, margin: 0, isTextBox: true });
notes(s, "Explain why the data is synthetic and why the ground truth is physically and programmatically separated: only the evaluation package may read data/ground_truth. That is what makes the agent's precision and recall meaningful, while still being an upper bound.");

// ---------- 4. Solution overview ----------
pres.addSection({ title: "Solution" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
s.addText("Four steps, each implemented as working software", { placeholder: "title" });
const steps = [
  ["1  Discover", "LLM/mock event extraction from e-mails and tickets + pm4py process mining", C.accent1],
  ["2  Prioritise", "8 opportunities scored on measured volumes; ROI, payback, scenarios", C.accent2],
  ["3  Automate", "E-invoice extraction, exception agent with human review, DE/EN chatbot", C.accent3],
  ["4  Measure", "Before/after simulation, measured vs estimated, reproducible runs", C.accent4],
];
steps.forEach(([t, d, col], i) => {
  const x = 0.6 + i * 3.1;
  card(s, x, 1.55, 2.85, 2.9);
  badge(s, t, x + 0.25, 1.8, 2.35, col);
  s.addText(d, { x: x + 0.25, y: 2.4, w: 2.35, h: 1.9, fontSize: 15, color: C.text1, valign: "top", margin: 0, isTextBox: true });
});
s.addText([
  { text: "Stack  ", options: { bold: true, color: C.text2 } },
  { text: "Python 3.11/3.13 · DuckDB + SQL · pandas · PyArrow · Pydantic · Groq (optional) · pm4py · lxml · pdfplumber · factur-x · Tesseract (optional) · Streamlit · Plotly · pytest · ruff · GitHub Actions", options: { color: C.text1 } },
], { x: 0.6, y: 4.85, w: 12.1, h: 0.9, fontSize: 15, valign: "top", margin: 0, isTextBox: true });
s.addText("Offline by default: every LLM step has a deterministic mock, so tests, CI and the demo need no key.",
  { x: 0.6, y: 5.85, w: 12.1, h: 0.5, fontSize: 14, italic: true, color: C.accent5, margin: 0, isTextBox: true });
notes(s, "Walk through the four steps. Mention that the same workload flows through all of them, so the measurement at the end refers to the automation actually built. Point out the offline-first design.");

// ---------- 5. Architecture ----------
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
s.addText("System architecture", { placeholder: "title" });
picture(s, IMG("docs", "architecture", "diagrams", "01_system_architecture.png"), 0.9, 1.4, 11.5, 1568 / 648, "System architecture diagram");
s.addText("Mermaid source: docs/architecture/diagrams/01_system_architecture.mmd · Databricks is prepared, not deployed",
  { x: 0.6, y: 6.35, w: 12.1, h: 0.4, fontSize: 12, color: C.accent5, margin: 0, isTextBox: true });
notes(s, "Left to right: synthetic sources, the DuckDB medallion warehouse, the intelligence modules, consumers. The LLM provider is advisory only. Ground truth only feeds the separate evaluation. Databricks is a set of prepared scripts, never executed.");

// ---------- 6. Data engineering ----------
pres.addSection({ title: "Discover and prioritise" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Discover and prioritise" });
s.addText("Data engineering: a DuckDB medallion warehouse", { placeholder: "title" });
const layers = [["Bronze", "16 tables", "All-VARCHAR landing, lineage columns, SHA-256 manifest reconciliation", C.accent5],
  ["Silver", "17 tables", "Typed and standardised; anomalies flagged, never corrected; invoice_validation", C.accent1],
  ["Gold", "60 tables", "SQL only: fact_invoice star schema, KPIs, process and automation marts", C.accent2]];
layers.forEach(([n, c, d, col], i) => {
  const x = 0.6 + i * 4.1;
  card(s, x, 1.5, 3.8, 2.6);
  badge(s, n, x + 0.25, 1.75, 1.5, col);
  s.addText(c, { x: x + 1.9, y: 1.75, w: 1.7, h: 0.42, fontSize: 16, bold: true, color: C.text2, valign: "middle", margin: 0, isTextBox: true });
  s.addText(d, { x: x + 0.25, y: 2.35, w: 3.3, h: 1.6, fontSize: 15, color: C.text1, valign: "top", margin: 0, isTextBox: true });
  if (i < 2) s.addShape(pres.shapes.RIGHT_ARROW, { x: x + 3.82, y: 2.6, w: 0.26, h: 0.35, fill: { color: C.accent5 }, line: { color: C.accent5 } });
});
bullets(s, [
  "ELT in one file: a full rebuild takes about 5 seconds; incremental runs by checksum and transform fingerprint",
  "Data-quality rules (not-null, unique, referential integrity, ranges) written to metadata.data_quality_results",
  "Ground truth never ingested: protected paths, read-only connections, file-open spies in tests",
  "Exports: CSV, Parquet and a Power BI package with verified primary keys",
], { x: 0.6, y: 4.45, w: 12.1, h: 2.4 });
notes(s, "Explain Bronze as strings so defects stay visible, Silver flags instead of fixing, Gold in SQL so it is reviewable and portable to Databricks. Mention DuckDB trade-off: single writer, perfect for a local analytical workload.");

// ---------- 7. Process mining ----------
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Discover and prioritise" });
s.addText("Process mining and bottleneck discovery", { placeholder: "title" });
picture(s, SHOT("03_directly_follows_graph.png"), 0.6, 1.4, 7.6, 1.6, "Directly-follows graph screenshot");
stat(s, 8.6, 1.4, 4.1, "7,711", "mining events (127 extracted from e-mails/tickets)");
stat(s, 8.6, 3.15, 4.1, "84 variants", "27 activities · top variant 38.5 % of cases", C.accent2);
bullets(s, [
  "LLM extraction never invents timestamps",
  "Bottleneck = documented rule, payment terms excluded",
  "Filters re-run pm4py live in the app",
], { x: 8.6, y: 4.9, w: 4.1, h: 1.9, fontSize: 15 });
notes(s, "The DFG comes from pm4py over the combined log. Explain timestamp quality and why waits driven by payment terms are not bottlenecks. Inductive Miner, Petri net and token replay are used for conformance and deviations.");

// ---------- 8. Prioritisation ----------
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Discover and prioritise" });
s.addText("Automation prioritisation and ROI", { placeholder: "title" });
const opps = ["Purchase order matching", "Invoice data extraction", "Supplier communication", "VAT validation",
  "Duplicate invoice detection", "Approval routing", "Goods receipt matching", "Invoice status inquiries"];
const scores = [72.4, 65.2, 56.6, 55.7, 51.5, 49.0, 45.9, 35.9];
s.addChart(pres.charts.BAR, [{ name: "Priority score", labels: opps.slice().reverse(), values: scores.slice().reverse() }], {
  x: 0.6, y: 1.4, w: 7.4, h: 5.3, barDir: "bar", showTitle: true, title: "Weighted priority score (0-100)",
  titleFontSize: 14, titleColor: HEX.dk2, titleFontFace: "+mj-lt",
  chartColors: [HEX.accent1], showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0.0", dataLabelFontSize: 11,
  dataLabelColor: HEX.dk1, dataLabelFontFace: "+mn-lt", catAxisLabelColor: HEX.dk1, catAxisLabelFontSize: 11,
  catAxisLabelFontFace: "+mn-lt", valAxisLabelColor: HEX.accent5, valAxisLabelFontSize: 10, valAxisLabelFontFace: "+mn-lt",
  valAxisMaxVal: 100, valGridLine: { color: "E5E7EB", size: 0.5 }, catGridLine: { style: "none" }, showLegend: false,
});
card(s, 8.4, 1.4, 4.3, 5.3);
s.addText([
  { text: "Capacity is not cash", options: { bold: true, fontSize: 18, color: C.text2, breakLine: true } },
  { text: "Measured metric library (SQL) + validated assumptions (Pydantic). Effort pools stop two opportunities claiming the same hours.", options: { fontSize: 14, color: C.text1, breakLine: true } },
  { text: " ", options: { fontSize: 8, breakLine: true } },
  { text: "Portfolio (base, estimate)", options: { bold: true, fontSize: 15, color: C.text2, breakLine: true } },
  { text: "121 h/year saved · EUR 130,000 implementation · first-year ROI −115 %", options: { fontSize: 14, color: C.accent4, breakLine: true } },
  { text: " ", options: { fontSize: 8, breakLine: true } },
  { text: "Released capacity × labour cost × realizable factor 0.5 = cash benefit; scenarios and weight sensitivity included.", options: { fontSize: 14, color: C.text1 } },
], { x: 8.65, y: 1.6, w: 3.8, h: 4.9, valign: "top", margin: 0, isTextBox: true });
notes(s, "Purchase order matching ranks first. Stress the separation of released capacity and realizable savings. The portfolio ROI is negative at NordWerk's volume; the project reports it instead of tuning assumptions.");

// ---------- 9. Document intelligence ----------
pres.addSection({ title: "Automate" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Automate" });
s.addText("German invoice document intelligence", { placeholder: "title" });
picture(s, SHOT("07_invoice_extraction_results.png"), 5.1, 1.4, 7.6, 1.6, "Invoice extraction results screenshot");
bullets(s, [
  "XRechnung UBL/CII and ZUGFeRD/Factur-X embedded XML, digital PDF, scans with optional Tesseract",
  "Content-based format detection; XXE-safe parsing; official XSDs",
  "Provenance and confidence for every field; IBANs masked",
  "Decimal validation flags, never corrects",
  "Structured XML is authoritative; PDF differences reported",
], { x: 0.6, y: 1.4, w: 4.2, h: 4.6, fontSize: 15 });
s.addText("No conformance claim: XSD only, no KoSIT Schematron, no invoice issuing.",
  { x: 0.6, y: 6.25, w: 12.1, h: 0.45, fontSize: 13, italic: true, color: C.accent4, margin: 0, isTextBox: true });
notes(s, "Show the extraction table: method, confidence, validation status and masked evidence. The 16 % VAT warning comes from the operational data. Be explicit that this is not certified e-invoicing software.");

// ---------- 10. Exception agent ----------
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Automate" });
s.addText("AI exception agent with human in the loop", { placeholder: "title" });
s.addChart(pres.charts.DOUGHNUT, [{ name: "Decisions", labels: ["APPROVE_SIMULATED", "FLAG_FOR_REVIEW", "ESCALATE_TO_HUMAN", "REJECT_SIMULATED"],
  values: [520, 137, 55, 8] }], {
  x: 0.6, y: 1.4, w: 4.6, h: 4.3, holeSize: 55, chartColors: [HEX.accent2, HEX.accent3, HEX.accent4, "7F1D1D"],
  showTitle: true, title: "Simulated decisions (720 invoices)", titleFontSize: 14, titleColor: HEX.dk2, titleFontFace: "+mj-lt",
  showValue: true, showPercent: false, dataLabelColor: HEX.lt1, dataLabelFontSize: 11, dataLabelFontFace: "+mn-lt",
  showLegend: true, legendPos: "b", legendFontSize: 10, legendColor: HEX.dk1, legendFontFace: "+mn-lt",
});
const prec = [["1", "Critical control failed (unknown supplier, changed IBAN)", "ESCALATE"],
  ["2", "Hard-reject rule (exact duplicate, unreadable)", "REJECT"],
  ["3", "Score ≥ 80 with supplier-correctable finding", "REJECT"],
  ["4", "Score ≥ 60", "ESCALATE"],
  ["5", "Blocking finding, missing evidence or score ≥ 20", "REVIEW"],
  ["6", "Otherwise", "APPROVE"]];
s.addTable([[{ text: "#", options: { bold: true, color: HEX.lt1, fill: { color: HEX.dk2 } } },
  { text: "Deterministic precedence (66 rules, capped risk score)", options: { bold: true, color: HEX.lt1, fill: { color: HEX.dk2 } } },
  { text: "Result", options: { bold: true, color: HEX.lt1, fill: { color: HEX.dk2 } } }],
  ...prec.map(r => r.map(t => ({ text: t })))], {
  x: 5.6, y: 1.4, w: 7.1, colW: [0.45, 5.15, 1.5], fontSize: 13, color: HEX.dk1, fontFace: "Calibri",
  border: { type: "solid", pt: 0.5, color: "D1D5DB" }, rowH: 0.42, fill: { color: HEX.lt1 },
});
bullets(s, [
  "Every non-approved decision → review queue; overrides need a reason",
  "Hash-chained audit log; German supplier e-mail drafts, never sent",
  "LLM narrative only after the decision; precision 0.99 / recall 1.0 on synthetic labels",
], { x: 5.6, y: 4.55, w: 7.1, h: 2.2, fontSize: 15 });
notes(s, "72.2 percent straight-through, 200 invoices to review, 55 escalated. Explain why a changed IBAN escalates rather than rejects (fraud pattern). The LLM can never approve or override. Evaluation is synthetic and therefore an upper bound.");

// ---------- 11. Chatbot ----------
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Automate" });
s.addText("German and English invoice chatbot", { placeholder: "title" });
picture(s, SHOT("11_invoice_chatbot.png"), 0.6, 1.4, 7.6, 1.6, "Invoice chatbot screenshot");
stat(s, 8.6, 1.4, 4.1, "27", "whitelisted, parameterised read-only SQL templates");
stat(s, 8.6, 3.15, 4.1, "12 intents", "status, payment, block reason, overdue, suppliers…", C.accent2);
bullets(s, [
  "No LLM-generated SQL, ever",
  "Optional LLM: intent fallback + rewording, rejected if any number or ID changes",
  "Unknown invoices and off-topic questions answered safely",
], { x: 8.6, y: 4.9, w: 4.1, h: 1.9, fontSize: 15 });
notes(s, "Demonstrate a German status question and an English supplier question. The facts always come from fixed SQL templates over approved views on a read-only connection; this is the main defence against prompt injection here.");

// ---------- 12. Business impact ----------
pres.addSection({ title: "Measure" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Measure" });
s.addText("Before/after business impact (estimates)", { placeholder: "title" });
const comps = ["Capture & supplier ID", "Validation & matching", "Exceptions", "Correspondence", "Status inquiries", "Approval admin"];
s.addChart(pres.charts.BAR, [
  { name: "Baseline (manual)", labels: comps, values: [73.6, 167.8, 54.0, 33.2, 12.0, 9.2] },
  { name: "TransmutIQ-assisted", labels: comps, values: [13.4, 41.8, 32.4, 21.4, 6.0, 9.2] },
], {
  x: 0.6, y: 1.4, w: 7.6, h: 5.3, barDir: "col", barGrouping: "clustered", showTitle: true,
  title: "Manual hours by component, 18 months", titleFontSize: 14, titleColor: HEX.dk2, titleFontFace: "+mj-lt",
  chartColors: [HEX.accent5, HEX.accent1], showValue: false, catAxisLabelColor: HEX.dk1, catAxisLabelFontSize: 10,
  catAxisLabelFontFace: "+mn-lt", valAxisLabelColor: HEX.accent5, valAxisLabelFontSize: 10, valAxisLabelFontFace: "+mn-lt",
  valGridLine: { color: "E5E7EB", size: 0.5 }, catGridLine: { style: "none" }, showLegend: true, legendPos: "t",
  legendFontSize: 11, legendColor: HEX.dk1, legendFontFace: "+mn-lt",
});
stat(s, 8.6, 1.4, 4.1, "0.3 % → 29.2 %", "automation rate (measured → derived)");
stat(s, 8.6, 3.1, 4.1, "−EUR 17,116", "net annual benefit at 40 invoices/month", C.accent4);
stat(s, 8.6, 4.8, 4.1, "≈ 707 / month", "volume needed for payback within 36 months", C.accent3);
notes(s, "Handling time falls from 27.7 to 9.2 minutes per invoice, 150 hours a year. But the honest result is negative at this volume: realizable savings of 3,384 euros against 20,500 recurring cost. The value at this size is control quality: 15 duplicates and 56 bank-detail anomalies flagged before payment, 6 duplicates paid in the baseline. Cost avoidance of about 33,000 euros is shown separately and never included in ROI.");

// ---------- 13. Streamlit demo ----------
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Measure" });
s.addText("Streamlit application: eight working pages", { placeholder: "title" });
[["01_executive_overview.png", "Executive Overview"], ["08_exception_agent.png", "AI Exception Agent"],
 ["12_business_impact.png", "Business Impact"], ["14_data_platform.png", "Data Platform"]].forEach(([f, cap], i) => {
  const col = i % 2, row = Math.floor(i / 2);
  const x = 0.6 + col * 6.2, y = 1.35 + row * 2.6;
  picture(s, SHOT(f), x, y, 3.6, 1.6, cap);
  s.addText(cap, { x: x + 3.8, y: y + 0.1, w: 1.95, h: 0.5, fontSize: 16, bold: true, color: C.text2, margin: 0, isTextBox: true });
});
s.addText("Real screenshots captured from the running app on 2026-12-01 · run python scripts/run_demo.py --launch for the live version",
  { x: 0.6, y: 6.45, w: 12.1, h: 0.4, fontSize: 12, color: C.accent5, margin: 0, isTextBox: true });
notes(s, "If time allows, switch to the live app and follow portfolio/DEMO_SCRIPT.md. The four screenshots show the overview with measured/estimate badges, the agent dashboard, the business impact page and the data platform with lineage and exports.");

// ---------- 14. Challenges and decisions ----------
pres.addSection({ title: "Close" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Close" });
s.addText("Technical challenges and engineering decisions", { placeholder: "title" });
const rows = [
  ["LLM without losing determinism", "Provider abstraction + deterministic mock; LLM advisory and schema-validated"],
  ["Prompt injection and data leakage", "No LLM SQL or decisions; redaction; grounded rewording only"],
  ["Honest evaluation", "Ground truth separated physically and in code; 60 isolation tests"],
  ["Windows byte drift (CRLF)", ".gitattributes data/** -text; SHA-256 manifest"],
  ["Groq free-tier limits", "Bounded samples, cache, mock for full runs"],
  ["Untrusted documents", "XXE-safe XML, upload checks, read-only DB, IBAN masking"],
];
s.addTable([[{ text: "Challenge", options: { bold: true, color: HEX.lt1, fill: { color: HEX.dk2 } } },
  { text: "Decision / solution", options: { bold: true, color: HEX.lt1, fill: { color: HEX.dk2 } } }],
  ...rows.map(r => r.map(t => ({ text: t })))], {
  x: 0.6, y: 1.4, w: 12.1, colW: [4.2, 7.9], fontSize: 15, color: HEX.dk1, fontFace: "Calibri",
  border: { type: "solid", pt: 0.5, color: "D1D5DB" }, rowH: 0.55, fill: { color: HEX.lt1 },
});
s.addText("Quality: 1,000+ pytest tests on Python 3.11 and 3.13 · CI on Ubuntu and Windows · ruff · pip-audit · secret scan · bandit review",
  { x: 0.6, y: 5.6, w: 12.1, h: 0.8, fontSize: 15, color: C.text2, bold: true, margin: 0, isTextBox: true });
notes(s, "Pick two challenges to tell as stories: the offline mock design and the honest-evaluation setup. Mention the decisions log in DECISIONS.md (over 70 ADRs) and that CI runs the full suite plus the demo build on Linux and Windows.");

// ---------- 15. Results, limitations, roadmap ----------
s = pres.addSlide({ masterName: "CLOSING_DARK", sectionTitle: "Close" });
s.addText("Results, limitations and roadmap", { placeholder: "title" });
const cols = [
  ["Results", ["Working 8-page app, offline demo", "Explainable agent with human review and audit", "Reproducible metrics (signature 09cad5ac)", "1,000+ tests, CI green"], HEX.accent2],
  ["Limitations", ["Synthetic data: optimistic detection", "XSD only, no Schematron, no issuing", "Single-user, no authentication", "Power BI and Databricks unverified"], HEX.accent3],
  ["Roadmap", ["KoSIT validator + PEPPOL inbound", "SSO and role-based review", "Server DB, tested Databricks parity", "Evaluation on anonymised real invoices"], HEX.accent6],
];
cols.forEach(([t, items, col], i) => {
  const x = 0.6 + i * 4.1;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: 1.5, w: 3.8, h: 4.6, rectRadius: 0.12, fill: { color: "1E2F55" },
    line: { color: "1E2F55" }, objectName: "column card" });
  s.addText(t, { x: x + 0.25, y: 1.7, w: 3.3, h: 0.55, fontSize: 22, bold: true, color: col, fontFace: THEME.headFontFace, margin: 0, isTextBox: true });
  s.addText(items.map((it, k) => ({ text: it, options: { bullet: true, breakLine: k < items.length - 1 } })),
    { x: x + 0.25, y: 2.4, w: 3.3, h: 3.5, fontSize: 15, color: C.background1, paraSpaceAfter: 10, valign: "top", isTextBox: true });
});
s.addText("github.com/munshineel/TransmutIQ", { x: 0.6, y: 6.3, w: 12.1, h: 0.5, fontSize: 18, bold: true, color: C.background1, margin: 0, isTextBox: true });
notes(s, "Close with what works, what does not, and what you would build next. Offer to show the live demo or go deeper into any component. Repeat that the results are synthetic.");

(async () => {
  await pres.writeFile({ fileName: OUT });
  const themeHelper = process.argv[2];
  if (themeHelper) {
    const { applyTheme } = require(path.resolve(themeHelper));
    await applyTheme(OUT, THEME);
  }
  console.log("written", OUT);
})();

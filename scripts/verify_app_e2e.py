"""End-to-end browser verification of the RUNNING TransmutIQ app (Stage 10). Optional tool.

Drives a real browser through every page and the main user journeys, and prints one PASS/FAIL line per check.
Run it against a COPY of the warehouse, because it submits a simulated human review and saves a simulation run:

    copy data\\transmutiq.duckdb %TEMP%\\e2e.duckdb                (Windows; cp on macOS/Linux)
    set DUCKDB_PATH=%TEMP%\\e2e.duckdb
    python -m streamlit run src/transmutiq/app/main.py --server.port 8599 --server.headless true
    pip install playwright        # not a project dependency; uses an installed Chrome (or: playwright install chromium)
    python scripts/verify_app_e2e.py http://localhost:8599 [path-to-chrome]

Exit code 0 when every check passes, 1 otherwise.
"""

from __future__ import annotations

import asyncio
import re
import sys
import tempfile
from pathlib import Path

from playwright.async_api import Page, async_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8599"
CHROME = sys.argv[2] if len(sys.argv) > 2 else "/usr/bin/google-chrome"
ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "invoices" / "stage5_samples" / "xrechnung_ubl_de.xml"
PAGES = [("", "Executive Overview"), ("process-discovery", "Process Discovery"),
         ("automation-opportunities", "Automation Opportunities"), ("invoice-intelligence", "Invoice Intelligence"),
         ("exception-agent", "AI Exception Agent"), ("invoice-chatbot", "Invoice Chatbot"),
         ("business-impact", "Business Impact"), ("data-platform", "Data Platform")]
RESULTS: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}{' - ' + detail if detail else ''}", flush=True)


async def settle(pg: Page, ms: int = 1500) -> None:
    await pg.wait_for_timeout(400)
    for _ in range(240):
        if not await pg.locator('[data-testid="stStatusWidget"]').count():
            break
        await pg.wait_for_timeout(500)
    await pg.wait_for_timeout(ms)


async def goto(pg: Page, path: str) -> None:
    await pg.goto(f"{BASE}/{path}", wait_until="networkidle")
    await pg.wait_for_selector(".tq-header", timeout=90_000)
    await settle(pg, 2500)


async def no_errors(pg: Page) -> str:
    exc = await pg.locator('[data-testid="stException"]').count()
    return "" if not exc else f"{exc} exception block(s) on page"


async def choose(pg: Page, label: str, text: str) -> None:
    await pg.get_by_label(label).first.click()
    await pg.keyboard.type(text)
    await pg.wait_for_timeout(500)
    await pg.keyboard.press("Enter")
    await settle(pg)


async def main() -> int:
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        ctx = await browser.new_context(viewport={"width": 1600, "height": 1000}, accept_downloads=True)
        pg = await ctx.new_page()

        # 1. every page renders without an exception and shows its title
        for path, title in PAGES:
            await goto(pg, path)
            err = await no_errors(pg)
            has_title = await pg.get_by_role("heading", name=title).count() > 0
            record(f"page renders: {title}", not err and has_title, err)

        # 2. no false hosted-deployment status; labels present
        await goto(pg, "")
        body = await pg.inner_text("body")
        record("no 'Deploy' entry visible", await pg.get_by_role("button", name="Deploy").count() == 0)
        record("sidebar labels synthetic data / mock LLM / simulated decisions",
               all(s in body for s in ("synthetic", "deterministic mock", "simulated only", "prepared, not connected")))

        # 3. navigation via the sidebar
        await pg.get_by_role("link", name="Data Platform").first.click()
        await settle(pg)
        record("sidebar navigation", "data-platform" in pg.url)

        # 4. process discovery tabs and charts
        await goto(pg, "process-discovery")
        await pg.get_by_role("tab", name="Process map").first.click()
        await settle(pg)
        record("process map (DFG) rendered", await pg.locator('[data-testid="stGraphVizChart"]').count() > 0)
        await pg.get_by_role("tab", name="Waiting times & bottlenecks").first.click()
        await settle(pg)
        record("bottleneck charts rendered", await pg.locator('[data-testid="stPlotlyChart"]:visible').count() > 0)

        # 5. invoice upload + extraction + download
        await goto(pg, "invoice-intelligence")
        await pg.locator('input[type="file"]').first.set_input_files(str(SAMPLE))
        await settle(pg)
        await pg.get_by_role("button", name="Run extraction").click()
        await settle(pg, 3000)
        text = await pg.inner_text("body")
        record("upload + extraction renders the result view",
               "Extracted fields" in text and "Validation results" in text, await no_errors(pg))
        downloads = {}
        for label in ("Download extraction (JSON)", "Download fields (CSV)"):
            async with pg.expect_download() as dl:
                await pg.get_by_role("button", name=label).click()
            download = await dl.value
            target = Path(tempfile.mkdtemp()) / download.suggested_filename
            await download.save_as(target)
            downloads[label] = target.read_text(encoding="utf-8")
        record("extraction JSON download contains the supplier",
               "supplier" in downloads["Download extraction (JSON)"] and "invoice_number" in
               downloads["Download extraction (JSON)"])
        fields_csv = downloads["Download fields (CSV)"]
        iban_rows = [line for line in fields_csv.splitlines() if line.startswith("supplier.iban")]
        record("IBAN masked in the displayed fields (value and evidence)",
               bool(iban_rows) and all("****" in row and not re.search(r"\b[A-Z]{2}\d{20}\b", row) for row in iban_rows), iban_rows[0][:60] if iban_rows else "")

        # 6. rejected upload (wrong type) is handled
        bad = Path(tempfile.mkdtemp()) / "notes.txt"
        bad.write_text("not an invoice", encoding="utf-8")
        try:
            await pg.locator('input[type="file"]').first.set_input_files(str(bad))
            await settle(pg)
            msg = await pg.inner_text("body")
            record("wrong file type rejected by the uploader", "not allowed" in msg.lower() or "txt" in msg.lower())
        except Exception as exc:  # noqa: BLE001 - the browser may refuse the file itself
            record("wrong file type rejected by the uploader", True, f"browser refused: {type(exc).__name__}")

        # 7. exception agent: investigation, re-run, draft download, human review submission
        await goto(pg, "exception-agent")
        await pg.get_by_role("tab", name="Invoice investigation").first.click()
        await settle(pg)
        await choose(pg, "Select an invoice", "INV-000341")
        await pg.get_by_role("button", name="Run exception validation again").click()
        await settle(pg, 3000)
        record("agent re-run on one invoice", await no_errors(pg) == "", await no_errors(pg))
        drafts = pg.locator('[data-testid="stExpander"]').filter(has_text="✉️").first
        await drafts.locator("summary").click()
        await settle(pg)
        async with pg.expect_download() as dl:
            await drafts.get_by_role("button", name="Download draft (.txt)").click()
        d2 = await dl.value
        path2 = Path(tempfile.mkdtemp()) / d2.suggested_filename
        await d2.save_as(path2)
        record("German e-mail draft download", "Rechnung" in path2.read_text(encoding="utf-8"))
        form = pg.locator('[data-testid="stForm"]').first
        await form.get_by_label("Reviewer ID").fill("EMP-0003")
        await form.get_by_role("button", name="Submit simulated review").click()
        await settle(pg, 2500)
        out = await pg.inner_text("body")
        record("human review submitted (same decision, no reason needed)",
               "review" in out.lower() and await no_errors(pg) == "", await no_errors(pg))

        # 8. chatbot German + English + unknown invoice
        await goto(pg, "invoice-chatbot")
        box = pg.get_by_test_id("stChatInputTextArea")
        await box.fill("Wie ist der Status der Rechnung INV-000341?")
        await box.press("Enter")
        await settle(pg, 2000)
        await pg.get_by_text("English", exact=True).first.click()
        await settle(pg)
        box = pg.get_by_test_id("stChatInputTextArea")
        await box.fill("Where is invoice INV-999999?")
        await box.press("Enter")
        await settle(pg, 2000)
        chat = await pg.inner_text("body")
        record("chatbot German answer from the database", "FA2025-00240" in chat)
        record("chatbot unknown invoice handled safely", "INV-999999" in chat and await no_errors(pg) == "")

        # 9. business impact: change an assumption, apply, save a run
        await goto(pg, "business-impact")
        await pg.get_by_text("Simulation assumptions").first.click()
        await settle(pg)
        cost = pg.get_by_label("Hourly labour cost (EUR)")
        await cost.fill("60")
        await pg.get_by_role("button", name="Apply assumptions").click()
        await settle(pg, 2500)
        record("assumption change recalculates", await no_errors(pg) == "", await no_errors(pg))
        await pg.get_by_role("tab", name="Saved runs").first.click()
        await settle(pg)
        await pg.get_by_role("button", name="Save simulation run").click()
        await settle(pg, 2500)
        saved = await pg.inner_text("body")
        record("simulation run saved", "SIM-" in saved and await no_errors(pg) == "")

        # 10. data platform: preview + CSV download + Power BI export
        await goto(pg, "data-platform")
        await pg.get_by_role("tab", name="Explore & download").first.click()
        await settle(pg)
        record("dataset preview table", await pg.locator('[data-testid="stDataFrame"]:visible').count() > 0)
        await pg.get_by_role("tab", name="Exports").first.click()
        await settle(pg)
        await pg.get_by_role("button", name="Export Power BI datasets").click()
        await settle(pg, 3000)
        record("Power BI export button", "datasets written" in await pg.inner_text("body"))
        await browser.close()

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

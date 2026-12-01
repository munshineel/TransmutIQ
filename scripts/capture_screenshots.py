"""Capture the screenshot gallery (docs/screenshots/01..15) from a RUNNING TransmutIQ app.

Real browser interactions on the synthetic demo data: tab clicks, sample extraction, invoice investigation,
e-mail draft expansion, two chatbot questions (German, then English) and the Power BI export button.
No human review is submitted, so the demo database is not changed (the export button rewrites exports/).

Optional tool, not a project dependency:
    pip install playwright        # uses an installed Chrome; or run `playwright install chromium`
    python scripts/run_demo.py
    python -m streamlit run src/transmutiq/app/main.py --server.port 8599 --server.headless true
    python scripts/capture_screenshots.py http://localhost:8599 docs/screenshots [path-to-chrome]

The Stage 9 gallery was captured with this script on 2026-12-01 (Linux, Chrome, viewport 1600x1000).
"""
import asyncio
import sys

from playwright.async_api import async_playwright

BASE, OUT = sys.argv[1], sys.argv[2]
CHROME = sys.argv[3] if len(sys.argv) > 3 else "/usr/bin/google-chrome"
W, H = 1600, 1000


async def settle(pg, ms=2500):
    await pg.wait_for_timeout(500)
    for _ in range(120):
        running = await pg.locator('[data-testid="stStatusWidget"]').count()
        if not running:
            break
        await pg.wait_for_timeout(500)
    await pg.wait_for_timeout(ms)


async def goto(pg, path):
    await pg.goto(f"{BASE}/{path}", wait_until="networkidle")
    await pg.wait_for_selector(".tq-header", timeout=90000)
    await settle(pg, 3500)


async def shot(pg, name, locator=None):
    if locator is not None:
        await locator.scroll_into_view_if_needed()
        await pg.wait_for_timeout(800)
        box = await locator.bounding_box()
        # put the element near the top of the viewport
        await pg.mouse.wheel(0, max(0, (box["y"] if box else 0) - 140))
        await pg.wait_for_timeout(1200)
    await pg.screenshot(path=f"{OUT}/{name}.png", full_page=False)
    print("shot", name, flush=True)


async def tab(pg, label):
    await pg.get_by_role("tab", name=label).first.click()
    await settle(pg, 2500)


async def choose(pg, label, text):
    box = pg.get_by_label(label).first
    await box.click()
    await pg.keyboard.type(text)
    await pg.wait_for_timeout(600)
    await pg.keyboard.press("Enter")
    await settle(pg, 2500)


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        pg = await b.new_page(viewport={"width": W, "height": H})

        await goto(pg, "")
        await shot(pg, "01_executive_overview")

        await goto(pg, "process-discovery")
        await shot(pg, "02_process_discovery")
        await tab(pg, "Process map")
        await shot(pg, "03_directly_follows_graph", pg.locator('[data-testid="stGraphVizChart"]').first)

        await goto(pg, "automation-opportunities")
        await shot(pg, "04_automation_opportunities")
        await tab(pg, "Financial comparison")
        await shot(pg, "05_roi_comparison", pg.locator('[data-testid="stPlotlyChart"]:visible').first)

        await goto(pg, "invoice-intelligence")
        await shot(pg, "06_invoice_intelligence")
        await choose(pg, "…or choose a synthetic sample", "xrechnung_cii_de.xml")
        await pg.get_by_role("button", name="Run extraction").click()
        await settle(pg, 4000)
        await shot(pg, "07_invoice_extraction_results", pg.get_by_text("Extracted fields").first
                   if await pg.get_by_text("Extracted fields").count() else pg.locator('[data-testid="stDataFrame"]').first)

        await goto(pg, "exception-agent")
        await shot(pg, "08_exception_agent")
        await tab(pg, "Invoice investigation")
        await choose(pg, "Select an invoice", "INV-000341")
        form = pg.locator('[data-testid="stForm"]').first
        await shot(pg, "09_human_review", form)
        drafts = pg.locator('[data-testid="stExpander"]').filter(has_text="✉️").first
        await drafts.locator("summary").click()
        await settle(pg, 1500)
        await shot(pg, "10_german_supplier_email_draft", drafts)

        await goto(pg, "invoice-chatbot")
        box = pg.get_by_test_id("stChatInputTextArea")
        await box.fill("Wie ist der Status der Rechnung INV-000341?")
        await box.press("Enter")
        await settle(pg, 3000)
        await pg.get_by_text("English", exact=True).first.click()
        await settle(pg, 1500)
        box = pg.get_by_test_id("stChatInputTextArea")
        await box.fill("Which suppliers have the most exceptions?")
        await box.press("Enter")
        await settle(pg, 3000)
        await shot(pg, "11_invoice_chatbot", pg.locator('[data-testid="stChatMessage"]').nth(1))

        await goto(pg, "business-impact")
        await shot(pg, "12_business_impact")
        await tab(pg, "Manual vs assisted")
        await shot(pg, "13_before_after_comparison", pg.locator('[data-testid="stPlotlyChart"]:visible').first)

        await goto(pg, "data-platform")
        await shot(pg, "14_data_platform")
        await tab(pg, "Exports")
        await pg.get_by_role("button", name="Export Power BI datasets").click()
        await settle(pg, 4000)
        await shot(pg, "15_powerbi_export_overview")
        await b.close()


asyncio.run(main())

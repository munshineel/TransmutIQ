## Summary

What does this change and why?

## Checks

- [ ] `python -m pytest -q` passes locally (state the Python version and the result line)
- [ ] `python -m ruff check src scripts tests app` passes
- [ ] `python scripts/check_secrets.py` reports no secrets
- [ ] `python scripts/run_demo.py` still builds offline (if data, pipeline or app code changed)
- [ ] Documentation updated (README / BUILD_STATUS / DECISIONS where relevant)

## Safety rules

- [ ] No access to `data/ground_truth/` outside `src/transmutiq/evaluation/`
- [ ] No real payments, no automatic e-mail sending, no LLM-generated SQL
- [ ] No credentials, `.env` files, databases or real invoices committed
- [ ] Results and metrics are reported as measured or estimated, never invented

# Security Policy

TransmutIQ is a **local, single-user portfolio application** that runs on **synthetic data** (fictional
NordWerk GmbH). It holds no real financial data. A public demo runs on Streamlit Community Cloud (https://transmutiq.streamlit.app) with the same synthetic data, mock LLM and no secrets. No security certification or
penetration test has been performed.

## Supported versions

| Version | Supported |
|---|---|
| 1.0.x (main) | yes |
| older commits | no |

## Reporting a vulnerability

Please do **not** open a public issue for security problems. Use GitHub's **private vulnerability reporting**
(Security tab → "Report a vulnerability") on https://github.com/munshineel/TransmutIQ if it is enabled.
Otherwise, contact the maintainer through the e-mail address on his GitHub profile. Include steps to reproduce
and the commit hash. There is no bug bounty; reports are handled on a best-effort basis.

## Security design (summary)

- **Secrets:** the optional Groq API key is read from `.env` (git-ignored) as a `SecretStr`. It is never logged,
  displayed or exported. `scripts/check_secrets.py` runs in CI.
- **LLM boundaries:** the LLM never produces SQL, never sees evaluation labels, and cannot change a deterministic
  decision. Its output is validated against Pydantic schemas. Prompts to the exception agent are redacted (IBAN,
  VAT ID, e-mail, phone).
- **Database access:** the app, chatbot and simulation read through read-only DuckDB connections with external
  access disabled. Writes are limited to append-only simulation runs and simulated human reviews.
- **Uploads:** extension, size (20 MiB), empty-file and file-name checks; XML is parsed with XXE and
  entity-expansion protection; nothing is executed.
- **No side effects:** no payments, no e-mail sending, no network calls in demo mode.

Full review with the checks performed: [docs/SECURITY_REVIEW.md](docs/SECURITY_REVIEW.md).

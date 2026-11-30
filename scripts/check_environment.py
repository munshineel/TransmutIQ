"""Print a safe summary of the development environment (no secret values).

Usage:  python scripts/check_environment.py [--live]
    --live   also send one tiny request to Groq to verify the key and model
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import platform
import sys

PACKAGES = ["groq", "pydantic", "pydantic-settings", "python-dotenv", "duckdb", "pandas",
            "streamlit", "plotly", "pytest", "pytest-cov"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()

    print(f"Python      : {sys.version.split()[0]} ({platform.system()} {platform.machine()})")
    ok = sys.version_info >= (3, 11)
    print(f"Python >=3.11: {'yes' if ok else 'NO'}")
    missing = []
    for pkg in PACKAGES:
        try:
            print(f"  {pkg:<18} {md.version(pkg)}")
        except md.PackageNotFoundError:
            print(f"  {pkg:<18} MISSING")
            missing.append(pkg)

    from transmutiq import __version__
    from transmutiq.config import get_settings

    settings = get_settings()
    print(f"transmutiq  : {__version__}")
    for key, value in settings.safe_summary().items():
        print(f"  {key:<24} {value}")

    if args.live:
        from transmutiq.integrations import get_llm_provider

        provider = get_llm_provider(settings)
        response = provider.complete("Reply with the single word: OK", max_tokens=200)
        print(f"Live check  : provider={response.provider} model={response.model} "
              f"tokens={response.usage.total_tokens} reply={response.content.strip()[:40]!r}")

    return 0 if ok and not missing else 1


if __name__ == "__main__":
    sys.exit(main())

"""Scan git-tracked (and staged) files for accidentally committed secrets.

Usage:  python scripts/check_secrets.py
Exit code 0 = clean, 1 = possible secret found. Matches are reported by file and
line number only; the secret value itself is never printed.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PATTERNS = {
    "groq_api_key": re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    "openai_style_key": re.compile(r"sk-[A-Za-z0-9_-]{32,}"),
    "aws_access_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "github_token": re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "assigned_secret": re.compile(
        r"(?i)\b(?:GROQ_API_KEY|API_KEY|SECRET|PASSWORD|TOKEN)\s*=\s*['\"]?[A-Za-z0-9_\-]{16,}"
    ),
}
FORBIDDEN_FILES = re.compile(r"(^|/)\.env$|(^|/)\.env\.(?!example$)[^/]+$|secrets\.toml$")


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, check=True, capture_output=True, text=True,
    ).stdout
    return [line for line in out.splitlines() if line]


def scan() -> list[str]:
    findings: list[str] = []
    env_values = [
        v for k, v in os.environ.items()
        if any(word in k.upper() for word in ("KEY", "TOKEN", "SECRET", "PASSWORD")) and len(v) >= 16
    ]
    for rel in tracked_files():
        if FORBIDDEN_FILES.search(rel):
            findings.append(f"{rel}: file type must never be committed")
            continue
        path = ROOT / rel
        if not path.is_file() or path.stat().st_size > 5_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for name, pattern in PATTERNS.items():
                if pattern.search(line):
                    findings.append(f"{rel}:{lineno}: matches {name}")
            if any(value in line for value in env_values):
                findings.append(f"{rel}:{lineno}: contains the value of a secret environment variable")
    return findings


def env_file_is_ignored() -> bool:
    result = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=ROOT)
    return result.returncode == 0


def main() -> int:
    findings = scan()
    if not env_file_is_ignored():
        findings.append(".gitignore does not ignore .env")
    if findings:
        print("Possible secrets found:")
        for finding in findings:
            print(f"  - {finding}")
        return 1
    print(f"No secrets found in {len(tracked_files())} tracked/untracked-not-ignored files; .env is ignored.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

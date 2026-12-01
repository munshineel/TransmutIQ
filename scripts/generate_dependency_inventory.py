"""Print the dependency inventory (installed version and licence metadata) as Markdown tables (Stage 10).

Usage, inside the project's virtual environment:
    python scripts/generate_dependency_inventory.py > dependency_inventory.md

Reads pyproject.toml (runtime dependencies and the `dev` extra), resolves the installed dependency closure from
package metadata (no network), and reports for every package: installed version, licence as declared in its
metadata (License-Expression, License or classifiers), and which declared dependency pulls it in.
Licence metadata is self-declared by each package and can be incomplete; verify before relying on it.
"""

from __future__ import annotations

import re
import tomllib
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def licence(name: str) -> str:
    try:
        meta = metadata.metadata(name)
    except metadata.PackageNotFoundError:
        return "not installed"
    text = meta.get("License-Expression") or meta.get("License") or ""
    flat = " ".join(text.split())
    if "terms of the GNU General Public License" in flat and "version 3" in flat:
        return "GPL-3.0-or-later (from licence text)" if "any later version" in flat else "GPL-3.0 (from licence text)"
    if not text or len(text) > 60 or "\n" in text:
        classifiers = [c.split("::")[-1].strip() for c in (meta.get_all("Classifier") or []) if c.startswith("License ::")]
        text = "; ".join(classifiers) if classifiers else (text.splitlines()[0][:60] if text else "unknown")
    return text.replace("|", "/")


def version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "not installed"


def closure(requirements: list[Requirement]) -> dict[str, str | None]:
    seen: dict[str, str | None] = {}
    stack: list[tuple[Requirement, str | None]] = [(r, None) for r in requirements]
    while stack:
        req, parent = stack.pop()
        key = _norm(req.name)
        if key in seen or (req.marker and not req.marker.evaluate({"extra": ""})):
            continue
        seen[key] = parent
        try:
            dist = metadata.distribution(req.name)
        except metadata.PackageNotFoundError:
            continue
        for spec in dist.requires or []:
            child = Requirement(spec)
            if not (child.marker and not child.marker.evaluate({"extra": ""})):
                stack.append((child, key))
    return seen


def main() -> int:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    runtime = [Requirement(s) for s in project["dependencies"]]
    dev = [Requirement(s) for s in project["optional-dependencies"]["dev"]]
    print("| Package | Declared | Installed | Licence (package metadata) | Status |")
    print("|---|---|---|---|---|")
    for reqs, status in ((runtime, "required (runtime)"), (dev, "optional (dev/test)")):
        for r in reqs:
            print(f"| {_norm(r.name)} | `{r.specifier}` | {version(r.name)} | {licence(r.name)} | {status} |")
    rt = closure(runtime)
    print("\n| Transitive package | Installed | Licence (package metadata) | Pulled in by |")
    print("|---|---|---|---|")
    for name, parent in sorted(rt.items()):
        if parent is not None:
            print(f"| {name} | {version(name)} | {licence(name)} | {parent} |")
    dv = {k: v for k, v in closure(dev).items() if k not in rt and v is not None}
    print("\n| Dev-only transitive package | Installed | Licence | Pulled in by |")
    print("|---|---|---|---|")
    for name, parent in sorted(dv.items()):
        print(f"| {name} | {version(name)} | {licence(name)} | {parent} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

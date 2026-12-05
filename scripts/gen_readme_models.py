"""Print the README "SIE models used" table from config/sie_models.yaml.

Usage: uv run python scripts/gen_readme_models.py [--write README.md]
With --write, replaces the text between <!-- models:start --> and <!-- models:end --> in that file.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def table() -> str:
    rows = yaml.safe_load((ROOT / "config" / "sie_models.yaml").read_text())["models"]
    out = ["| Role | Model | SIE call | Used in | If it fails |", "|---|---|---|---|---|"]
    for m in rows:
        out.append(f"| {m['role']} | `{m['id']}` | {m['capability']} | `{m['where']}` | {m['fallback']} |")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write")
    args = ap.parse_args()
    t = table()
    if not args.write:
        print(t)
        return
    p = Path(args.write)
    text = p.read_text()
    a, b = "<!-- models:start -->", "<!-- models:end -->"
    if a not in text or b not in text:
        raise SystemExit(f"{p} has no {a} ... {b} markers")
    head, rest = text.split(a, 1)
    _, tail = rest.split(b, 1)
    p.write_text(f"{head}{a}\n{t}\n{b}{tail}")
    print(f"updated {p}")


if __name__ == "__main__":
    main()

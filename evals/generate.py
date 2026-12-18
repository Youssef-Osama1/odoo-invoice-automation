import argparse
import json
from pathlib import Path

from evals.cases import Case, build_cases
from evals.render import render

DATA_DIR = Path(__file__).resolve().parent / "data"


def write_cases(cases: list[Case], out_dir: Path) -> Path:
    invoices_dir = out_dir / "invoices"
    invoices_dir.mkdir(parents=True, exist_ok=True)
    for case in cases:
        (invoices_dir / case.file_name).write_bytes(render(case))
    manifest = out_dir / "manifest.json"
    entries = [case.manifest_entry() for case in cases]
    manifest.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the eval invoice PDFs and manifest")
    parser.add_argument("--out", type=Path, default=DATA_DIR)
    args = parser.parse_args()
    cases = build_cases()
    manifest = write_cases(cases, args.out)
    print(f"Wrote {len(cases)} invoices and {manifest}")


if __name__ == "__main__":
    main()

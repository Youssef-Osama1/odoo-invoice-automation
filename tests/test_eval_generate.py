import json
from dataclasses import replace

from evals.cases import build_cases
from evals.generate import write_cases


def test_writes_one_pdf_per_case_and_a_manifest(tmp_path):
    cases = [replace(case, scanned=False) for case in build_cases()[:3]]

    manifest = write_cases(cases, tmp_path)

    entries = json.loads(manifest.read_text(encoding="utf-8"))
    assert [entry["id"] for entry in entries] == [case.id for case in cases]
    for entry in entries:
        pdf = tmp_path / "invoices" / entry["file"]
        assert pdf.read_bytes().startswith(b"%PDF-")
        assert entry["expected"]["status"] in {"pending_approval", "needs_review"}


def test_writing_twice_replaces_the_files(tmp_path):
    cases = [replace(case, scanned=False) for case in build_cases()[:2]]

    write_cases(cases, tmp_path)
    write_cases(cases, tmp_path)

    assert len(list((tmp_path / "invoices").iterdir())) == 2

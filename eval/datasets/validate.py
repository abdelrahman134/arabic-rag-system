"""Validate an evaluation JSONL file.

Always: JSON Schema / Pydantic row rules and cross-row rules (unique ids, follow-ups).
With ``--corpus``: every source, forbidden file, role and must-contain value is checked
against the synthetic corpus manifest and its extracted text, plus coverage targets.

Run: ``python -m eval.datasets.validate --corpus eval/corpus [--dataset path.jsonl]``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import jsonschema

from app.evaluation.dataset import json_schema, load_jsonl
from eval.datasets.build import OUTPUT
from eval.datasets.consistency import CorpusIndex, check_against_corpus, coverage_problems, stats


def validate(dataset: Path, corpus: Path | None) -> list[str]:
    """Return every problem found (empty = valid)."""
    problems: list[str] = []
    schema = json_schema()
    validator = jsonschema.Draft202012Validator(schema)
    for n, raw in enumerate(dataset.read_text("utf-8").splitlines(), start=1):
        if raw.strip():
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue  # reported by load_jsonl below
            for err in validator.iter_errors(obj):
                problems.append(f"line {n}: JSON Schema: {err.message}")
    questions, errors = load_jsonl(dataset)
    problems += [
        f"line {e.line}: {e.question_id or '?'}: {e.message}"
        if e.line
        else f"{e.question_id}: {e.message}"
        for e in errors
    ]
    if corpus is not None:
        idx = CorpusIndex.load(corpus)
        problems += check_against_corpus(questions, idx)
        problems += coverage_problems(questions)
    if not problems:
        print(stats(questions))
    return problems


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description="Validate an evaluation dataset")
    ap.add_argument("--dataset", type=Path, default=OUTPUT)
    ap.add_argument(
        "--corpus",
        type=Path,
        default=None,
        help="synthetic corpus dir; enables corpus consistency + coverage checks",
    )
    args = ap.parse_args(argv)
    problems = validate(args.dataset, args.corpus)
    for p in problems:
        print("ERROR", p)
    print(f"{args.dataset}: {'VALID' if not problems else f'{len(problems)} problem(s)'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

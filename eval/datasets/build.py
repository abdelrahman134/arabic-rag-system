"""Build ``eval/datasets/synthetic_v1.jsonl`` from the YAML source and the corpus manifest.

Expected sources are resolved from the manifest (never typed by hand); computed values
are substituted from ``manifest.computed``; the result must pass the schema, cross-row
rules, corpus consistency and coverage checks, or nothing is written.

Run: ``python -m eval.datasets.build --corpus eval/corpus``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from app.evaluation.dataset import EvalQuestion, SourceRef, json_schema, validate_rows, write_jsonl
from eval.datasets.consistency import CorpusIndex, check_against_corpus, coverage_problems, stats
from eval.generate_corpus.manifest import Manifest

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "source" / "questions_v1.yaml"
OUTPUT = HERE / "synthetic_v1.jsonl"
SCHEMA_OUT = HERE / "schema" / "eval_question.schema.json"
STATS_OUT = HERE / "synthetic_v1.stats.md"
_PLACEHOLDER = re.compile(r"\{([a-z0-9_.]+)\}")


class BuildError(ValueError):
    """A question cannot be resolved against the corpus."""


def _subst(text: str, computed: dict[str, str]) -> str:
    def repl(m: re.Match[str]) -> str:
        if m.group(1) not in computed:
            raise BuildError(f"unknown computed value {m.group(1)!r}")
        return computed[m.group(1)]

    return _PLACEHOLDER.sub(repl, text)


def _sources(item: dict[str, Any], role: str, m: Manifest) -> list[SourceRef]:
    refs: list[SourceRef] = []
    for fact in item.get("facts", []):
        if fact not in m.facts:
            raise BuildError(f"unknown fact {fact!r}")
        usable = [
            p.ref
            for f, p in m.placements_of(fact)
            if f.is_latest and f.expected_status != "failed" and role in f.allowed_roles
        ]
        if not usable and not item.get("not_found"):
            raise BuildError(f"fact {fact!r} has no usable placement for role {role!r}")
        refs += usable
    for path in item.get("documents", []):
        refs.append(SourceRef(file=m.file(path).path))
    return list(dict.fromkeys(refs))  # de-duplicate, keep order


def _forbidden(item: dict[str, Any], role: str, m: Manifest) -> list[str]:
    files: list[str] = []
    for fact in item.get("superseded_facts", []):
        files += [f.path for f, _ in m.placements_of(fact) if not f.is_latest]
    files += [m.file(p).path for p in item.get("superseded_documents", [])]
    if item.get("not_found"):
        # Every file holding the answer must stay out of retrieval and citations.
        files += [f.path for fact in item.get("facts", []) for f, _ in m.placements_of(fact)]
    return list(dict.fromkeys(files))


def resolve(item: dict[str, Any], m: Manifest) -> EvalQuestion:
    """Turn one YAML item into a validated :class:`EvalQuestion`."""
    role = item.get("role", "chat_user")
    not_found = bool(item.get("not_found", False))
    sources = [] if not_found else _sources(item, role, m)
    if not_found:
        _sources(item, role, m)  # still validates fact ids
    return EvalQuestion(
        id=item["id"],
        category=item["category"],
        language=item["language"],
        question=item["question"],
        expected_answer=_subst(item["answer"], m.computed),
        answer_must_contain=[_subst(x, m.computed) for x in item.get("must", [])],
        expected_sources=sources,
        source_match=item.get("match", "any"),
        forbidden_sources=_forbidden(item, role, m),
        expect_not_found=not_found,
        user_role=role,
        follow_up_of=item.get("follow_up_of"),
        standalone_question=item.get("standalone"),
        expected_route=item.get("route"),
        tags=item.get("tags", []),
        notes=item.get("notes"),
    )


def build(corpus: Path, source: Path = SOURCE) -> tuple[list[EvalQuestion], list[str]]:
    """Resolve all questions and run every check. Returns (questions, problems)."""
    idx = CorpusIndex.load(corpus)
    items = yaml.safe_load(source.read_text("utf-8"))
    questions: list[EvalQuestion] = []
    problems: list[str] = []
    for item in items:
        try:
            questions.append(resolve(item, idx.manifest))
        except (BuildError, ValidationError, KeyError) as exc:
            problems.append(f"{item.get('id', '?')}: {exc}")
    problems += [f"{e.question_id}: {e.message}" for e in validate_rows(questions)]
    problems += check_against_corpus(questions, idx)
    problems += coverage_problems(questions)
    return questions, problems


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description="Build the synthetic evaluation dataset")
    ap.add_argument("--corpus", type=Path, default=Path("eval/corpus"))
    args = ap.parse_args(argv)
    questions, problems = build(args.corpus)
    if problems:
        print("\n".join(f"ERROR {p}" for p in problems))
        print(f"{len(problems)} problem(s); nothing written.")
        return 1
    write_jsonl(OUTPUT, questions)
    SCHEMA_OUT.parent.mkdir(exist_ok=True)
    SCHEMA_OUT.write_text(json.dumps(json_schema(), ensure_ascii=False, indent=2) + "\n", "utf-8")
    table = stats(questions)
    STATS_OUT.write_text(f"# synthetic_v1 statistics\n\n{table}\n", "utf-8")
    print(table)
    print(f"Wrote {len(questions)} questions to {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

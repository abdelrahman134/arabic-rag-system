"""Intent keyword lists must not come back.

A question is understood by ``app.understanding`` only. This test reads the source of every
module on the question path and fails when a pattern or collection of ordinary words appears
that is not on the reviewed list below. Exact things (ids, dates, numbers) have no words in
their patterns and are always allowed.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
PATHS = ("generation", "understanding", "retrieval", "evidence", "ssb", "api")
#: (file, name): why these words are not about what a question means.
REVIEWED = {
    ("generation/identity_guard.py", "_PRESENT"): "our own labels in an answer",
    ("generation/answer_state.py", "_NOTE_PATTERNS"): "our own notes in an answer",
    ("evidence/verify.py", "_MACHINE_NOTE"): "our own notes in an answer",
    ("evidence/verify.py", "_STOP"): "words ignored when an answer is compared with its source",
    ("generation/safety.py", "_STOP"): "words ignored when an answer is compared with its source",
    ("generation/checks.py", "_NON_MENTION"): "an answer says a topic is not mentioned",
    ("generation/context.py", "_UNTRUSTED_DIRECTIVE"): "prompt injection inside documents",
    ("generation/context.py", "_FORGED_META"): "prompt injection inside documents",
    ("generation/table_sql.py", "_FORBIDDEN"): "SQL keywords",
    ("generation/table_sql.py", "_AGGREGATE"): "functions in the generated SQL",
    ("generation/table_sql.py", "validate"): "SQL keywords",
    ("generation/remote.py", "_DAILY_QUOTA"): "error text of the model server",
    ("generation/remote.py", "_THOUGHT"): "reasoning tags of the model",
    ("generation/remote.py", "_OPEN_THOUGHT"): "reasoning tags of the model",
    ("generation/table_lane.py", "ID_COLUMN"): "column names of a query result",
    ("understanding/slots.py", "_MONTH_NAMES"): "month names in dates",
    ("understanding/slots.py", "_DATES"): "date formats",
    ("understanding/slots.py", "numbers_in"): "units after a number",
    ("understanding/slots.py", "_THOUSANDS"): "a number written as 50k or 50 thousand",
    ("understanding/slots.py", "_WORDS"): "numbers as words; they only confirm a number",
    ("understanding/slots.py", "_DUAL"): "Arabic dual ending; it only confirms the number two",
}
_WORD = re.compile(r"[A-Za-z]{3,}|[\u0621-\u064a]{2,}")


def _is_word_list(value: str) -> bool:
    """A pattern with at least two alternatives that are ordinary words."""
    plain = re.sub(r"\\[A-Za-z]", " ", re.sub(r"\(\?[a-zA-Z:!=<]+", "(", value))
    return "|" in plain and len(_WORD.findall(plain)) >= 2


def _found() -> set[tuple[str, str]]:
    out = set()
    for folder in PATHS:
        for f in sorted((APP / folder).rglob("*.py")):
            rel = f.relative_to(APP).as_posix()
            for top in ast.parse(f.read_text(encoding="utf-8")).body:
                name = getattr(top, "name", "")
                if isinstance(top, ast.Assign):
                    name = ast.unparse(top.targets[0])
                elif isinstance(top, ast.AnnAssign):
                    name = ast.unparse(top.target)
                for node in ast.walk(top):
                    if (
                        isinstance(node, ast.Call)
                        and ast.unparse(node.func).startswith("re.")
                        and node.args
                    ):
                        text = "".join(
                            n.value
                            for n in ast.walk(node.args[0])
                            if isinstance(n, ast.Constant) and isinstance(n.value, str)
                        )
                        if _is_word_list(text):
                            out.add((rel, name))
                    elif isinstance(node, ast.Set | ast.Tuple | ast.List) and isinstance(
                        top, ast.Assign | ast.AnnAssign
                    ):
                        words = [
                            e.value
                            for e in node.elts
                            if isinstance(e, ast.Constant) and isinstance(e.value, str)
                        ]
                        # a list that mixes both languages is a vocabulary, not column names
                        arabic = [w for w in words if re.search(r"[\u0621-\u064a]", w)]
                        if len(arabic) >= 3:
                            out.add((rel, name))
    return out


def test_no_intent_word_lists_on_the_question_path() -> None:
    new = _found() - set(REVIEWED) - {
        x for x in _found() if x[0] == "understanding/layer.py"  # labels of stored codes
    }
    assert not new, f"word patterns on the question path need a review: {sorted(new)}"


def test_the_scan_still_sees_what_it_should() -> None:
    assert _is_word_list(r"\b(list|all|each)\b|اذكر|جميع")
    assert _is_word_list(r"(why|لماذا|fail)")
    assert not _is_word_list(r"\b\d{9}\b|\b\d{7}\b")
    assert ("generation/safety.py", "_STOP") in _found()


def test_reviewed_list_has_no_leftovers() -> None:
    assert set(REVIEWED) <= _found()


def test_production_has_no_switch_back_to_another_router() -> None:
    """The understanding step is the only router: no setting can turn it off."""
    from app.core.settings import Settings

    names = " ".join(Settings.model_json_schema()["properties"]).lower()
    assert "router" not in names and "understanding" not in names
    source = (APP / "generation/pipeline.py").read_text(encoding="utf-8")
    assert source.count("_answer_understood(") == 2

"""Generate the synthetic evaluation corpus.

Usage::

    python -m eval.generate_corpus --out eval/corpus --seed 20261129 [--force]

Writes all files plus ``manifest.json`` (ground truth). Requires LibreOffice and the
``corpus`` dependency group. Deterministic in content for a given seed.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

from eval.generate_corpus import lo
from eval.generate_corpus.builders import images, pdfs, sheets, slides, texts, word
from eval.generate_corpus.context import Corpus
from eval.generate_corpus.facts import build_org_data
from eval.generate_corpus.truth import build_truth, save_truth

MANIFEST = "manifest.json"
TRUTH = "ground_truth.json"
IN_PROGRESS = ".generation-in-progress"
LEGACY_TARGETS = {
    ".doc": "doc:MS Word 97",
    ".rtf": "rtf:Rich Text Format",
    ".odt": "odt",
    ".ppt": "ppt:MS PowerPoint 97",
    ".xls": "xls:MS Excel 97",
}


def _prepare_out(out: Path, force: bool) -> None:
    if out.exists() and any(out.iterdir()):
        if not force:
            raise SystemExit(f"{out} is not empty; use --force to regenerate")
        if not ((out / MANIFEST).exists() or (out / IN_PROGRESS).exists()):
            raise SystemExit(f"refusing to clear {out}: it has no {MANIFEST} (not a corpus dir)")
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / IN_PROGRESS).write_text("generation started; safe to delete\n", "utf-8")


def _convert_legacy(c: Corpus, sources: dict[str, Path]) -> None:
    by_target: dict[str, list[tuple[str, Path]]] = {}
    for rel, src in sources.items():
        by_target.setdefault(LEGACY_TARGETS[Path(rel).suffix], []).append((rel, src))
    with tempfile.TemporaryDirectory(prefix="legacy-out-") as tmp:
        for target, items in by_target.items():
            outs = lo.convert([s for _, s in items], target, Path(tmp) / target.split(":")[0])
            for (rel, _), produced in zip(items, outs, strict=True):
                shutil.copy2(produced, c.path(rel))


def generate(out: Path, seed: int, force: bool = False) -> Corpus:
    """Generate the full corpus into ``out`` and return the build context."""
    _prepare_out(out, force)
    lo.ensure_fonts()
    c = Corpus(out, seed, build_org_data(seed))
    legacy: dict[str, Path] = {}
    legacy |= word.build_all(c)
    legacy |= slides.build_all(c)
    legacy |= sheets.build_all(c)
    word.register_legacy_word(c)
    pdfs.build_all(c)
    images.build_all(c)
    texts.build_all(c)
    _convert_legacy(c, legacy)
    c.truth.modern_sources.update(legacy)

    (out / IN_PROGRESS).unlink()
    on_disk = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    listed = {f.path for f in c.manifest.files}
    if on_disk != listed:
        raise RuntimeError(f"manifest/disk mismatch: {sorted(on_disk ^ listed)}")
    c.manifest.files.sort(key=lambda f: f.path)
    c.manifest.save(out / MANIFEST)
    save_truth(out / TRUTH, build_truth(out, c.manifest.files, c.truth))
    return c


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=Path("eval/corpus"))
    ap.add_argument("--seed", type=int, default=20261129)
    ap.add_argument("--force", action="store_true", help="replace an existing corpus directory")
    args = ap.parse_args(argv)
    c = generate(args.out, args.seed, args.force)
    files = c.manifest.files
    fmt = Counter(f.format for f in files)
    status = Counter(f.expected_status for f in files)
    n_place = sum(len(f.placements) for f in files)
    print(f"Generated {len(files)} files in {args.out} (seed {args.seed}); {n_place} placements")
    print("  formats:", ", ".join(f"{k}={v}" for k, v in sorted(fmt.items())))
    print("  expected status:", dict(status))
    return 0


if __name__ == "__main__":
    sys.exit(main())

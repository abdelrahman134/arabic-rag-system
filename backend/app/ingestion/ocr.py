"""Pluggable OCR and image-description engines (CLAUDE.md §4, §5.1 step 6).

Engines:
  * ``tesseract``  - Tesseract 5 (Apache-2.0) with Arabic+English data, via its CLI.
  * ``rapidocr``   - RapidOCR PP-OCRv5 Arabic (Apache-2.0). Arabic output needs the LGPL
                     ``python-bidi`` package, which is NOT shipped (benchmark only, D-018).
  * ``nuqta``      - Nuqta-Arabic-OCR (Apache-2.0, Qwen3.5-based VLM), local transformers
                     or any OpenAI-compatible endpoint (vLLM on the GPU server; a hosted
                     API in development - guarded by ALLOW_REMOTE_MODELS).
  * Vision descriptions (charts/diagrams): Qwen3-VL (Apache-2.0), same two modes.
Model weights are loaded from local paths only; nothing is downloaded at runtime.
"""

from __future__ import annotations

import base64
import io
import os
import re
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from PIL import Image

from app.core.model_access import assert_endpoint_allowed
from app.core.settings import ModelProvider, Settings

NUQTA_PROMPT = (
    "Transcribe the Arabic text in this image exactly as written. Include only the "
    "diacritics (tashkeel) that are visible in the image."
)
# OCR-grounded description prompt (Phase 2 finding: VLMs mis-spell Arabic labels and, at 2B,
# misread diagram hierarchy; giving them the OCR labels and asking for structure fixes the
# spelling, and the 4B model reads the hierarchy correctly - eval/reports).
DESCRIBE_PROMPT = (
    "This image is a diagram, chart, table or photo from a document.\n"
    "Text read from the image by OCR (copy labels and numbers exactly as given, never re-spell "
    "them): {ocr}\n"
    "Describe precisely: (1) what kind of image it is; (2) its structure - for diagrams, which "
    "element connects to or reports to which element, one relation per line as "
    "'<element> -> reports to / connects to -> <element>'; for charts, every category with its "
    "value; for tables, every row. Write in {language}. State only what is visible; do not "
    "add anything else."
)
LANGUAGE_NAME = {"ar": "Arabic (keep the OCR labels as given)", "en": "English"}
_BIDI_MARKS = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069\u061c]")


@dataclass
class OCRResult:
    """Text read from one image."""

    text: str
    engine: str
    seconds: float
    meta: dict[str, Any] = field(default_factory=dict)


class OCREngine(Protocol):
    """Reads text from an image."""

    name: str

    def read(self, image: Image.Image) -> OCRResult:
        """Recognise text in ``image`` (reading order, lines separated by newlines)."""
        ...


def clean_ocr_text(text: str) -> str:
    """Remove invisible bidi control marks and trailing whitespace on each line."""
    text = _BIDI_MARKS.sub("", text)
    return "\n".join(line.rstrip() for line in text.splitlines()).strip()


def limit_pixels(
    im: Image.Image, max_pixels: int, *, page_like_upscale: bool = False
) -> Image.Image:
    """Resize to at most ``max_pixels`` (and up to it for page-shaped images, per Nuqta card)."""
    w, h = im.size
    page = max(w, h) <= 2 * min(w, h) and min(w, h) >= 450
    if (page_like_upscale and page) or w * h > max_pixels:
        k = (max_pixels / (w * h)) ** 0.5
        im = im.resize((max(32, int(w * k)), max(32, int(h * k))), Image.Resampling.LANCZOS)
    return im


def strip_repetition(text: str, max_repeats: int = 3, min_len: int = 40) -> tuple[str, bool]:
    """Loop guard. Cuts generation where (a) a line repeats more than ``max_repeats`` times in
    a row, or (b) a long line (>= ``min_len`` chars) repeats ANY earlier long line - VLMs
    re-emit whole paragraphs (observed with Qwen3-VL)."""
    out: list[str] = []
    seen_long: set[str] = set()
    run = 0
    for line in text.split("\n"):
        key = line.strip()
        run = run + 1 if out and key and line == out[-1] else 0
        if run >= max_repeats or (len(key) >= min_len and key in seen_long):
            return "\n".join(out).rstrip(), True
        if len(key) >= min_len:
            seen_long.add(key)
        out.append(line)
    return text, False


class TesseractEngine:
    """Tesseract CLI (``tesseract <img> - -l ara+eng --psm 6``)."""

    name = "tesseract"

    def __init__(
        self, langs: str = "ara+eng", psm: int = 6, timeout_s: float = 120, fit: bool = True
    ) -> None:
        """Configure languages and page segmentation mode. ``fit``: bring lines to one size."""
        self.fit = fit
        self.langs, self.psm, self.timeout_s = langs, psm, timeout_s

    def version(self) -> str:
        """Installed Tesseract version string."""
        out = subprocess.run(["tesseract", "--version"], capture_output=True, text=True)
        return (out.stdout or out.stderr).splitlines()[0]

    #: Tesseract was trained on small text: larger lines are reduced to this height.
    LINE_PIXELS = 28

    def _fit(self, image: Image.Image) -> Image.Image:
        from app.ingestion.page_layout import line_height

        k = self.LINE_PIXELS / max(1, line_height(image))
        if k >= 0.9 or k < 0.2:  # small enough already, or no text line (a stamp, a drawing)
            return image
        size = (max(1, round(image.width * k)), max(1, round(image.height * k)))
        return image.convert("L").resize(size, Image.Resampling.LANCZOS)

    def read(self, image: Image.Image) -> OCRResult:
        """Run Tesseract on a temporary PNG."""
        t0 = time.perf_counter()
        image = self._fit(image) if self.fit else image
        with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
            image.convert("RGB").save(tmp.name)
            proc = subprocess.run(
                ["tesseract", tmp.name, "-", "-l", self.langs, "--psm", str(self.psm)],
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                # Its threads wait for each other: on a busy machine a cell took 20 s, not 0.1.
                env=os.environ | {"OMP_THREAD_LIMIT": "1"},
            )
        if proc.returncode != 0:
            raise RuntimeError(f"tesseract failed: {proc.stderr.strip()[-300:]}")
        return OCRResult(clean_ocr_text(proc.stdout), self.name, time.perf_counter() - t0)


class RapidOCREngine:
    """RapidOCR PP-OCRv5 (mobile det + Arabic rec) on onnxruntime. Benchmark only (D-018)."""

    name = "rapidocr-ppocrv5-arabic"

    def __init__(self) -> None:
        """Lazy: the ONNX sessions load on first use."""
        self._engine: Any = None
        self._lock = threading.Lock()

    def _load(self) -> Any:
        from rapidocr import RapidOCR
        from rapidocr.utils.typings import EngineType, LangDet, LangRec, ModelType, OCRVersion

        ort = EngineType.ONNXRUNTIME
        return RapidOCR(
            params={
                "Det.engine_type": ort,
                "Rec.engine_type": ort,
                "Cls.engine_type": ort,
                "Det.lang_type": LangDet.CH,
                "Det.ocr_version": OCRVersion.PPOCRV5,
                "Det.model_type": ModelType.MOBILE,
                "Rec.lang_type": LangRec.ARABIC,
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.model_type": ModelType.MOBILE,
            }
        )

    def read(self, image: Image.Image) -> OCRResult:
        """Recognise and join lines top-to-bottom."""
        with self._lock:
            if self._engine is None:
                self._engine = self._load()
        t0 = time.perf_counter()
        res = self._engine(image.convert("RGB"))
        text = "\n".join(res.txts or ())
        return OCRResult(clean_ocr_text(text), self.name, time.perf_counter() - t0)


def number_certainty(tokenizer: Any, ids: list[int], chosen: list[float]) -> dict[str, float]:
    """Every number of the output with the probability of its least certain token."""
    text, sure, part, low = "", [], [], 1.0
    for i, p in zip(ids, chosen, strict=False):
        part.append(i)
        low = min(low, p)
        piece = tokenizer.decode(part)
        if "\ufffd" in piece and len(part) < 4:  # half of an Arabic letter or digit
            continue
        text += piece
        sure += [low] * len(piece)
        part, low = [], 1.0
    out: dict[str, float] = {}
    for m in re.finditer(r"\d+(?:[.,/:٫٬-]\d+)*", text):
        p = round(min(sure[m.start() : m.end()]), 3)
        out[m.group(0)] = min(p, out.get(m.group(0), 1.0))
    return out


class _LocalVLM:
    """Shared loader for local transformers image-text-to-text models (CPU or CUDA)."""

    def __init__(
        self, path: Path, device: str, dtype: str = "auto", threads: int | None = None
    ) -> None:
        self.path, self.device, self.threads, self.dtype_name = path, device, threads, dtype
        self._model: Any = None
        self._processor: Any = None
        self._lock = threading.Lock()

    def _load(self) -> None:
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor

        if not self.path.exists():
            raise FileNotFoundError(f"model weights not found at {self.path} (run `make models`)")
        if self.threads:
            torch.set_num_threads(self.threads)
        if self.dtype_name == "auto":
            dtype = torch.bfloat16 if self.device == "cuda" else torch.float32
        else:
            dtype = getattr(torch, self.dtype_name)
        processor_cls: Any = AutoProcessor
        model_cls: Any = AutoModelForImageTextToText
        self._processor = processor_cls.from_pretrained(str(self.path), local_files_only=True)
        model = model_cls.from_pretrained(str(self.path), dtype=dtype, local_files_only=True)
        self._model = model.to(self.device).eval()

    def generate(
        self,
        image: Image.Image,
        prompt: str,
        max_new_tokens: int,
        chat_kwargs: dict[str, Any] | None = None,
        numbers: dict[str, float] | None = None,
    ) -> str:
        """The model's text. ``numbers`` is filled with how sure it was of every number."""
        import torch
        from transformers import LogitsProcessorList

        chosen: list[float] = []

        def note(_ids: Any, scores: Any) -> Any:
            chosen.append(float(scores[0].float().softmax(-1).max()))
            return scores

        with self._lock:
            if self._model is None:
                self._load()
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"type": "image", "image": image},
                        {"type": "text", "text": prompt},
                    ],
                }
            ]
            inputs = self._processor.apply_chat_template(
                messages,
                add_generation_prompt=True,
                tokenize=True,
                return_dict=True,
                return_tensors="pt",
                **(chat_kwargs or {}),
            ).to(self._model.device)
            with torch.inference_mode():
                out = self._model.generate(
                    **inputs,
                    max_new_tokens=max_new_tokens,
                    do_sample=False,
                    logits_processor=LogitsProcessorList([note] if numbers is not None else []),
                )
            ids = out[0, inputs["input_ids"].shape[1] :]
            if numbers is not None:
                numbers.update(number_certainty(self._processor.tokenizer, ids.tolist(), chosen))
            return str(self._processor.decode(ids, skip_special_tokens=True))


def _openai_vision(
    settings: Settings,
    group: str,
    image: Image.Image,
    prompt: str,
    max_tokens: int,
    extra_body: dict[str, Any] | None = None,
) -> str:
    """Call an OpenAI-compatible vision endpoint (vLLM or hosted), with the remote guard."""
    from openai import OpenAI

    cfg = getattr(settings, group)
    assert_endpoint_allowed(group, cfg.provider, cfg.base_url, settings)
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    client = OpenAI(
        base_url=cfg.base_url,
        api_key=cfg.api_key.get_secret_value() or "none",
        timeout=cfg.timeout_s,
        max_retries=1,
    )
    resp = client.chat.completions.create(
        model=cfg.model,
        temperature=0,
        max_tokens=max_tokens,
        extra_body=extra_body or {},
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": url}},
                    {"type": "text", "text": prompt},
                ],
            }
        ],
    )
    return resp.choices[0].message.content or ""


class NuqtaEngine:
    """Nuqta-Arabic-OCR (prompt, input size and greedy decoding per its model card)."""

    name = "nuqta-arabic-ocr"

    def __init__(self, settings: Settings) -> None:
        """Local weights or OpenAI-compatible endpoint, from OCR_* settings."""
        self.settings = settings
        cfg = settings.ocr
        self.remote = cfg.provider is ModelProvider.REMOTE or bool(cfg.base_url)
        self._local = (
            None if self.remote else _LocalVLM(cfg.local_path, cfg.device.value, cfg.dtype)
        )
        self.name = f"nuqta:{Path(str(cfg.model)).name}"

    def read(self, image: Image.Image) -> OCRResult:
        """Transcribe as written."""
        cfg = self.settings.ocr
        im = limit_pixels(image.convert("RGB"), cfg.max_pixels, page_like_upscale=True)
        t0 = time.perf_counter()
        numbers: dict[str, float] = {}
        if self._local is None:
            raw = _openai_vision(
                self.settings,
                "ocr",
                im,
                NUQTA_PROMPT,
                cfg.max_new_tokens,
                {"chat_template_kwargs": {"enable_thinking": False}},
            )
        else:
            raw = self._local.generate(
                im, NUQTA_PROMPT, cfg.max_new_tokens, {"enable_thinking": False}, numbers
            )
        text, looped = strip_repetition(raw)
        return OCRResult(
            clean_ocr_text(text),
            self.name,
            time.perf_counter() - t0,
            {"loop_guard_triggered": looped, "input_size": im.size, "numbers": numbers},
        )


class Describer(Protocol):
    """Describes an image (charts, diagrams) in a language, grounded on its OCR text."""

    name: str

    def describe(self, image: Image.Image, language: str, ocr_text: str = "") -> OCRResult:
        """Factual description of ``image``."""
        ...


class VisionDescriber:
    """Describes charts/diagrams with a vision-language model (VLM_* settings)."""

    def __init__(self, settings: Settings) -> None:
        """Local weights or OpenAI-compatible endpoint."""
        self.settings = settings
        cfg = settings.vlm
        self.remote = cfg.provider is ModelProvider.REMOTE or bool(cfg.base_url)
        self._local = (
            None if self.remote else _LocalVLM(cfg.local_path, cfg.device.value, cfg.dtype)
        )
        self.name = f"vlm:{Path(str(cfg.model)).name}"

    def describe(self, image: Image.Image, language: str, ocr_text: str = "") -> OCRResult:
        """Factual, OCR-grounded description in ``language`` ('ar' or 'en')."""
        cfg = self.settings.vlm
        im = limit_pixels(image.convert("RGB"), cfg.max_pixels)
        prompt = DESCRIBE_PROMPT.format(
            ocr=" | ".join(x for x in ocr_text.split("\n") if x.strip()) or "(no text found)",
            language=LANGUAGE_NAME.get(language, LANGUAGE_NAME["ar"]),
        )
        t0 = time.perf_counter()
        if self._local is None:
            raw = _openai_vision(self.settings, "vlm", im, prompt, cfg.max_new_tokens)
        else:
            raw = self._local.generate(im, prompt, cfg.max_new_tokens)
        text, looped = strip_repetition(raw)
        return OCRResult(
            text.strip(), self.name, time.perf_counter() - t0, {"loop_guard_triggered": looped}
        )


def build_ocr(settings: Settings, backend: str | None = None) -> OCREngine:
    """OCR engine selected by ``OCR_BACKEND`` (or ``backend`` for benchmarks)."""
    which = backend or settings.ocr.backend
    if which == "tesseract":
        return TesseractEngine(settings.ocr.tesseract_langs, settings.ocr.tesseract_psm)
    if which == "rapidocr":
        return RapidOCREngine()
    if which == "nuqta":
        return NuqtaEngine(settings)
    raise ValueError(f"unknown OCR backend {which!r}")

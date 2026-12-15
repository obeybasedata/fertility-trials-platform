"""English-only text for the website: automatic translation of non-English registry text.

Registries outside the US/EU (China, Japan, Iran …) sometimes hold titles, conditions or
interventions only in their own language. Every text that is not in a Latin script is translated
into English before a trial is saved; the original stays in the raw record ("original" fields).

Translation is done offline with the free Argos Translate / OPUS models, run directly through their
light engine (ctranslate2 + sentencepiece, no PyTorch). Models are downloaded once per run into
TRANSLATE_MODEL_DIR (the GitHub workflow caches that folder). Translations are remembered in
frontend/public/data/translation_cache.json, so each text is translated only once.
When a model cannot be loaded, the original text is kept and the record is marked
"translation pending", so nothing is silently lost.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import zipfile
from pathlib import Path
from typing import Any, Callable

MODEL_INDEX = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
MODEL_DIR = Path(os.environ.get("TRANSLATE_MODEL_DIR", Path.home() / ".cache" / "ftt-translate"))
CACHE_FILE = Path(__file__).resolve().parents[2] / "frontend" / "public" / "data" / "translation_cache.json"

# Unicode script ranges → language of the model used for them.
SCRIPTS: list[tuple[str, str]] = [
    ("ja", r"[぀-ヿ]"),                 # hiragana / katakana: Japanese (checked before Chinese)
    ("ko", r"[가-힯ᄀ-ᇿ]"),    # hangul
    ("zh", r"[一-鿿㐀-䶿]"),    # CJK ideographs
    ("fa", r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]"),  # Arabic script (Persian on IRCT)
    ("ru", r"[Ѐ-ӿ]"),
    ("th", r"[฀-๿]"),
]
PERSIAN_ONLY = re.compile(r"[پچژگکی]")


def detect_language(text: str) -> str | None:
    """Language code of the first non-Latin script found in the text, or None for English/Latin text."""
    if not text:
        return None
    for code, pattern in SCRIPTS:
        if len(re.findall(pattern, text)) >= 2:
            if code == "fa" and not PERSIAN_ONLY.search(text):
                return "ar"
            return code
    return None


def needs_translation(text: str) -> bool:
    return detect_language(text) is not None


def _split_sentences(text: str, limit: int = 400) -> list[str]:
    parts = re.split(r"(?<=[.!?؟。！？])\s*|\n+", text)
    out: list[str] = []
    for p in (x.strip() for x in parts):
        while len(p) > limit:
            out.append(p[:limit])
            p = p[limit:]
        if p:
            out.append(p)
    return out


class _ArgosModel:
    """One Argos model (.argosmodel zip): a ctranslate2 model plus its sentencepiece tokenizer."""

    def __init__(self, folder: Path):
        import ctranslate2
        import sentencepiece
        self.translator = ctranslate2.Translator(str(folder / "model"), device="cpu", inter_threads=2)
        sp_file = next(iter(folder.glob("**/sentencepiece.model")))
        self.sp = sentencepiece.SentencePieceProcessor(model_file=str(sp_file))

    def translate(self, text: str) -> str:
        sentences = _split_sentences(text)
        if not sentences:
            return text
        tokens = [self.sp.encode(s, out_type=str) for s in sentences]
        results = self.translator.translate_batch(tokens, beam_size=2, max_decoding_length=256)
        return " ".join(self.sp.decode(r.hypotheses[0]) for r in results).strip()


def _download_model(code: str) -> Path | None:
    """Fetch the <code>→en model once into MODEL_DIR. Returns its folder, or None."""
    target = MODEL_DIR / f"{code}_en"
    if (target / "model").exists():
        return target
    try:
        import httpx
        index = httpx.get(MODEL_INDEX, timeout=30, follow_redirects=True).json()
        pkg = next((p for p in index if p.get("from_code") == code and p.get("to_code") == "en"), None)
        if not pkg:
            return None
        blob = None
        for link in pkg.get("links", []):
            try:
                r = httpx.get(link, timeout=180, follow_redirects=True)
                r.raise_for_status()
                blob = r.content
                break
            except Exception:  # noqa: BLE001 - try the next mirror
                continue
        if blob is None:
            return None
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for name in z.namelist():
                rel = Path(*Path(name).parts[1:])  # drop the package's top folder
                if not rel.parts or name.endswith("/"):
                    continue
                dest = target / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(name))
        return target if (target / "model").exists() else None
    except Exception as exc:  # noqa: BLE001
        print(f"  translation model {code}->en unavailable: {type(exc).__name__}: {exc}")
        return None


class Translator:
    """Translate to English with a cache. `engine(code, text)` can be swapped in tests."""

    def __init__(self, engine: Callable[[str, str], str] | None = None, cache_file: Path | None = CACHE_FILE):
        self.cache_file = cache_file
        self.cache: dict[str, str] = {}
        if cache_file and cache_file.exists():
            try:
                self.cache = json.loads(cache_file.read_text(encoding="utf-8"))
            except ValueError:
                self.cache = {}
        self._engine = engine
        self._models: dict[str, Any] = {}
        self.translated = 0
        self.pending: set[str] = set()

    @staticmethod
    def _key(code: str, text: str) -> str:
        return code + ":" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]

    def _model(self, code: str):
        if code not in self._models:
            folder = _download_model(code)
            try:
                self._models[code] = _ArgosModel(folder) if folder else None
            except Exception as exc:  # noqa: BLE001
                print(f"  translation model {code}->en could not load: {exc}")
                self._models[code] = None
        return self._models[code]

    def to_english(self, text: str) -> tuple[str, bool]:
        """(English text, translated?). Text already in English comes back unchanged."""
        if not isinstance(text, str):
            return text, False
        code = detect_language(text)
        if not code:
            return text, False
        key = self._key(code, text)
        if key in self.cache:
            return self.cache[key], True
        try:
            if self._engine:
                out = self._engine(code, text)
            else:
                model = self._model(code)
                if model is None:
                    self.pending.add(code)
                    return text, False
                out = model.translate(text)
        except Exception as exc:  # noqa: BLE001
            print(f"  translation failed ({code}): {exc}")
            self.pending.add(code)
            return text, False
        if out and not needs_translation(out):
            self.cache[key] = out
            self.translated += 1
            return out, True
        self.pending.add(code)
        return text, False

    def save(self) -> None:
        if self.cache_file:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            self.cache_file.write_text(json.dumps(self.cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")


def english_record(trial: Any, translator: Translator) -> Any:
    """Translate the fields the website shows (title, conditions, interventions, sponsor, countries).
    Originals are kept in raw["original"]; raw["translated"] lists the fields that were translated."""
    original: dict[str, Any] = {}
    done: list[str] = []

    def tr(field: str, value: str) -> str:
        new, ok = translator.to_english(value)
        if ok:
            original.setdefault(field, value)
            done.append(field)
        return new

    trial.title = tr("title", trial.title)
    trial.sponsor = tr("sponsor", trial.sponsor)
    trial.conditions = [tr("conditions", c) for c in trial.conditions]
    trial.country_names = [tr("country_names", c) for c in trial.country_names]
    for item in trial.interventions:
        for k in ("name", "description"):
            if isinstance(item.get(k), str):
                item[k] = tr(f"interventions.{k}", item[k])
    left = [f for f, v in (("title", trial.title), ("conditions", " ".join(trial.conditions)),
                           ("interventions", " ".join(str(i.get("name", "")) for i in trial.interventions)))
            if needs_translation(v)]
    if original:
        trial.raw["original"] = original
        trial.raw["translated"] = sorted(set(done))
    if left:
        trial.raw["translation_pending"] = left
    return trial

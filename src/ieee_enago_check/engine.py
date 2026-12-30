"""Local language index and source locations, independent of any publisher score."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .grammar import OfflineGrammar, spelling
from .model import CATEGORIES, STYLE, Block, Document, Finding, InputError
from .rules import builtin, counted_text, masked, prose_text, sentences, word_count
from .technical import technical

WEIGHTS = {"correctness": 0.50, "readability": 0.25, "conciseness": 0.25}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inventory(path: Path, document: Document) -> list[dict[str, str]]:
    """Fingerprint every file read for this document, including nested TeX inputs."""
    base = path.absolute().parent.resolve()
    return [
        {"file": name, "sha256": sha256(base / name)}
        for name in sorted(
            {
                p.absolute().parent.resolve().joinpath(p.name).relative_to(base).as_posix()
                for p in document.sources
            }
        )
    ]


def score(counts: Counter, words: int) -> tuple[dict, int]:
    """An explicit, local density scale. Category penalties round up."""
    if words < 1:
        raise InputError("No scorable English prose was found.")
    scores = {k: max(0, 100 - (counts[k] * 1000 + words - 1) // words) for k in CATEGORIES}
    mean = sum(scores[k] * weight for k, weight in WEIGHTS.items())
    # Reserve 100 for a clean pass across all five categories.
    overall = min(round(mean), 99 if any(counts[c] for c in CATEGORIES) else 100)
    return {k: {"score": scores[k], "errors": counts[k]} for k in CATEGORIES}, overall


def _locate(block: Block, item: Finding, ordinal: int) -> dict:
    pre = block.text[: item.start]
    line = block.line if block.paragraph is not None else block.line + pre.count("\n")
    return {
        **asdict(item),
        "block": ordinal,
        "kind": block.kind,
        "source": block.source,
        "line": line,
        "page": block.page,
        "paragraph": block.paragraph,
        "match": block.text[item.start : item.end],
        "context": " ".join(block.text[max(0, item.start - 48) : item.end + 48].split()),
    }


def require_manuscript(document: Document) -> None:
    """Check the source tree before returning a score or verifying a record."""
    head = "\n".join(b.text.strip() for b in document.blocks[:5] if b.text.strip())
    if re.match(r"Language\s+check\s+report\s+File\b", head, re.I):
        raise InputError("This appears to be a saved report. Use the report command.")
    for warning in document.warnings:
        if warning.startswith(
            (
                "Missing TeX input",
                "Skipped circular input",
                "Skipped a non-TeX input",
                "Unresolved TeX input",
            )
        ):
            raise InputError(f"{warning} Resolve all TeX inputs before checking the document.")


def extraction_summary(document: Document) -> dict[str, int]:
    """Measure what's missing from prose without treating formulas as mistakes."""
    total = with_math = formulas = references = 0
    for block in document.blocks:
        if block.kind not in {"body", "abstract", "caption"}:
            continue
        references += len(block.reference_spans)
        text = masked(counted_text(block))
        formulas += text.count("⟨math⟩")
        for start, end in sentences(text):
            sentence = text[start:end]
            # An isolated display is not a prose sentence.
            if not re.search(r"[^\W\d_]", prose_text(sentence)):
                continue
            total += 1
            with_math += int("⟨math⟩" in sentence)
    return {
        "prose_sentences": total,
        "sentences_with_math": with_math,
        "math_placeholders": formulas,
        "reference_placeholders": references,
    }


def analyze(
    document: Document,
    path: Path | None,
    grammar: OfflineGrammar,
    ignored: set[str] | None = None,
) -> dict:
    """Analyze extracted text. Block numbers start at one. Spans are half-open."""
    require_manuscript(document)
    counts = Counter()
    findings = []
    words = 0
    prose = False
    ignored = ignored or set()
    info_seen = set()
    for i, block in enumerate(document.blocks, 1):
        text = block.text
        words += word_count(counted_text(block))
        if (
            not prose
            and block.kind not in {"table", "heading", "keywords", "title"}
            and re.search(r"[A-Za-z]{2,}", prose_text(text))
        ):
            prose = True
        candidates = [*builtin(block), *technical(block), *spelling(text, grammar.words)]
        for extra in grammar.suggestions(block):
            # One phrase can trigger several Harper rules. Preserve the
            # deterministic diagnosis and avoid duplicate suggestions.
            if any(
                (r.rule != "long-sentence" or extra.category == "readability")
                and r.start < extra.end
                and extra.start < r.end
                for r in candidates
            ):
                continue
            signature = (extra.rule, text[extra.start : extra.end].casefold(), extra.message)
            if signature in info_seen:
                continue
            info_seen.add(signature)
            candidates.append(extra)
        for finding in sorted(candidates, key=lambda f: (f.start, f.end, f.rule)):
            if finding.rule in ignored:
                continue
            if finding.severity != "info":
                counts[finding.category] += 1
            findings.append(_locate(block, finding, i))
    if not prose:
        message = "No English body text could be assessed."
        raise InputError(" ".join([message, *document.warnings]))
    categories, index = score(counts, words)
    sources = inventory(path, document) if path is not None else []
    advice = sum(f["severity"] == "info" for f in findings)
    return {
        "schema_version": 1,
        "tool_version": __version__,
        "mode": "offline_estimate",
        "engine": grammar.name,
        "document": path.name if path else "<stdin>",
        "sources": sources,
        "blocks": len(document.blocks),
        "words": words,
        "extraction": extraction_summary(document),
        "categories": categories,
        "local_score": index,
        "language_issues": sum(counts[c] for c in CATEGORIES),
        "style_issues": counts[STYLE],
        "advisories": advice,
        "weights": WEIGHTS,
        "ignored_rules": sorted(ignored),
        "warnings": document.warnings,
        "findings": findings,
    }

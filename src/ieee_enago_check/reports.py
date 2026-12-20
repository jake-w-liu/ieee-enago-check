"""Read an existing five-category language report. Never predict or fetch its contents."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .engine import inventory, require_manuscript, sha256
from .model import CATEGORIES, InputError
from .readers import extract, pdf_text

_LABELS = {c: c.replace("_", " ") for c in CATEGORIES}


def _single(pattern: str, text: str, name: str) -> str:
    matches = re.findall(pattern, text, flags=re.I | re.M)
    if len(matches) != 1:
        raise InputError(f"Expected one {name} in the report. Found {len(matches)}.")
    return matches[0].strip()


def _score(value: str) -> int:
    if not re.fullmatch(r"(?:0|[1-9][0-9]?|100)", value):
        raise InputError("Invalid category or global score in the report.")
    return int(value)


def parse_report(text: str) -> dict:
    # Layout extraction may split a label and its right-aligned score across
    # two rows. Avoid treating prose such as '0 to 100' as a category.
    raw = "\n".join(" ".join(s.split()) for s in text.splitlines() if s.strip())
    _single(r"^Language check report$", raw, "language check heading")
    title = _single(r"^[ \t]*File[ \t]*:?[ \t]+(.+)$", text, "file name")
    journal = _single(r"^Journal *:? +(.+)$", raw, "journal")
    date = _single(r"^Checked on *:? +(.+)$", raw, "check date")
    metadata, data = re.split(r"^Checked on *:? +.+$", raw, maxsplit=1, flags=re.I | re.M)
    # Metadata may itself contain category names. Do not discard any other
    # pre-date lines, which could conceal conflicting fields from a second table.
    if not re.fullmatch(
        r"Language check report\nFile *:? +[^\n]+\nJournal *:? +[^\n]+\n", metadata, re.I
    ):
        raise InputError("Unexpected content in the report header.")
    if len(re.findall(r"\bGlobal score\s*:", data, re.I)) != 1:
        raise InputError("Expected one global score field in the report.")
    total = r"\bGlobal score\s*:\s*(\S+)(?= *(?:$|(?:" + "|".join(_LABELS.values()) + r")\b))"
    overall = _score(_single(total, data, "global score"))
    data = re.sub(total, "", data, flags=re.I | re.M)
    labels = list(re.finditer(r"\b(?:" + "|".join(_LABELS.values()) + r")\b", data, re.I))
    if [m[0].lower() for m in labels] != list(_LABELS.values()):
        raise InputError("The five score headings are missing, repeated, or out of order.")
    if re.search(r"\b[0-9][0-9,]*\s+errors?\b", data[: labels[0].start()], re.I):
        raise InputError("Unexpected error count before the score headings.")
    categories = {}
    for index, (name, label) in enumerate(zip(CATEGORIES, labels, strict=True)):
        end = labels[index + 1].start() if index + 1 < len(labels) else len(data)
        section = data[label.end() : end]
        counts = list(re.finditer(r"(?<!\S)([0-9][0-9,]*)\s+errors?\b", section, re.I))
        if len(counts) != 1:
            raise InputError(f"Expected one error count under {_LABELS[name]}.")
        count = counts[0][1]
        if not re.fullmatch(r"(?:0|[1-9][0-9]{0,8}|[1-9][0-9]{0,2}(?:,[0-9]{3}){1,2})", count):
            raise InputError(f"Invalid error count under {_LABELS[name]}.")
        # A layout-preserving extraction can interleave a complete sentence from
        # the other column. The only number before the error count must be the
        # row score. Never promote a scale endpoint or denominator to a score.
        before_count = section[: counts[0].start()]
        match = re.fullmatch(
            r"\s*:?\s*(?:[^\d]*?[.!?]\s+)?([0-9]+)[ \t]*(?:\n[^\d]*)?",
            before_count,
        )
        if match is None:
            raise InputError(f"Missing or ambiguous {_LABELS[name]} score.")
        categories[name] = {"score": _score(match[1]), "errors": int(count.replace(",", ""))}
    return {
        "mode": "saved_report",
        "document": title,
        "journal": journal,
        "checked_on": date,
        "global_score": overall,
        "categories": categories,
    }


def read_report(path: Path) -> dict:
    if not path.is_file():
        raise InputError("Expected a saved report file.")
    digest = sha256(path)
    if path.suffix.lower() == ".pdf":
        text = pdf_text(path)
    elif path.suffix.lower() == ".txt":
        text = path.read_text(encoding="utf-8-sig")
    else:
        raise InputError(
            "Expected a downloaded report PDF or its layout-preserving .txt export."
        )
    if digest != sha256(path):
        raise InputError("The saved report changed during reading.")
    return {**parse_report(text), "report_sha256": digest}


def comparison(estimate: dict, saved: dict) -> dict:
    """Positive deltas mean a higher local value. Count every disagreement."""
    differences = {"global_score": estimate["local_score"] - saved["global_score"]}
    for name in CATEGORIES:
        for key in ("score", "errors"):
            differences[f"{name}.{key}"] = (
                estimate["categories"][name][key] - saved["categories"][name][key]
            )
    return {
        "global_and_category_values_match": not any(differences.values()),
        "local_minus_report": differences,
    }


def make_binding(path: Path, report: dict) -> dict:
    """The operator asserts source identity. The PDF itself has no source hash."""
    if path.name != report["document"]:
        raise InputError(
            "Use the original document whose exact file name appears in the report."
        )
    if not path.is_file():
        raise InputError("Expected the original file.")
    doc = extract(path)
    require_manuscript(doc)
    files = inventory(path, doc)
    return {
        "schema_version": 1,
        "mode": "user_paired_report",
        "source_sha256": next(p["sha256"] for p in files if p["file"] == path.name),
        "sources": files,
        "report": report,
    }


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"Duplicate key in the record: {key!r}.")
        result[key] = value
    return result


def verify_binding(path: Path, report_path: Path, record: Path) -> dict:
    if path.samefile(report_path):
        raise InputError("The manuscript and report must be separate files.")
    expected = make_binding(path, read_report(report_path))
    previous = json.loads(
        record.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object
    )
    if json.dumps(previous, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise InputError(
            "The document, report, or local record changed. Do not reuse the saved score."
        )
    return {
        **expected,
        "mode": "unchanged_pair",
    }

"""Read an existing five-category language report. Never predict or fetch its contents."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .engine import inventory, require_manuscript, sha256
from .model import CATEGORIES, InputError
from .readers import extract, pdf_text

_LABELS = {c: c.replace("_", " ") for c in CATEGORIES}
_CATEGORY = r"\b(?:" + "|".join(c.replace("_", r"\s+") for c in CATEGORIES) + r")\b"
_GLOBAL = r"\bGlobal\s+score\s*:"
_NUMBER_MARKS = r"[+−–—±./%,-]+"


def _header(text: str) -> tuple[str, str, str, str]:
    """Read the four rows in order, retaining spaces inside the filename."""
    if re.search(r"[\x00-\x08\x0b\x0e-\x1f\x7f]", text):
        raise InputError("The report contains binary data or unexpected control characters.")
    lines = [s.strip() for s in text.removeprefix("\ufeff").splitlines() if s.strip()]
    if len(lines) < 4 or not re.fullmatch(r"Language\s+check\s+report", lines[0], re.I):
        raise InputError("Expected a language check report heading.")
    fields = []
    for label, line in zip(("File", "Journal", "Checked on"), lines[1:4], strict=True):
        pattern = label.replace(" ", r"\s+") + r"(?:\s*:\s*|\s+)([^\s:].*)"
        match = re.fullmatch(pattern, line, re.I)
        if not match:
            raise InputError(f"Missing or invalid {label} field in the report header.")
        fields.append(match[1] if label == "File" else " ".join(match[1].split()))
    title, journal, date = fields
    data = "\n".join(" ".join(line.split()) for line in lines[4:])
    if re.search(
        r"^(?:Language check report$|(?:File|Journal|Checked on)(?: |:|$))", data, re.I | re.M
    ):
        raise InputError("Repeated report header or metadata.")
    if re.search(rf"{_GLOBAL}|{_CATEGORY}|\b[0-9,]+ errors?\b", date, re.I):
        raise InputError("Unexpected score field in the check date.")
    return title, journal, date, data


def _check_annotation(text: str) -> None:
    """Only explicit scale and page references may add numbers between fields."""
    scale = r"\b(?:between\s+0\s+and\s+100|0(?:\s+to\s+|\s*[-–]\s*)100)\b(?!\s+errors?\b)"
    text = re.sub(scale, "", text, flags=re.I)
    text = re.sub(r"^Page [0-9]+(?: of [0-9]+)?$", "", text, flags=re.I | re.M)
    if re.search(r"\d", text):
        raise InputError("Unexpected numeric content outside the score and count fields.")


def _score(value: str) -> int:
    if not re.fullmatch(r"(?:0|[1-9][0-9]?|100)", value):
        raise InputError("Invalid category or global score in the report.")
    return int(value)


def _category_values(section: str, label: str) -> dict[str, int]:
    counts = list(re.finditer(r"(?<!\S)([0-9][0-9,]*)\s+errors?\b", section, re.I))
    if len(counts) != 1:
        raise InputError(f"Expected one error count under {label}.")
    _check_annotation(section[counts[0].end() :])
    count = counts[0][1]
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,8}|[1-9][0-9]{0,2}(?:,[0-9]{3}){1,2})", count):
        raise InputError(f"Invalid error count under {label}.")
    # A layout-preserving extraction can interleave a complete sentence from
    # the other column. The only number before the error count must be the
    # row score. Never promote a scale endpoint or denominator to a score.
    before_count = section[: counts[0].start()]
    match = re.fullmatch(
        r"\s*:?\s*(?:(?P<aside>\D*?[.!?])\s+)?(?P<score>[0-9]+) *(?:\n\D*)?",
        before_count,
    )
    if (
        match is None
        or (match["aside"] and not any(c.isalpha() for c in match["aside"]))
        # A detached sign belongs to the number, even after extraction.
        or re.search(rf"(?<!\S){_NUMBER_MARKS} *$", before_count, re.M)
    ):
        raise InputError(f"Missing or ambiguous {label} score.")
    return {"score": _score(match["score"]), "errors": int(count.replace(",", ""))}


def parse_report(text: str) -> dict:
    title, journal, date, data = _header(text)
    # A score may sit in the left column alongside a category heading.
    if len(re.findall(_GLOBAL, data, re.I)) != 1:
        raise InputError("Expected one global score field in the report.")
    total = re.compile(rf"{_GLOBAL}\s*(\S+)(?= *(?:$|{_CATEGORY}))", re.I | re.M)
    match = total.search(data)
    if not match or re.match(rf"\s*{_NUMBER_MARKS}(?=\s|$)", data[match.end() :]):
        raise InputError("Missing or ambiguous global score.")
    overall = _score(match[1])
    data = total.sub("", data)
    labels = list(re.finditer(_CATEGORY, data, re.I))
    if [" ".join(m[0].lower().split()) for m in labels] != list(_LABELS.values()):
        raise InputError("The five score headings are missing, repeated, or out of order.")
    _check_annotation(data[: labels[0].start()])
    categories = {}
    for index, (name, label) in enumerate(zip(CATEGORIES, labels, strict=True)):
        end = labels[index + 1].start() if index + 1 < len(labels) else len(data)
        section = data[label.end() : end]
        categories[name] = _category_values(section, _LABELS[name])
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
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise InputError("Save the report text as UTF-8 before reading it.") from exc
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
    digest = report.get("report_sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise InputError("Read the original report file before recording a pairing.")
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
    if not record.is_file():
        raise InputError("Expected a saved pairing record.")
    try:
        previous = json.loads(
            record.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object
        )
        # Distinguish JSON booleans and floats from integers, even when values
        # like true, 1.0 and 1 would compare equal in Python.
        canonical = json.dumps(previous, sort_keys=True, allow_nan=False)
    except InputError:
        raise
    except (ValueError, RecursionError) as exc:
        raise InputError("The pairing record is not valid UTF-8 JSON.") from exc
    expected = make_binding(path, read_report(report_path))
    if canonical != json.dumps(expected, sort_keys=True):
        raise InputError(
            "The document, report, or local record changed. Do not reuse the saved score."
        )
    return {
        **expected,
        "mode": "unchanged_pair",
    }

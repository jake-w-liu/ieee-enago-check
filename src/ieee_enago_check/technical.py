"""Narrow checks for scholarly prose. Equation-loss hints never count as errors."""

from __future__ import annotations

import re
from collections.abc import Iterator
from fractions import Fraction

from .model import Block, Finding
from .rules import masked, sentences

# Require a numbered subject at the start of a sentence. In "The difference
# between Tables 2 and 3 is small", the subject is the difference.
_INDEX = r"(?:\d+[a-z]?(?:\([a-z]\))?|\(\d+[a-z]?\)|[IVX]+)"
_ONE = rf"(?:Fig\.|Figure|Table|Eq\.|Equation|Section)\s+{_INDEX}"
_MANY = rf"(?:Figs\.|Figures|Tables|Eqs\.|Equations|Sections)\s+{_INDEX}(?:\s+and\s+|\s*[–-]\s*){_INDEX}"
_REFERENCE = re.compile(rf"(?:(?P<single>{_ONE})|{_MANY})\s+(?P<verb>[a-z]+)\b(?!-)")
_VERBS = {
    **{w: w + "s" for w in "give show describe define provide illustrate contain".split()},
    "are": "is",
    "were": "was",
    "have": "has",
}
_REVERSE = {v: k for k, v in _VERBS.items()}
_RANGE = re.compile(
    r"\b(?:range[sd]?|ranging|vary|varies|varied|varying)\s+"
    r"(between\s+⟨math⟩\s+to\s+⟨math⟩)(?=[.,;)]|$)",
    re.I,
)
_CONTRAST = re.compile(r"(?<=[\w⟩)])\s+(whereas)\s+(?:the|an?|this|these|we|they|it|our)\b")
_RATE = r"(\d{1,3}(?:\.\d{1,6})?)\s*%"
_CHANGE = re.compile(
    rf"\bfrom\s+{_RATE}\s+to\s+{_RATE},\s+an?\s+(increase|decrease)\s+of\s+{_RATE}(?=[.,;)]|$)",
    re.I,
)
_EQUATION = re.compile(
    r"(?:^|\b(?:Thus|Hence|Therefore|Consequently),?\s+)"
    r"⟨math⟩\s+(?:is|are|equals|denotes|defines|represents|bounds|scales|weights|multiplies|exceeds)\s+⟨math⟩"
    r"|^(?:At|For|With|Under|Near|Above|Below|Beyond|Within)\s+⟨math⟩(?:\s+⟨math⟩)?\s+(?:we|they|I)\b"
    r"|\b(?:is|are|was|were|gives?|yields?)\s+\[\d+(?:[,–-][^\]\n]{1,60})?\]"
    r"[ \t]*\n[ \t]*⟨math⟩"
)


def _point_change(m: re.Match[str]) -> bool:
    """Only flag a point difference inconsistent with any rounded relative rate."""
    values = m.group(1, 2, 4)
    a, b, change = map(Fraction, values)
    if m[3].lower() == "decrease":
        change = -change
    if not (0 < a <= 100 and b <= 100 and change and b - a == change):
        return False
    # Allow half a unit in the last printed position for each of the three rates.
    da, db, dc = (Fraction(1, 2 * 10 ** len(v.partition(".")[2])) for v in values)
    low = 100 * ((b - db) / (a + da) - 1)
    high = 100 * ((b + db) / (a - da) - 1)
    return high < change - dc or low > change + dc


def technical(block: Block) -> Iterator[Finding]:
    """Yield half-open Unicode spans in the extracted block."""
    if block.kind not in {"body", "abstract", "caption"}:
        return
    text = masked(block.text)
    for m in _RANGE.finditer(text):
        yield Finding(
            "symbolic-range",
            "correctness",
            *m.span(1),
            "The range mixes two constructions.",
            "Pair ‘between’ with ‘and’ or ‘from’ with ‘to’.",
        )
    for m in _CHANGE.finditer(text):
        if _point_change(m):
            yield Finding(
                "percentage-points",
                "readability",
                *m.span(),
                "The stated change matches the difference in percentage points.",
                "Check whether you mean percentage points or a relative change from the starting value.",
                "info",
            )
    for left, right in sentences(text):
        sentence = text[left:right].lstrip()
        offset = right - len(sentence)
        reference = _REFERENCE.match(sentence)
        if reference:
            forms = _VERBS if reference["single"] else _REVERSE
            if verb := forms.get(reference["verb"]):
                start, end = reference.span("verb")
                yield Finding(
                    "reference-agreement",
                    "correctness",
                    offset + start,
                    offset + end,
                    "Check agreement with the numbered subject.",
                    verb,
                )
        for m in _CONTRAST.finditer(sentence):
            if len(sentence[: m.start()].split()) >= 3:
                yield Finding(
                    "contrast-comma",
                    "readability",
                    offset + m.start(1),
                    offset + m.end(1),
                    "A comma may help separate two contrasting clauses.",
                    "If both clauses have a verb, consider a comma before ‘whereas’.",
                    "info",
                )
        for m in _EQUATION.finditer(sentence):
            if re.search(r"\b(?:Here|Then)\s+⟨math⟩\s+$", sentence[: m.start()]):
                continue
            yield Finding(
                "equation-context",
                "readability",
                offset + m.start(),
                offset + m.end(),
                "A text-only copy may lose the quantities that connect these words.",
                "Check the extracted sentence with its equations visible.",
                "info",
            )

"""Optional in-process Harper suggestions for language that needs human review."""

from __future__ import annotations

import re
from collections.abc import Iterator
from importlib.metadata import version

from .model import Block, Finding, InputError
from .rules import masked

_CATEGORY = {
    "Redundancy": "conciseness",
    "Readability": "readability",
    "Style": "formal_tone",
    "Wordiness": "conciseness",
}
# A dictionary miss in research prose may be a new technical term. Do not
# silently let it change the index. These mistakes have a stronger signal.
_TYPOS = {
    "teh": "the",
    "recieve": "receive",
    "recieved": "received",
    "occured": "occurred",
    "seperate": "separate",
    "seperately": "separately",
    "writting": "writing",
    "definately": "definitely",
    "thier": "their",
    "wich": "which",
    "comparision": "comparison",
    "contant": "constant",
    "resutls": "results",
    "accomodate": "accommodate",
    "similiar": "similar",
    "alot": "a lot",
    "paramter": "parameter",
    "enviroment": "environment",
    "succesful": "successful",
    "experiement": "experiment",
    "becuase": "because",
    "relevent": "relevant",
    "anaysis": "analysis",
    "langauge": "language",
    "approch": "approach",
    "temperture": "temperature",
    "accurracy": "accuracy",
    "measurment": "measurement",
}
_SPELL = re.compile(r"\b(?ai:" + "|".join(_TYPOS) + r")\b")


def spelling(text: str, dictionary: set[str]) -> Iterator[Finding]:
    for m in _SPELL.finditer(masked(text)):
        word = m[0].lower()
        if word in dictionary or m[0].isupper():
            continue
        replacement = _TYPOS[word]
        if m[0].istitle():
            replacement = replacement.capitalize()
        yield Finding("spelling", "correctness", *m.span(), "Check this spelling.", replacement)


class OfflineGrammar:
    """Initialize the dictionary once, even for a batch of manuscripts."""

    def __init__(self, engine: str, dictionary: set[str]):
        self.words = dictionary
        self.name = "builtin"
        self.backend = None
        if engine == "builtin":
            return
        try:
            from harper import Dialect, Language, Linter
        except ImportError as exc:
            if engine == "harper" or exc.name != "harper":
                raise InputError(
                    "Harper is unavailable. Install the grammar extra or select --engine builtin."
                ) from exc
            return
        self.backend = Linter(dialect=Dialect.AMERICAN)
        self.language = Language.PLAINTEXT
        self.name = "builtin+harper-py-" + version("harper-py")
        if dictionary:
            self.backend.import_words(sorted(dictionary))

    def suggestions(self, block: Block) -> Iterator[Finding]:
        if self.backend is None or block.kind in {"table", "keywords"}:
            return
        # Do not lint placeholders or turn an equation into a missing word.
        text = masked(block.text)
        for lint in self.backend.lint(text, language=self.language, dedup=False):
            first, last = lint.span.start, lint.span.end
            problem = text[first:last]
            if (
                not problem.strip()
                or problem.casefold() in self.words
                or "⟨" in problem
                or "⟩" in problem
                or lint.lint_kind == "Formatting"
            ):
                continue
            if lint.lint_kind in {"Typo", "Spelling", "Capitalization"} and (
                problem.isupper() or any(c.isdigit() for c in problem) or len(problem) < 2
            ):
                continue
            replacement = ""
            if lint.suggestions:
                fix = lint.suggestions[0]
                if fix.kind.name == "REMOVE":
                    replacement = "Remove this text."
                elif fix.kind.name == "INSERT_AFTER":
                    replacement = problem + fix.replacement_text
                elif fix.kind.name == "REPLACE":
                    replacement = fix.replacement_text
            yield Finding(
                "harper-" + lint.lint_kind.lower(),
                _CATEGORY.get(lint.lint_kind, "correctness"),
                first,
                last,
                lint.message,
                replacement,
                "info",
            )

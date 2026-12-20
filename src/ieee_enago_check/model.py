"""Shared types. Offsets are zero-based Unicode offsets into extracted prose."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

CATEGORIES = ("correctness", "readability", "conciseness", "formal_tone", "inclusive_language")
STYLE = "ieee_style"


@dataclass(frozen=True)
class Block:
    text: str
    source: str
    line: int = 1
    kind: str = "body"
    page: int | None = None
    paragraph: int | None = None
    # Only the TeX reader creates these markers. Literal digits still count.
    reference_spans: tuple[tuple[int, int], ...] = ()
    numeric_math: tuple[tuple[int, int], ...] = ()


@dataclass
class Document:
    blocks: list[Block]
    warnings: list[str] = field(default_factory=list)
    sources: list[Path] = field(default_factory=list)


@dataclass(frozen=True)
class Finding:
    rule: str
    category: str
    start: int
    end: int
    message: str
    suggestion: str = ""
    severity: str = "warning"


class InputError(ValueError):
    """The input is unavailable or cannot be interpreted reliably."""

"""Extract prose from local UTF-8 LaTeX sources without running TeX."""

from __future__ import annotations

import re
import unicodedata
from collections import ChainMap
from pathlib import Path

from .model import Block, Document, InputError

# Commands consume their escaped character before the lexer considers comments.
_TOKEN = re.compile(
    r"\\verb\*?([^a-zA-Z\s])[^\n]*?\1|\\(?:[a-zA-Z@]+\*?|.)|"
    r"%[^\n]*(?:\n[ \t]*)?|\s+|[][{}$~]|[^\\%$~\s{}\[\]]+",
    re.S,
)
_MATH = "⟨math⟩"
_NUMBER = re.compile(
    r"\s*[+\-−]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[eE][+\-]?\d+)?\s*"
)
_MACRO_NAME = re.compile(r"\\[a-zA-Z]+")
_ACCENTS = {
    "`": "\u0300",
    "'": "\u0301",
    "^": "\u0302",
    "~": "\u0303",
    "=": "\u0304",
    "u": "\u0306",
    ".": "\u0307",
    '"': "\u0308",
    "r": "\u030a",
    "H": "\u030b",
    "v": "\u030c",
    "d": "\u0323",
    "c": "\u0327",
    "k": "\u0328",
    "b": "\u0331",
}
_INPUTS = {"input", "include", "subfile"}
_DISPLAY_END = re.compile(
    r"([.,;:!?])(?:\s|\\(?:end|label|tag\*?)\s*\{[^{}]*\}|\\(?:nonumber|notag)\b|\\\\)*\Z"
)
_DISPLAY = set(
    "equation align alignat aligned gather multline displaymath flalign "
    "eqnarray IEEEeqnarray IEEEeqnarraybox split array".split()
)
_OMIT = {
    "graphics": "tikzpicture picture pgfpicture axis",
    "table cells": "tabular tabularx tabulary longtable arraytabular IEEEeqnarrayboxm",
    "code": "verbatim Verbatim lstlisting minted algorithm algorithmic",
    "bibliography": "thebibliography references bibliography",
    "author biographies": "IEEEbiography IEEEbiographynophoto",
    "comments": "comment",
}
_SKIP = {name: what for what, names in _OMIT.items() for name in names.split()}
_BLOCKS = {
    **dict.fromkeys(
        "part chapter section subsection subsubsection paragraph subparagraph".split(),
        "heading",
    ),
    **dict.fromkeys(("caption", "captionof", "subcaption"), "caption"),
    "title": "title",
    "abstract": "abstract",
    "IEEEtitleabstractindextext": "body",
}
_ROLES = {"abstract": "abstract", "IEEEkeywords": "keywords", "keywords": "keywords"}
_CONTAINERS = set(
    "table figure itemize enumerate description center quote quotation proof IEEEproof".split()
)
_PRIMITIVES = {"def", "gdef", "edef", "xdef"}
_DEFINITIONS = {
    "newcommand",
    "renewcommand",
    "providecommand",
    "DeclareRobustCommand",
} | _PRIMITIVES
_PREAMBLE = {
    "author",
    "thanks",
    "title",
    "IEEEtitleabstractindextext",
    "begin",
    "input",
    "include",
    "iffalse",
} | _DEFINITIONS
_BREAKS = set("item par newpage clearpage smallskip medskip bigskip".split())
_REFERENCES = set(
    "cite citep citet citealp citealt parencite textcite ref eqref pageref autoref cref Cref".split()
)
_FORMAT = set(
    "textbf textit textsl textsc texttt textsf textrm textnormal textup emph "
    "mbox hbox underline MakeUppercase MakeLowercase textsuperscript textsubscript "
    "IEEEPARstart IEEEraisesectionheading "
    "it bf em rm sc tt bfseries itshape sffamily normalfont "
    "centering raggedright raggedleft footnotesize scriptsize small large Large "
    "normalsize protect maketitle noindent indent leavevmode relax balance "
    "IEEEdisplaynontitleabstractindextext IEEEpeerreviewmaketitle".split()
)
_IGNORE = {
    0: "printbibliography hyperref",
    1: "author thanks date label index pagestyle thispagestyle markright vspace hspace "
    "url path href textcolor color rotatebox scalebox phantom hphantom vphantom "
    "IEEEtriggercmd IEEEtriggeratref IEEEpubid documentclass usepackage graphicspath "
    "bibliography bibliographystyle addbibresource includegraphics nocite",
    2: "markboth setlength addtolength resizebox",
    3: "definecolor",
}
_DROP = {name: n for n, names in _IGNORE.items() for name in names.split()}
_LITERAL = {
    **{c: c for c in "%&$_#{}"},
    **dict.fromkeys(("\\", " ", ",", ";", ":", "quad", "qquad", "newline", "linebreak"), " "),
    "ldots": "…",
    "dots": "…",
    "LaTeX": "LaTeX",
    "TeX": "TeX",
    "textendash": "–",
    "textemdash": "—",
    "textbackslash": "\\",
    "textasciitilde": "~",
    "textregistered": "®",
    "copyright": "©",
    "-": "",
    "@": "",
}
Token = tuple[str, int]


def _typography(text: str) -> str:
    return (
        text.replace("---", "—")
        .replace("--", "–")
        .replace("~", " ")
        .replace("``", "“")
        .replace("''", "”")
    )


def _literal_text(body: list[Token]) -> str | None:
    """Accept plain text and escaped punctuation only. Never re-lex a replacement."""
    parts = []
    for token, _ in body:
        if token in ("{", "}"):
            continue  # Pure grouping, e.g. 1{,}200.
        if token.startswith("\\"):
            if token not in (r"\%", r"\&", r"\$", r"\_", r"\#"):
                return None
            parts.append(token[1:])
        elif any(c in token for c in "$#^_&") or token.count("\n") >= 2:
            return None
        else:
            parts.append(_typography(token))
    # Physical lines in a definition must not offset later diagnostics at its use site.
    return " ".join("".join(parts).split()) or None


def _lex(text: str) -> list[Token]:
    tokens = []
    line = 1
    for match in _TOKEN.finditer(text):
        value = match[0]
        if not value.startswith("%"):
            tokens.append((value, line))
        line += value.count("\n")
    return tokens


class _Cursor:
    """Consume tokens, retaining original line numbers even inside groups."""

    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.i = 0

    def peek(self) -> str:
        return self.tokens[self.i][0] if self.i < len(self.tokens) else ""

    def next(self) -> Token:
        token = self.tokens[self.i]
        self.i += 1
        return token

    def group(self, left: str = "{") -> list[Token] | None:
        old = self.i
        while self.peek().isspace():
            self.i += 1
        if self.peek() != left:
            self.i = old
            return None
        self.i += 1
        start = self.i
        ends = ["}" if left == "{" else "]"]
        while self.peek():
            token, _ = self.next()
            if token == ends[-1]:
                ends.pop()
                if not ends:
                    return self.tokens[start : self.i - 1]
            elif token == "{" or (token == "[" and ends[-1] == "]"):
                ends.append("}" if token == "{" else "]")
        raise InputError(f"Unclosed {left} group on line {self.tokens[start - 1][1]}.")

    def arg(self) -> str:
        return "".join(t for t, _ in self.group() or []).strip()

    def filename(self) -> str:
        while self.peek().isspace():
            self.next()
        if self.peek() == "{":
            return self.arg()
        return self.next()[0] if self.peek() else ""

    def options(self) -> None:
        while self.group("[") is not None:
            pass

    def definition(self, cmd: str) -> tuple[str, str | None]:
        while self.peek().isspace():
            self.next()
        if cmd in _PRIMITIVES:
            name = self.peek()
            while self.peek() and self.peek() != "{":
                self.next()
            self.group()
            return name, None
        if not self.peek():
            return "", None
        name = self.arg() if self.peek() == "{" else self.next()[0]
        parameters = self.group("[")
        default = self.group("[")
        body = self.group()
        if (
            not body
            or not _MACRO_NAME.fullmatch(name)
            or default is not None
            or (parameters is not None and "".join(t for t, _ in parameters).strip() != "0")
        ):
            return name, None
        return name, _literal_text(body)

    def accent(self, cmd: str) -> str | None:
        """Consume one TeX letter, leaving any unbraced word tail in the cursor."""
        old = self.i
        group = self.group()
        if group is not None:
            base = "".join(t for t, _ in group)
        else:
            while self.peek().isspace():
                self.next()
            if not self.peek():
                self.i = old
                return None
            token, line = self.next()
            base = token if token.startswith("\\") else token[0]
        base = {r"\i": "i", r"\j": "j"}.get(base, base)
        if len(base) != 1 or not base.isalpha():
            self.i = old
            return None
        if group is None and not token.startswith("\\") and len(token) > 1:
            self.i -= 1
            self.tokens[self.i] = (token[1:], line)
        return unicodedata.normalize("NFC", base + _ACCENTS[cmd])

    def until(self, end: str, env: str = "") -> str:
        start = self.i
        depth = 1
        while self.peek():
            i = self.i
            token, _ = self.next()
            if env:
                if token not in ("\\begin", "\\end") or self.arg() != env:
                    continue
                depth += 1 if token == "\\begin" else -1
                if depth:
                    continue
            elif end == "\\fi":
                if token.startswith("\\if"):
                    depth += 1
                elif token == end:
                    depth -= 1
                if depth:
                    continue
            elif token == "$" and end == "$$" and self.peek() == "$":
                self.i += 1
            elif token != end:
                continue
            return "".join(t for t, _ in self.tokens[start:i])
        line = self.tokens[start - 1][1]
        raise InputError(f"Missing {env or end} terminator after line {line}.")


class _Reader:
    def __init__(self, root: Path):
        self.root = root
        self.doc = Document([])
        self.stack: list[Path] = []
        self.bytes_left = 16 * 1024 * 1024
        self.unread_directives = 0
        self.macros: ChainMap[str, str | None] = ChainMap()

    def literal(self, token: str) -> str | None:
        value = self.macros.get(token)
        if value is not None:
            self.bytes_left -= len(value.encode("utf-8"))
            if self.bytes_left < 0:
                raise InputError("Expanded TeX size exceeds the reader's limit.")
            self.warn(
                "Literal macros are mapped to their use sites. Check definitions before editing."
            )
        return value

    def warn(self, message: str) -> None:
        if message not in self.doc.warnings:
            self.doc.warnings.append(message)

    def read(self, name: str, kind: str = "body", preamble: bool = False) -> None:
        relative = Path(name)
        if (
            not relative.parts
            or relative.is_absolute()
            or ".." in relative.parts
            or any(c in name for c in "\\|:\x00")
        ):
            raise InputError("Only literal local TeX input paths are allowed.")
        if not relative.suffix:
            relative = relative.with_suffix(".tex")
        if relative.suffix.lower() not in {".tex", ".ltx"}:
            self.warn("Skipped a non-TeX input.")
            return
        # TeX normally resolves inputs from the main file's directory. Also
        # accept a sibling of a nested source when the first path is absent.
        bases = [self.root]
        if self.stack and self.stack[-1].parent != self.root:
            bases.append(self.stack[-1].parent)
        for base in bases:
            path = base
            for part in relative.parts:
                path /= part
                if path.is_symlink():
                    raise InputError("Symbolic links are not allowed in TeX input paths.")
            if path.is_file():
                break
        else:
            if not self.stack:
                raise InputError(f"Cannot read TeX source {name}.")
            self.warn(f"Missing TeX input {name}.")
            return
        if path in self.stack:
            self.warn(f"Skipped circular input {name}.")
            return
        if len(self.stack) >= 40 or path.stat().st_size > self.bytes_left:
            raise InputError("TeX input nesting or expanded size exceeds the reader's limit.")
        data = path.read_bytes()
        self.bytes_left -= len(data)
        tokens = _lex(data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n"))
        # A literal input inside a skipped table, formula or macro can change the
        # document. Never follow it from an omitted region or certify a partial tree.
        self.unread_directives += sum(
            t.startswith("\\") and t[1:].removesuffix("*") in _INPUTS for t, _ in tokens
        )
        if not self.stack:
            preamble = "\\begin{document}" in "".join(t for t, _ in tokens if not t.isspace())
        if path not in self.doc.sources:
            self.doc.sources.append(path)
        self.stack.append(path)
        self.parse(tokens, kind, preamble=preamble)
        self.stack.pop()

    def parse(
        self,
        tokens: list[Token],
        kind: str,
        *,
        preamble: bool = False,
        depth: int = 0,
    ) -> None:
        if depth > 40:
            raise InputError("Too many nested TeX prose groups.")
        cursor = _Cursor(tokens)
        outer = self.macros
        if depth:
            self.macros = outer.new_child()
        scope_depth = len(self.macros.maps)
        roles: list[str] = []
        source = self.stack[-1].relative_to(self.root).as_posix()
        parts: list[str] = []
        markers: dict[int, str] = {}
        start = mapped_line = 0

        def scope(opening: bool) -> None:
            if opening:
                if len(self.macros.maps) >= 40:
                    raise InputError("Too many nested TeX prose groups.")
                self.macros = self.macros.new_child()
            elif len(self.macros.maps) > scope_depth:
                self.macros = self.macros.parents

        def flush() -> None:
            nonlocal start
            text = "".join(parts).rstrip()
            if text and text.replace(_MATH, "").strip(" .,;:!?"):
                refs, numbers = [], []
                if markers:
                    # Line padding is finalized by emit(), so measure spans here.
                    pos = 0
                    for index, part in enumerate(parts):
                        if index in markers:
                            spans = refs if markers[index] == "ref" else numbers
                            spans.append((pos, pos + len(part)))
                        pos += len(part)
                self.doc.blocks.append(
                    Block(
                        text,
                        source,
                        start,
                        kind,
                        reference_spans=tuple(refs),
                        numeric_math=tuple(numbers),
                    )
                )
            parts.clear()
            markers.clear()
            start = 0

        def emit(text: str) -> None:
            nonlocal start, mapped_line
            if text.isspace():
                if parts and parts[-1] != " ":
                    parts.append(" ")
                return
            if not text:
                return
            if not start:
                start = mapped_line = line
            # Defer any line jump until a natural word boundary. This keeps
            # punctuation attached even after a multiline inline expression.
            if parts and parts[-1] == " " and line > mapped_line:
                parts[-1] = "\n" * (line - mapped_line)
                mapped_line = line
            parts.append(text)

        def math(content: str, display: bool) -> None:
            self.warn(
                "Math is represented by ⟨math⟩. Check mathematical expressions separately."
            )
            if display:
                final = _DISPLAY_END.search(content)
                emit(" ")
                emit(_MATH + (final[1] if final else ""))
                if not cursor.peek().startswith((".", ",", ";", ":", "!", "?")):
                    emit(" ")
            else:
                value = content.strip().removesuffix("{}")
                if _MACRO_NAME.fullmatch(value):
                    value = self.literal(value) or value
                if _NUMBER.fullmatch(value.replace("{,}", ",")):
                    markers[len(parts)] = "number"
                emit(_MATH)

        while cursor.peek():
            token, line = cursor.next()
            cmd = token[1:].removesuffix("*") if token.startswith("\\") else ""
            if token in ("{", "}") or cmd in ("begingroup", "endgroup"):
                scope(token == "{" or cmd == "begingroup")
                continue
            if preamble and cmd not in _PREAMBLE:
                continue
            if token.isspace():
                if token.count("\n") >= 2:
                    flush()
                else:
                    emit(" ")
            elif token == "$" or cmd in ("(", "["):
                double = token == "$" and cursor.peek() == "$"
                if double:
                    cursor.next()
                end = {"(": "\\)", "[": "\\]"}.get(cmd, "$$" if double else "$")
                math(cursor.until(end), double or cmd == "[")
            elif not cmd:
                emit(_typography(token))
            elif cmd in ("begin", "end"):
                raw = cursor.arg()
                env = raw.removesuffix("*")
                if env == "document":
                    if cmd == "end":
                        break
                    preamble = False
                elif env in _SKIP:
                    cursor.until("", raw)
                    self.warn(f"Skipped {_SKIP[env]}.")
                elif preamble:
                    continue
                elif env in _DISPLAY or env == "math":
                    math(cursor.until("", raw), env != "math")
                else:
                    flush()
                    scope(cmd == "begin")
                    if cmd == "begin":
                        cursor.options()
                        roles.append(kind)
                        kind = _ROLES.get(env, kind)
                    elif roles:
                        kind = roles.pop()
                    if env not in _ROLES and env not in _CONTAINERS:
                        self.warn(f"Unknown environment {env}. Review its extracted text.")
            elif cmd in _BLOCKS:
                flush()
                if cmd == "captionof":
                    cursor.arg()
                cursor.options()
                group = cursor.group()
                if group is None:
                    self.warn(f"Missing text for {cmd} at {source}:{line}.")
                elif cmd in ("chapter", "section") and "".join(
                    t for t, _ in group
                ).strip().casefold() in ("references", "bibliography"):
                    self.warn("Reading stopped at the bibliography heading.")
                    break
                else:
                    self.parse(group, _BLOCKS[cmd], depth=depth + 1)
            elif cmd in _INPUTS:
                self.unread_directives -= 1
                flush()
                self.read(cursor.filename(), kind, preamble)
            elif cmd in _REFERENCES:
                cursor.options()
                cursor.arg()
                markers[len(parts)] = "ref"
                emit("[1]" if "cite" in cmd else "1")
                self.warn("Citation and reference numbers are placeholders.")
            elif cmd in _BREAKS:
                flush()
                if cmd == "item":
                    cursor.options()
            elif cmd == "endinput":
                break
            elif cmd == "iffalse":
                cursor.until("\\fi")
                self.warn("Skipped conditional text.")
            elif cmd in ("footnote", "footnotetext"):
                cursor.options()
                cursor.group()
                self.warn("Skipped footnotes.")
            elif cmd in _DEFINITIONS:
                name, value = cursor.definition(cmd)
                if cmd == "providecommand" and name in self.macros:
                    continue
                if value is None:
                    self.warn(
                        "Skipped unsupported macro definitions. Only literal "
                        "zero-argument commands are substituted."
                    )
                if _MACRO_NAME.fullmatch(name):
                    # Even a skipped redefinition must invalidate a previously known value.
                    self.macros[name] = value
                    if cmd in ("gdef", "xdef"):
                        for parent in self.macros.maps[1:]:
                            if name in parent:
                                parent[name] = None
            elif cmd.startswith("verb"):
                self.warn("Skipped inline code.")
            elif cmd in _DROP:
                if cmd in ("author", "thanks"):
                    self.warn("Skipped author metadata and author notes.")
                elif cmd == "includegraphics":
                    self.warn("Skipped graphics.")
                elif cmd in ("bibliography", "printbibliography"):
                    self.warn("Skipped bibliography.")
                cursor.options()
                for _ in range(_DROP[cmd]):
                    cursor.group()
                if cmd == "scalebox":
                    cursor.options()
            elif cmd in _ACCENTS:
                if value := cursor.accent(cmd):
                    emit(value)
                else:
                    self.warn(f"Unresolved accent \\{cmd} at {source}:{line}.")
            elif cmd in _LITERAL:
                emit(_LITERAL[cmd])
                if cmd == "\\":
                    cursor.options()
            elif cmd not in _FORMAT:
                if value := self.literal(token):
                    emit(value)
                else:
                    self.warn(f"Unknown command \\{cmd}. Its arguments may appear as prose.")
        flush()
        self.macros = outer


def extract_tex(path: Path) -> Document:
    """Return prose blocks with paths relative to the main source directory."""
    try:
        reader = _Reader(path.parent.resolve(strict=True))
        reader.read(path.name)
        if reader.unread_directives:
            reader.warn("Unresolved TeX input in omitted content.")
    except (OSError, UnicodeError, RuntimeError) as exc:
        raise InputError(f"Cannot read TeX source {path.name}: {exc}") from exc
    if not reader.doc.blocks:
        raise InputError("No checkable prose found in TeX sources.")
    return reader.doc

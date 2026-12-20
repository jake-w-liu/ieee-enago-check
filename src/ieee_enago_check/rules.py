"""Conservative English checks for technical prose. No remote calls or auto-edits."""

from __future__ import annotations

import re
from collections.abc import Iterator

from .model import STYLE, Block, Finding

# Keep abbreviations, initialisms, section numbers, and decimals inside sentences.
_WORD = re.compile(r"[^\W\d_]+(?:[’'-][^\W\d_]+)*|\d+(?:[.,]\d+)*", re.UNICODE)
_BOUNDARY = re.compile(r"""[.!?]+(?:["'”’)\]]*)(?=\s|$)""")
_ABBREVIATION = re.compile(
    r"(?:\b(?:figs?|eqs?|refs?|secs?|nos?|vols?|pp?|ch|dr|mr|mrs|ms|prof|approx|vs|al|e\.g|i\.e)"
    r"|(?-i:(?:\b[A-Z]\.)+[A-Z]|\b[A-Z]))\.$",
    re.I,
)
_MATH = "⟨math⟩"
_URL = re.compile(r"\b(?:https?://|www\.)[^\s<>]+|(?<![\w.+-])[\w.+-]+@[\w.-]+\.\w+", re.I)
_PROSE = {"abstract", "body", "caption"}


def _mask_address(match: re.Match[str]) -> str:
    # Preserve final punctuation and prevent patterns like "to ... to" from
    # matching across the masked address. Keep Unicode offsets unchanged.
    address = match[0].rstrip(".,;:!?)]}'\"’”")
    return "⟨" + " " * (len(address) - 2) + "⟩" + match[0][len(address) :]


def masked(text: str) -> str:
    """Protect URLs and email addresses while retaining all source offsets."""
    return _URL.sub(_mask_address, text)


def prose_text(text: str) -> str:
    """Exclude protected content from both the word count and the body-text check."""
    return masked(text).replace(_MATH, " ").replace("⟨code⟩", " ")


def word_count(text: str) -> int:
    return len(_WORD.findall(prose_text(text)))


def counted_text(block: Block) -> str:
    """Remove artificial reference numbers without shifting diagnostic offsets."""
    if not block.reference_spans:
        return block.text
    chars = list(block.text)
    for start, end in block.reference_spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def sentences(text: str) -> Iterator[tuple[int, int]]:
    start = 0
    for match in _BOUNDARY.finditer(text):
        if match.end() < len(text) and _ABBREVIATION.search(
            text[max(start, match.end() - 24) : match.end()]
        ):
            continue
        yield start, match.end()
        start = match.end()
    if text[start:].strip():
        yield start, len(text)


_NOUNS = (
    "result method curve value finding measurement sample experiment estimate calculation "
    "parameter observation equation model system test field solution prediction study "
    "algorithm technique approach figure signal device sensor antenna coefficient simulation "
    "design dataset error variable function condition panel line cut case wave power path "
    "family sum width length increment term quantity component point frequency limit "
    "rate difference amplitude direction surface range angle reading table analysis "
    "count number input output filter receiver source tube slot"
).split()


def _inflect(word: str) -> str:
    if word.endswith(("s", "ch", "sh", "x")):
        return word + "es"
    if word.endswith("y") and word[-2] not in "aeiou":
        return word[:-1] + "ies"
    return word + "s"


def _either(words) -> str:
    return "(?:" + "|".join(words) + ")"


_NOUN = _either(_NOUNS)
_PLURAL = _either("analyses" if n == "analysis" else _inflect(n) for n in _NOUNS)
VERBS = {
    w: _inflect(w)
    for w in (
        "show suggest indicate agree demonstrate require provide yield give describe "
        "define illustrate contain use list report present summarize compare plot "
        "display predict represent correspond include reduce improve lead result affect "
        "allow cause produce increase decrease reach collapse conceal widen follow "
        "travel vanish cross stay underestimate overestimate differ vary approach depend "
        "remain converge satisfy change hold appear exceed cover match imply explain "
        "pass become measure"
    ).split()
}
VERBS.update(are="is", were="was", have="has", do="does")
_BASE = _either(VERBS)
_THIRD = _either(VERBS.values())
_MODAL_ERRORS = _either(["been", "being", *(v for v in VERBS.values() if v != "was")])
_MODIFIERS = (
    r"(?:(?:(?:[a-z]+-)+[a-z]+|first|second|third|initial|final|local|global|"
    r"numerical|experimental|proposed|calculated|measured|recorded|estimated|observed|predicted|"
    r"corresponding|creeping|incident|reflected|scattered|launch|ray|plane|"
    r"total|average|mean|peak|relative|absolute|maximum|minimum|same|new)\s+){0,2}"
)
_QUALIFIER = rf"(?:\s+of\s+(?:the|their|our|its|these|those|this|that)\s+{_MODIFIERS}(?:{_NOUN}|{_PLURAL}))?"
# An ambiguous stem can head a compound noun ("test report") or act as a
# verb ("tests report"). Prefer the compound if a separate predicate follows.
_NOUN_OR_VERB = (
    "change increase decrease result list report plot lead cross stay use "
    "approach reach collapse match cover display yield cause hold pass measure".split()
)
_HEAD = _either(_NOUN_OR_VERB)
_PLURAL_HEADS = {VERBS[word] for word in _NOUN_OR_VERB}
_HEADS = _either(sorted(_PLURAL_HEADS))
_CLEAR_BASE = _either(word for word in VERBS if word not in _NOUN_OR_VERB)
_DETERMINER = r"(?:the|an?|our|their|its|this|that|these|those)"
_MODAL = r"(?:can|could|may|might|must|will|would|should)"
# A final -eed often belongs to the stem, as in "change speed".
_PAST = r"(?:[a-z]{3,}(?<!e)ed|agreed|became|began|came|did|fell|grew|rose|took|went)"
# In "these test reports the clerk filed were late" the next determiner
# starts a relative clause. A determiner alone would suggest a direct object.
_OBJECT = re.compile(
    rf"\s+{_DETERMINER}\b(?!\s+[\w-]+\s+{_PAST}\s+(?:{_BASE}|{_THIRD})\b)", re.I
)
_COMPOUND_TAIL = re.compile(
    r"\s+(?:(?:(?:on|over|with|per)\s+(?:the\s+)?[\w-]+\s+)?"
    r"(?:(?:also|even|often|[a-z]+ly)\s+)?"
    rf"(?:{_THIRD}|{_MODAL}|{_PAST}|"
    rf"[a-z]{{3,}}s(?=\s+(?:(?:for|to|on|with|in|from)\s+)?{_DETERMINER}\b))|"
    r"of|in|for|at|due|between|from|after|before|under|as|and|or)\b",
    re.I,
)
# Look left for object uses such as "we tracked the rate change". The
# intransitive "result" in "as a result" cannot introduce a direct object.
# Require evidence of a subject for an unfamiliar verb ending in -s.
_OBJECT_PREFIX = re.compile(
    rf"\b(?!results?\b)(?:{_BASE}|{_THIRD}|{_MODAL}|{_PAST}|let|see|saw|note|read|track|"
    r"record|observe|consider|monitor|model|"
    rf"(?:{_DETERMINER}|one|each)\s+(?:[\w-]+\s+){{1,3}}"
    r"(?!(?:whereas|unless|thus)\b)[a-z]{3,}s)\s+$",
    re.I,
)
_PAREN = r"(?:\s+\([a-z -]{1,32}\))?"
_UNITS = r"(?:[GMk]?Hz|dB(?:m|sm)?|[mkµμn]?[AVW]|mm|cm|km|nm|ms|ns|µm|μm|ps|Ω|kΩ)"
_MATH_UNIT = re.compile(_UNITS + r"\b")
_UNIT_MESSAGE = "Separate a numerical value from its unit in running text."
_UNIT_FIX = "Insert a nonbreaking space before the unit."

# Rule names are stable for CLI suppressions. Suggestions require author review.
_PATTERNS = (
    (
        "repeated-word",
        "correctness",
        r"(?<![\w-])([a-z]{3,}|a|an|in|on|or|of|to|we|is|at|by|as|if|it|be|so)(?:\s+\1\b(?!-))+",
        "A word appears twice in succession.",
        "Keep a single occurrence.",
    ),
    (
        "plural-agreement",
        "correctness",
        rf"(?:\b(?:these|those|both|the|our|their|its)\s+{_MODIFIERS}|^|(?<=[.?!])\s+)"
        rf"(?:{_PLURAL}|{_NOUN}\s+(?P<compound>{_HEADS})){_QUALIFIER}"
        rf"(?:\s+⟨math⟩\s+and\s+⟨math⟩)?{_PAREN}\s+(?P<verb>{_THIRD})\b(?!-)",
        "The plural subject appears to take a singular verb.",
        "Use a plural verb if the noun is the subject.",
    ),
    (
        "singular-agreement",
        "correctness",
        rf"\b(?!a\s+number\s+of\b)(?:the|this|our|their|its|each|every|a|an)\s+{_MODIFIERS}{_NOUN}"
        rf"(?:\s+{_HEAD})?{_QUALIFIER}{_PAREN}\s+(?P<verb>{_BASE})\b(?!-)",
        "The singular subject appears to take a plural verb.",
        "Check subject–verb agreement.",
    ),
    (
        "demonstrative-number",
        "correctness",
        rf"\b(?:(?:(?:these|those)\s+{_NOUN}|this\s+{_PLURAL})\s+(?:{_BASE}|{_THIRD})"
        rf"|this\s+{_NOUN}\s+{_HEADS}\s+{_CLEAR_BASE})\b",
        "The demonstrative and the following noun appear to disagree in number.",
        "Pair ‘this’ or ‘that’ with a singular noun and ‘these’ or ‘those’ with a plural noun.",
    ),
    (
        "pronoun-agreement",
        "correctness",
        r"\b(?:(?:we|they|you)\s+(?:is|was|has|does)\b|(?:this|it)\s+(?:are|have|do)\b)(?!\s+(?:the|a)\s+same)",
        "The pronoun and verb appear to disagree.",
        "Match the verb to the subject.",
    ),
    (
        "modal-verb",
        "correctness",
        rf"\b(?:can|could|should|must|will|would|may|might)\s+{_MODAL_ERRORS}\b(?!-)",
        "A modal normally takes a base-form verb.",
        "Use the base form after the modal.",
    ),
    (
        "between-and",
        "correctness",
        r"\bbetween\s+[-+−]?\d+(?:\.\d+)?(?:\s*%)?\s+to\s+[-+−]?\d+(?:\.\d+)?(?:\s*%)?",
        "A range introduced by ‘between’ takes ‘and’.",
        "Use ‘between … and …’ or ‘from … to …’.",
    ),
    (
        "range-preposition",
        "correctness",
        r"\b(?:from|between)\s+\d+(?:\.\d+)?\s*[–—]\s*\d+(?:\.\d+)?",
        "A dash conflicts with the introductory range word.",
        "Write ‘from … to …’ or ‘between … and …’.",
    ),
    (
        "agreement-each",
        "correctness",
        r"\b(?:each|one)\s+of\s+(?:these|the|our)\s+(?:methods|experiments|cases|tests|values|samples)\s+(?:are|have|were)\b",
        "The head of this subject is singular.",
        "Check whether ‘is’, ‘has’, or ‘was’ fits here.",
    ),
    (
        "redundant-comparative",
        "conciseness",
        r"\b(?:more\s+(?:better|worse|higher|lower|greater|smaller|larger|faster|slower)|most\s+(?:best|worst|highest|lowest))\b",
        "The adjective already expresses a comparison.",
        "Remove the extra degree marker.",
    ),
    (
        "contraction",
        "formal_tone",
        r"\b(?:[a-z]+n[’']t|(?:it|that|there|here|what|who)[’']s|(?:we|they|you|i)[’'](?:re|ll|d|ve|m))\b",
        "A contraction may sound conversational in a journal.",
        "Expand the contraction.",
    ),
    (
        "colloquial",
        "formal_tone",
        r"\b(?:a\s+lot\s+of|lots\s+of|pretty\s+much|kind\s+of\s+like|sort\s+of\s+like|super\s+(?:good|bad|easy)|awesome|really\s+(?:good|bad)|a\s+bunch\s+of|gonna|wanna)\b",
        "This expression is informal or imprecise.",
        "Give the quantity, comparison, or effect directly.",
    ),
    (
        "bias-role",
        "inclusive_language",
        r"\b(?:manpower|mankind|man[\s-]?hours?|chairman|chairmen|layman|laymen|policeman|salesman|foreman|man-made)\b",
        "A gender-neutral term may describe the role more accurately.",
        "Consider ‘staff’, ‘person-hours’, ‘chair’, ‘people’, or ‘artificial’, as appropriate.",
    ),
    (
        "bias-technology",
        "inclusive_language",
        r"\b(?:black[\s-]?list(?:ed|s|ing)?|white[\s-]?list(?:ed|s|ing)?|master\s*[-–/]\s*slave|slave\s+(?:node|device|process|controller|chip)s?)\b",
        "Name the function of the components or list.",
        "Consider ‘allowlist’, ‘denylist’, or the precise controller and peripheral roles.",
    ),
    (
        "bias-person",
        "inclusive_language",
        r"\b(?:the\s+(?:handicapped|disabled|elderly)(?=\s+(?:are|were|have|and|or|in|with|from|who)\b|[.,;:]|$)|wheelchair[\s-]bound|confined\s+to\s+a\s+wheelchair|normal\s+people)\b",
        "This label may obscure the people or comparison group being described.",
        "Describe the relevant characteristic or group directly.",
    ),
    (
        "unit-usage",
        STYLE,
        rf"(?<![\w.])\d+(?:\.\d+)?{_UNITS}\b",
        _UNIT_MESSAGE,
        _UNIT_FIX,
    ),
    (
        "figure-reference",
        STYLE,
        r"\bfig\.(?=\d)",
        "A figure reference is missing its space.",
        "Write ‘Fig. 1’ with a nonbreaking space.",
    ),
    (
        "degree-words",
        STYLE,
        r"\b\d+(?:\.\d+)?\s+degrees?\s+(?=of\s+(?:tilt|rotation|incidence|elevation)|from\s+(?:normal|vertical|horizontal))",
        "An angular measurement in degrees can use the degree sign.",
        "Check the journal’s angle notation.",
    ),
)
_PATTERNS = tuple(
    (r, c, re.compile(p, 0 if r == "unit-usage" else re.I), m, f) for r, c, p, m, f in _PATTERNS
)

_TIGHTEN = {
    "in order to": "to",
    "due to the fact that": "because",
    "owing to the fact that": "because",
    "for the purpose of": "for",
    "at this point in time": "now",
    "in the event that": "if",
    "in spite of the fact that": "although",
    "in close proximity to": "near",
    "has the ability to": "can",
    "have the ability to": "can",
    "is capable of being": "can be",
    "it is worth noting that": "State the observation directly.",
    "it should be noted that": "State the observation directly.",
    "it is important to note that": "State the observation directly.",
    "a total sum of": "a sum of",
    "an added bonus": "a bonus",
    "completely eliminate": "eliminate",
    "past history": "history",
    "future plans": "plans",
    "each and every": "each",
    "both of the two": "both",
    "repeat again": "repeat",
    "very unique": "unique",
    "a large number of": "many",
}
_VERBOSE = re.compile(r"\b(?ai:" + "|".join(a.replace(" ", r"\s+") for a in _TIGHTEN) + r")\b")

_DEPENDENT = re.compile(
    r"\b(?:of|in|on|from|with|without|for|to|under|above|below|by|between|among|across|"
    r"against|through|within|using|and|or|than|into|as|over|near|around|after|before|"
    r"about|along|toward|at|during|outside|inside|beyond|like|except)\s+$",
    re.I,
)
# In "Testing the sensors is easy", the sensors are the object.
# Keep checks for clauses introduced by "assuming" or ending at a comma,
# as in "Thinking the sensors is faulty, we replaced them."
_GERUND_START = re.compile(
    r"(?:^|[.!?;]\s+)(?!(?:assuming|providing|supposing)\b)[a-z]{2,}ing\s+$", re.I
)
_BEFORE_COMMA = re.compile(r"[^.!?;,]*(?:\.\d[^.!?;,]*)*,")
_CONDITION = re.compile(r"\b(?:if|whether|unless)\s+$", re.I)
_RELATIVE = re.compile(r"\b(?:who|whom|which|that)\s+[\w'-]+(?:\s+[\w'-]+){0,3}\s+$", re.I)
_NEW_CLAUSE = re.compile(
    r"\b(?:is|was|are|were|has|have|does|do)\b[^.!?;]{0,54}\b(?:and|or)\s+$", re.I
)
_NOUN_MODAL = re.compile(r"\b(?:the|an?|that|this|our|my|its|his|her|their)\s+$", re.I)
_LABEL = re.compile(
    r"(?:\d|\b(?:method|panel|matrix|input|output|table|figure|case|model|section|appendix|"
    r"region|sample|test|device|signal|curve|group|set|point|source|antenna|class|port|type|"
    r"algorithm|version|system|grade|step|label|equation|configuration|fig\.|eq\.|sec\.))\s+$",
    re.I,
)
_NUMBERED_LABEL = re.compile(
    r"\b(?:figs?\.?|figures?|tables?|panels?|secs?\.?|sections?|appendix|appendices|"
    r"cases?|models?|classes|class|types?|steps?)\s+"
    r"(?:\d+[a-z]?\s*(?:,|and|or|[-–])\s*)*$",
    re.I,
)

# Vowel sounds in engineering acronyms differ from their spelling. Skip
# ambiguous abbreviations such as SQL, LED, and RF terms pronounced as words.
_SOUNDS = {
    **dict.fromkeys("IEEE MRI RF RLC LNA FFT FPGA FDTD SNR MSE RMS NMR X".split(), True),
    **dict.fromkeys("USB CPU GPU UHF UV UWB UTD BJT PDF VNA GHz".split(), False),
}
_AMBIGUOUS = {
    "FAQ",
    "LED",
    "SQL",
    "FEM",
    "URL",
    "RFID",
    "RAM",
    "NASA",
    "IEEEtran",
    "UAV",
    "UPS",
    "SISO",
}
_ARTICLE = re.compile(r"\b([Aa]n?)\s+([A-Za-z]+)(?=[\s.,:;!?-]|$)")


def _starts_with_vowel_sound(word: str) -> bool | None:
    w = word.lower()
    if word in _AMBIGUOUS:
        return None
    if word in _SOUNDS:
        return _SOUNDS[word]
    if len(word) < 2 or not (word.islower() or word.istitle()):
        return None
    if w.startswith(("hour", "honest", "honor", "honour", "heir")):
        return True
    if w.startswith(
        (
            "eu",
            "one",
            "once",
            "unanim",
            "use",
            "usu",
            "unit",
            "unif",
            "uniqu",
            "union",
            "univers",
            "util",
            "ubiq",
            "urol",
        )
    ):
        return False
    if w.startswith(("uni", "herb", "histor", "hotel", "x")):
        return None
    return w[0] in "aeiou"


def builtin(block: Block) -> Iterator[Finding]:
    text = masked(block.text)
    for rule, category, pattern, message, suggestion in _PATTERNS:
        for m in pattern.finditer(text):
            start, end = m.span()
            if (
                rule == "demonstrative-number"
                and m[0].split()[-1].lower() in _PLURAL_HEADS
                and not _OBJECT.match(text, end)
            ):
                # E.g. "these test results", where the head is the final noun.
                continue
            if rule == "repeated-word":
                # Valid complementizers, past perfect, emphasis and proper names.
                if (
                    m[1].lower() in {"that", "had", "very", "really", "more", "far"}
                    or (len(m[1]) > 2 and m[1].isupper())
                    # A long run of the same token is not a single accidental duplication.
                    or len(m[0].split()) > 3
                    or (m[1].istitle() and m[0].endswith(m[1]))
                ):
                    continue
            if rule in {"singular-agreement", "plural-agreement", "agreement-each"}:
                left = max(0, start - 72)
                prefix = text[left:start]
                if (
                    _DEPENDENT.search(prefix) and not _NEW_CLAUSE.search(prefix)
                ) or _RELATIVE.search(prefix):
                    continue
                if (
                    rule == "plural-agreement"
                    and _GERUND_START.search(text, left, start)
                    and not _BEFORE_COMMA.match(text, end)
                ):
                    continue
                # Preserve the irrealis in "if the price were lower".
                if _CONDITION.search(prefix) and m[0].lower().endswith("were"):
                    continue
                if re.search(
                    r"\b(?:require|request|recommend|suggest|insist)\w*\s+that\s+$",
                    prefix,
                    re.I,
                ):
                    continue
                if rule != "agreement-each":
                    if (
                        rule == "singular-agreement"
                        and m["verb"].lower() in _NOUN_OR_VERB
                        and (_COMPOUND_TAIL.match(text, end) or _OBJECT_PREFIX.search(prefix))
                    ):
                        continue
                    if (
                        rule == "plural-agreement"
                        and m["compound"]
                        and m["verb"].lower() in _PLURAL_HEADS
                        and not _OBJECT.match(text, end)
                    ):
                        # "The table lists changes" can end in a plural object.
                        continue
                    # The verb can follow several lines of notation or qualifiers.
                    start = m.start("verb")
            if rule == "modal-verb":
                if m[0].split()[0] == "May" or _NOUN_MODAL.search(
                    text[max(0, start - 20) : start]
                ):
                    continue
            if rule == "range-preposition":
                # "From 2–3 dB to 4–5 dB" compares two intervals.
                connector = "to" if m[0].lower().startswith("from") else "and"
                if re.match(
                    rf"(?:\s*[%°µμΩA-Za-z/²³]{{1,12}})?\s+{connector}\s+[-+−]?(?:\d|⟨math⟩)",
                    text[m.end() : m.end() + 64],
                    re.I,
                ):
                    continue
            # Figure 2A is an identifier. A current of 2A needs a space.
            if rule == "unit-usage" and re.fullmatch(r"\d+[AVW]", m[0]):
                if _NUMBERED_LABEL.search(text[max(0, m.start() - 72) : m.start()]):
                    continue
            yield Finding(rule, category, start, end, message, suggestion)
    for start, end in block.numeric_math:
        if (unit := _MATH_UNIT.match(text, end)) and not _NUMBERED_LABEL.search(
            text[max(0, start - 72) : start]
        ):
            yield Finding("unit-usage", STYLE, start, unit.end(), _UNIT_MESSAGE, _UNIT_FIX)
    for m in _VERBOSE.finditer(text):
        yield Finding(
            "wordy-phrase",
            "conciseness",
            *m.span(),
            "A shorter expression may be clearer.",
            _TIGHTEN[" ".join(m[0].lower().split())],
        )
    for m in _ARTICLE.finditer(text):
        if m[1] == "A" and (
            re.match(r"(?:and|or)\s+[B-Z]\b", text[m.start(2) :])
            or (
                m[2] in {"and", "or"}
                and re.search(r"\b(?:by|as|denote|label)\s+$", text[: m.start()])
            )
        ):
            continue
        if m[1] == "A" and _LABEL.search(text[max(0, m.start() - 32) : m.start()]):
            continue
        vowel = _starts_with_vowel_sound(m[2])
        if vowel is not None and vowel != (len(m[1]) == 2):
            suggestion = "an" if vowel else "a"
            yield Finding(
                "indefinite-article",
                "correctness",
                *m.span(1),
                "Check the article against the next word’s initial sound.",
                suggestion.capitalize() if m[1][0].isupper() else suggestion,
            )
    if block.kind not in _PROSE:
        return
    for m in re.finditer(r"(?<=[a-z])!+(?=\s|$)", text):
        yield Finding(
            "exclamation",
            "formal_tone",
            *m.span(),
            "Check whether emphasis is appropriate here.",
            "Use a period for a neutral statement.",
        )
    counted = counted_text(block)
    for start, end in sentences(text):
        sentence = text[start:end]
        count = word_count(counted[start:end])
        if count >= 46 or (count >= 36 and sentence.count(",") >= 5):
            lead = start + len(sentence) - len(sentence.lstrip())
            yield Finding(
                "long-sentence",
                "readability",
                lead,
                end,
                f"This sentence contains {count} words.",
                "Separate the claim from its conditions or evidence.",
            )
    # A native equation may disappear from a language checker's text layer.
    # This is a compatibility hint, never an assertion of grammatical error.
    for m in re.finditer(
        r"\b(?:use|uses|using|replace|replaces)\s+⟨math⟩\s+(?:in place of|instead of|with)\b"
        r"|(?:^|[.?!]\s+)((?:Here|Then)\s+⟨math⟩\s+(?:denotes|is|gives)\b)",
        text,
    ):
        yield Finding(
            "math-as-argument",
            "readability",
            *m.span(1 if m[1] else 0),
            "A text-only reading loses the equation that supplies a subject or object.",
            "Give the quantity a short descriptive name beside its symbol.",
            "info",
        )

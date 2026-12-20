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


_NOUN = (
    r"(?:result|method|curve|value|finding|measurement|sample|experiment|estimate|"
    r"calculation|parameter|observation|equation|model|system|test|field|solution|"
    r"prediction|study|algorithm|technique|approach|figure|signal|device|sensor|"
    r"antenna|coefficient|simulation|design|dataset|error|variable|function)"
)
_PLURAL = rf"(?:{_NOUN}s|studies|analyses|approaches)"
_BASE = r"(?:are|were|have|do|show|suggest|indicate|agree|demonstrate|require|provide|yield)"
_THIRD = (
    r"(?:is|was|has|does|shows|suggests|indicates|agrees|demonstrates|requires|provides|yields)"
)

# Rule names are stable for CLI suppressions. Suggestions require author review.
_PATTERNS = (
    (
        "repeated-word",
        "correctness",
        r"\b(the|a|an|this|these|their|in|under|with|from|on|and|or|of|to|we|for|is|are|were|at|by|as)\s+\1\b",
        "A function word appears twice in succession.",
        "Keep a single occurrence.",
    ),
    (
        "plural-agreement",
        "correctness",
        rf"\b(?:these|those|both|the|our)\s+{_PLURAL}\s+{_THIRD}\b(?!-)",
        "The plural subject appears to take a singular verb.",
        "Use a plural verb if the noun is the subject.",
    ),
    (
        "singular-agreement",
        "correctness",
        rf"\b(?:the|this|our|each|every|a|an)\s+(?:{_NOUN}|analysis)\s+{_BASE}\b(?!-)",
        "The singular subject appears to take a plural verb.",
        "Check subject–verb agreement.",
    ),
    (
        "demonstrative-number",
        "correctness",
        rf"\b(?:(?:these|those)\s+(?:{_NOUN}|analysis)|this\s+{_PLURAL})\s+(?:{_BASE}|{_THIRD})\b",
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
        r"\b(?:can|could|should|must|will|would|may|might)\s+(?:be(?:en|ing)|has|does|shows|improves|leads|reduces|results|affects|gives|allows)\b",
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
        r"(?<![\w.])\d+(?:\.\d+)?(?:GHz|MHz|kHz|Hz|dBm?|[mkµμn]?[AVW]|mm|cm|km|nm|ms|ns|µm|μm|ps|Ω|kΩ)\b",
        "Separate a numerical value from its unit in running text.",
        "Insert a nonbreaking space before the unit.",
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
    r"about|along|toward|at|during|outside|inside|beyond|like|except|if|whether|unless)\s+$",
    re.I,
)
_RELATIVE = re.compile(r"\b(?:who|whom|which|that)\s+[\w'-]+(?:\s+[\w'-]+){0,3}\s+$", re.I)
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
            if rule in {"singular-agreement", "plural-agreement", "agreement-each"}:
                prefix = text[max(0, m.start() - 72) : m.start()]
                if _DEPENDENT.search(prefix) or _RELATIVE.search(prefix):
                    continue
                if re.search(
                    r"\b(?:require|request|recommend|suggest|insist)\w*\s+that\s+$",
                    prefix,
                    re.I,
                ):
                    continue
            if rule == "modal-verb" and m[0].startswith("May "):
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
            yield Finding(rule, category, *m.span(), message, suggestion)
    for m in _VERBOSE.finditer(text):
        yield Finding(
            "wordy-phrase",
            "conciseness",
            *m.span(),
            "A shorter expression may be clearer.",
            _TIGHTEN[" ".join(m[0].lower().split())],
        )
    for m in _ARTICLE.finditer(text):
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
    for start, end in sentences(text):
        sentence = text[start:end]
        count = word_count(sentence)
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
        r"\b(?:use|uses|using|replace|replaces)\s+⟨math⟩\s+(?:in place of|instead of|with)\b|(?:^|[.?!]\s+)(?:Here|Then)\s+⟨math⟩\s+(?:denotes|is|gives)\b",
        text,
    ):
        yield Finding(
            "math-as-argument",
            "readability",
            *m.span(),
            "A text-only reading loses the equation that supplies a subject or object.",
            "Give the quantity a short descriptive name beside its symbol.",
            "info",
        )

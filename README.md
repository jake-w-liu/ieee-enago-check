# ieee-enago-check

Run an English-language preflight on a local LaTeX project. The command reports the source file, line, and context of each finding. It can also read a saved IEEE language report and compare its eleven numbers with a local run. Checks run offline and never upload a manuscript or execute TeX.

This independent project has no affiliation with IEEE or Enago. **A local 100 means the selected rules found no scored language issues.** The publisher may still flag problems. Enago publishes [the category weights](https://www.reports.enago.com/reports/language-quality-report) and describes its [proprietary assessment software](https://www.reports.enago.com/enterprise). The local rules and category penalties are specific to this project. Use `report` to retrieve the publisher's figures from an existing report.

## Install

Use Python 3.10 or later on Linux, macOS or Windows. From a terminal with Git and [uv](https://docs.astral.sh/uv/) installed, run

```sh
uv tool install "ieee-enago-check[full] @ git+https://github.com/jake-w-liu/ieee-enago-check.git"
ieee-enago-check --version
```

For a source checkout or an active virtual environment, use

```sh
git clone https://github.com/jake-w-liu/ieee-enago-check.git
cd ieee-enago-check
python -m pip install ".[full]"
```

The base install (`python -m pip install .`) has no runtime dependencies. Choose `.[pdf]` for PDF extraction with pypdf, `.[grammar]` for optional in-process [Harper](https://pypi.org/project/harper-py/) advice, or `.[full]` for both. The built-in checks work without either extra. Installation may require network access.

## Check a manuscript

```sh
ieee-enago-check check main.tex
ieee-enago-check check main.tex --engine builtin --json
ieee-enago-check check main.tex --engine harper --show-advice
```

Run from any directory. Give the root source to the checker so it can follow local `\input` and `\include` files. The [example draft](examples/before.tex) produces three language warnings and one style warning. The [edited version](examples/after.tex) clears all four.

```text
before.tex:5  warning [reference-agreement] Check agreement with the numbered subject.
  → shows
```

`check` accepts multiple paths or a single `-` for UTF-8 plain text on standard input. `python -m ieee_enago_check` works wherever the package is installed. To compare drafts with the same entry filename, run

```sh
ieee-enago-check check first/main.tex second/main.tex --engine builtin --json
```

The document labels distinguish the two projects. Each finding names its source relative to that project's root. A filename that starts with a dash can follow `--`.

| Option | Effect |
| --- | --- |
| `--engine auto` | Add Harper advice if available. This is the default. |
| `--engine builtin` | Use only the deterministic local rules. |
| `--engine harper` | Require Harper, with a clear error if unavailable. |
| `--dictionary terms.txt` | Allow technical spellings, one per line. Empty lines and lines starting with `#` are ignored. |
| `--ignore RULE` | Exclude a rule by its displayed ID. Repeat for more rules. Exclusions affect the local result. |
| `--show-advice` | Include optional Harper suggestions in terminal output. JSON always includes them. |
| `--fail-on warning` | Return 1 for language or style warnings. `info` also counts advice. `never` still reports input errors. |

## Read and compare reports

```sh
ieee-enago-check report saved-report.pdf --json
ieee-enago-check compare main.tex saved-report.pdf --record draft.lqr.json
ieee-enago-check verify main.tex saved-report.pdf draft.lqr.json
ieee-enago-check check main.tex --paired-report saved-report.pdf draft.lqr.json
```

The report must use the supported English five-category layout. You can supply a downloaded PDF or layout-preserving UTF-8 text. The original manuscript filename must match the name in the report exactly for `compare`. If the service checked a different file, use `report` alone. A PDF report does not establish which revision of a same-named manuscript the service saw.

`compare` reports local minus saved for the overall score, five category scores and five error counts. **A matching set of numbers only establishes numeric agreement.** `--record` writes a new local record of the pairing you supplied, even if the scores differ. It records SHA-256 digests of the report and inventoried source files. `verify` checks that these files and the record still agree. It cannot authenticate the original pairing, the publisher, or unexamined assets.

On later runs, `check --paired-report` checks the saved hashes and shows the publisher's figures first, followed by the current local findings. Supply exactly one manuscript file. Changes to any recorded source, the report or the recorded values cause exit 2. With `--fail-on warning`, either local warnings or a positive error count in the report cause exit 1. Use `--fail-on never` to display results without failing on findings. File checks still apply.

The JSON field `paired_report.report` contains the saved values. The local analysis stays in `results[0]`. The signed differences are in `local_minus_report`. A successful `verify` means the recorded files match, even if the two scores differ.

Try the round trip on [invented report data](examples/synthetic-report.txt) from the source checkout. Use a new record filename for each pairing.

```sh
ieee-enago-check compare examples/after.tex examples/synthetic-report.txt --record example.lqr.json
ieee-enago-check verify examples/after.tex examples/synthetic-report.txt example.lqr.json
ieee-enago-check check examples/after.tex --paired-report examples/synthetic-report.txt example.lqr.json
```

## Use with Codex, Claude or CI

Run `ieee-enago-check check main.tex --engine builtin --json`. Inspect `results[].warnings` for extraction gaps before interpreting `results[].findings`. A finding has a rule, severity, source, location, excerpt and suggestion. Line numbers refer to the original file. Character offsets are zero-based, half-open spans in an extracted block. For complex TeX, locate the excerpt before editing. Review suggestions against the equations and intended meaning. The checker never rewrites files.

| Exit | Meaning |
| --- | --- |
| 0 | The selected check threshold was met, a report was parsed, all eleven values matched, or a record was verified. |
| 1 | `check` found issues at the selected level or `compare` detected a numeric difference. |
| 2 | Invalid arguments, unreadable input, incomplete dependencies, ambiguous report, or failed record verification. |

JSON distinguishes `offline_estimate`, `saved_report` and `unchanged_pair`. Keep records, JSON and logs private. They may contain filenames and excerpts. Sending output to a hosted assistant or public CI log shares that content outside the local machine.

## How to read the estimate

The categories are correctness, readability, conciseness, formal tone and inclusive language. For each category the local score is `max(0, 100 − ceil(1000 × warnings / extracted words))`. A single flag can therefore weigh heavily on a short excerpt. The overall estimate rounds 50% correctness, 25% readability and 25% conciseness to the nearest integer, with ties to even. A warning in any of the five categories limits the estimate to 99. Style warnings affect the exit code separately. Advisory suggestions never change the score.

The rules catch selected patterns, such as repeated words, subject–verb disagreement with numbered figures, inconsistent ranges and missing spaces before units. For example, `$3.2$mV` triggers a spacing warning and `$3.2$~mV` clears it. Review each finding in context. A clean result cannot establish scientific correctness, novelty or journal compliance.

## Extraction limits

Inspect `results[].extraction` before interpreting the local score. In the abstract, body and captions, the reader counts prose sentences, sentences containing math, and formula and reference placeholders. For example, if a text extractor drops the formula from “The response depends on $x$,” the resulting sentence ends in a preposition. Check the rendered sentence before accepting a grammar suggestion. These counts describe the local extraction and carry no penalty.

- Prefer LaTeX sources for equations and multi-column papers. The reader replaces mathematics, citations and cross-references with placeholders that contribute no words to the estimate. Literal numbers in running text still count. It checks captions and skips graphics, table cells, author metadata, footnotes and bibliographies.
- The reader substitutes simple zero-argument commands such as `\newcommand{\CountA}{1{,}200}`. It attributes findings to the use site. Check the definition before editing. Commands with parameters or nested operations are outside this subset. The checker never runs TeX or package code. An unread or hidden literal file input prevents scoring. Only local literal TeX paths beneath the root directory are permitted.
- Plain text and lightweight Markdown are supported. The PDF reader depends on an existing text layer. Column order and equations can be distorted during PDF extraction. Check extraction warnings. The optional document reader also accepts plain DOCX input without running Office.
- Support for a report is layout-dependent. Ambiguous, missing and duplicated score fields are rejected. For a new format, contribute a short fictional example with the same layout.

## Development

```sh
python -m pip install -e ".[full]" ruff
python -m unittest discover -s tests
ruff check src tests
ruff format --check src tests
```

Run `tox` to exercise installed Python versions from 3.10 through 3.14, both with and without the optional dependencies. Each environment builds and installs the wheel before testing.

Use only synthetic examples in issues and tests. The project is distributed under the [MIT license](LICENSE).

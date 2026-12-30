"""Command line interface. Normal checks are read-only and require no credentials."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from . import __version__
from .engine import analyze
from .grammar import OfflineGrammar
from .model import InputError
from .readers import extract, from_text
from .reports import comparison, make_binding, read_report, verify_binding


def _output(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--json", action="store_true", help="Write a machine-readable JSON object."
    )


def _analysis_options(parser: argparse.ArgumentParser) -> None:
    _output(parser)
    parser.add_argument(
        "--engine",
        choices=("auto", "builtin", "harper"),
        default="auto",
        help="Enable optional in-process Harper suggestions when installed (auto).",
    )
    parser.add_argument(
        "--dictionary",
        type=Path,
        metavar="FILE",
        help="Local UTF-8 spelling allowlist, one term per line.",
    )
    parser.add_argument(
        "--ignore",
        action="append",
        default=[],
        metavar="RULE",
        help="Exclude a named rule. Repeat to exclude more than one.",
    )
    parser.add_argument(
        "--show-advice",
        action="store_true",
        help="Show optional Harper suggestions in terminal output. JSON includes them.",
    )


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # Usage errors use the same JSON and exit-code contract as input errors.
        raise InputError(message)


def parser(*, check_only: bool = False) -> argparse.ArgumentParser:
    p = _Parser(
        prog="ieee-enago-check",
        description="Offline manuscript preflight. Local estimates are independent of IEEE and Enago.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    check = sub.add_parser(
        "check", help="Check local sources or pipe plain English text on stdin."
    )
    check.add_argument(
        "documents",
        nargs="+",
        type=Path,
        metavar="FILE",
        help="UTF-8 TXT, Markdown, LaTeX, DOCX, PDF (pdf extra), or - for text on stdin.",
    )
    check.add_argument(
        "--fail-on",
        choices=("warning", "info", "never"),
        default="warning",
        help="Exit 1 on warnings (default), any finding including advice, or neither.",
    )
    check.add_argument(
        "--paired-report",
        type=Path,
        nargs=2,
        metavar=("REPORT", "RECORD"),
        help="Include a previously paired report for one unchanged manuscript. "
        "Reported errors also count towards --fail-on.",
    )
    _analysis_options(check)
    if check_only:
        check.set_defaults(command="check")
        return check
    report = sub.add_parser(
        "report", help="Read a saved five-category language report offline."
    )
    report.add_argument(
        "report", type=Path, help="Downloaded report PDF or layout-preserving text."
    )
    _output(report)
    compare = sub.add_parser(
        "compare", help="Compare local estimates with all eleven reported numbers."
    )
    compare.add_argument("document", type=Path)
    compare.add_argument("report", type=Path)
    compare.add_argument(
        "--record",
        type=Path,
        metavar="NEW.json",
        help="Assert this was the checked file and save all source and report hashes. Must be a new file.",
    )
    _analysis_options(compare)
    verify = sub.add_parser(
        "verify", help="Verify a previously paired document and report have not changed."
    )
    verify.add_argument("document", type=Path)
    verify.add_argument("report", type=Path)
    verify.add_argument("record", type=Path)
    _output(verify)
    return p


def _text_report(report: dict) -> str:
    lines = [
        f"Saved report for {report['document']}  ·  {report['checked_on']}",
        report["journal"],
        f"Reported score {report['global_score']}/100",
    ]
    for k, v in report["categories"].items():
        lines.append(f"  {k.replace('_', ' '):<20} {v['score']:>3}    {v['errors']} flagged")
    return "\n".join(lines)


def _text_check(res: dict, show: bool) -> str:
    lines = [
        f"{res['document']}  ·  {res['words']:,} words  ·  {res['engine']}",
        f"Local rules {res['local_score']}/100  ·  Language flags {res['language_issues']}, "
        f"style flags {res['style_issues']}, advisories {res['advisories']}",
    ]
    coverage = res["extraction"]
    if coverage["math_placeholders"] or coverage["reference_placeholders"]:
        lines.append(
            f"Prose placeholders: {coverage['math_placeholders']} formulas, "
            f"{coverage['reference_placeholders']} references. "
            f"{coverage['sentences_with_math']} of {coverage['prose_sentences']} "
            "sentences contain math. Check the text around omitted expressions."
        )
    for name, value in res["categories"].items():
        lines.append(
            f"  {name.replace('_', ' '):<20} {value['score']:>3}    {value['errors']} flagged"
        )
    hidden = 0
    for f in res["findings"]:
        if not show and f["severity"] == "info" and f["rule"].startswith("harper-"):
            hidden += 1
            continue
        location = f["source"]
        if f["paragraph"]:
            location += f" ¶{f['paragraph']}"
        elif f["page"]:
            location += f" p.{f['page']} line {f['line']}"
        else:
            location += f":{f['line']}"
        lines.append(f"{location}  {f['severity']} [{f['rule']}] {f['message']}")
        lines.append(f"  {f['context']}")
        if f["suggestion"]:
            lines.append(f"  → {f['suggestion']}")
    if hidden:
        lines.append(f"Use --show-advice to inspect {hidden} optional Harper suggestions.")
    for warning in res["warnings"]:
        lines.append("Extraction: " + warning)
    if res["ignored_rules"]:
        lines.append("Excluded rules: " + ", ".join(res["ignored_rules"]))
    lines.append(
        "The local score measures these rules only. Use a saved report for the IEEE score."
    )
    return "\n".join(lines)


def _check_one(path: Path, grammar: OfflineGrammar, ignored: set[str]) -> dict:
    if str(path) == "-":
        stream = getattr(sys.stdin, "buffer", None)
        text = stream.read().decode("utf-8-sig") if stream is not None else sys.stdin.read()
        return analyze(from_text(text), None, grammar, ignored)
    return analyze(extract(path), path, grammar, ignored)


def _label_projects(paths: list[Path], results: list[dict]) -> None:
    """Disambiguate repeated basenames while keeping source paths project-relative."""
    groups = defaultdict(list)
    for index, item in enumerate(results):
        groups[item["document"]].append(index)
    for name, indices in groups.items():
        if len(indices) < 2:
            continue
        parts = [paths[i].absolute().parts[1:] for i in indices]
        for depth in range(2, max(map(len, parts)) + 1):
            labels = ["/".join(p[-depth:]) for p in parts]
            if len(set(labels)) == len(labels):
                break
        else:
            labels = [f"{name} [input {i + 1}]" for i in indices]
        for i, label in zip(indices, labels, strict=True):
            results[i]["document"] = label


def _run(args: argparse.Namespace) -> tuple[dict, str, int]:
    if args.command == "report":
        r = read_report(args.report)
        return r, _text_report(r), 0
    if args.command == "verify":
        r = verify_binding(args.document, args.report, args.record)
        return (
            r,
            "Unchanged local pair. The initial pairing is user-supplied.\n"
            + _text_report(r["report"]),
            0,
        )
    words = set()
    if args.dictionary:
        words = {
            w.strip().casefold()
            for w in args.dictionary.read_text(encoding="utf-8-sig").splitlines()
            if w.strip() and not w.lstrip().startswith("#")
        }
    grammar = OfflineGrammar(args.engine, words)
    omit = set(args.ignore)
    if args.command == "check":
        if sum(str(f) == "-" for f in args.documents) > 1:
            raise InputError("Read stdin only once.")
        pair = None
        if args.paired_report:
            if len(args.documents) != 1 or str(args.documents[0]) == "-":
                raise InputError("--paired-report requires exactly one manuscript file.")
            pair = verify_binding(args.documents[0], *args.paired_report)
        results = [_check_one(f, grammar, omit) for f in args.documents]
        _label_projects(args.documents, results)
        flagged = any(
            f["severity"] != "info" or args.fail_on == "info"
            for r in results
            for f in r["findings"]
        )
        summary = "\n\n".join(
            _text_check(r, args.show_advice or args.fail_on == "info") for r in results
        )
        payload = {"schema_version": 1, "results": results}
        if pair is not None:
            local = results[0]
            if local["sources"] != pair["sources"] or pair != verify_binding(
                args.documents[0], *args.paired_report
            ):
                raise InputError("The manuscript, report, or record changed during the check.")
            saved = pair["report"]
            payload["paired_report"] = pair
            payload.update(comparison(local, saved))
            flagged |= any(c["errors"] for c in saved["categories"].values())
            summary = (
                "Unchanged local pair. The initial pairing is user-supplied.\n"
                + _text_report(saved)
                + "\n\n"
                + summary
            )
        return payload, summary, int(flagged and args.fail_on != "never")
    saved = read_report(args.report)
    if args.document.samefile(args.report):
        raise InputError("The manuscript and report must be separate files.")
    if args.document.name != saved["document"] or str(args.document) == "-":
        raise InputError(
            "Compare the original file using the exact name printed on the report."
        )
    record = make_binding(args.document, saved) if args.record else None
    local = _check_one(args.document, grammar, omit)
    delta = comparison(local, saved)
    if args.record:
        if local["sources"] != record["sources"] or saved != read_report(args.report):
            raise InputError("The source changed during the check.")
        with args.record.open("x", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    changes = [
        f"  {key} {diff:+d}" for key, diff in delta["local_minus_report"].items() if diff
    ]
    text = [_text_report(saved), _text_check(local, args.show_advice)]
    text.append(
        "Local minus reported\n" + "\n".join(changes)
        if changes
        else "All eleven values agree. Matching scores cannot identify a revision."
    )
    if record:
        text.append("Saved a local record of the user-supplied file pairing.")
    return (
        {
            "schema_version": 1,
            "local": local,
            "reported": saved,
            "user_paired": bool(record),
            **delta,
        },
        "\n\n".join(text),
        int(bool(changes)),
    )


def _print(text: str, *, error: bool = False) -> None:
    """Allow Unicode findings even on redirected legacy Windows streams."""
    output = sys.stderr if error else sys.stdout
    encoding = getattr(output, "encoding", None)
    if encoding:
        text = text.encode(encoding, errors="backslashreplace").decode(encoding)
    print(text, file=output)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        # Intermixed option parsing is supported on a single subcommand only.
        if argv[:1] == ["check"] and "--" not in argv:
            args = parser(check_only=True).parse_intermixed_args(argv[1:])
        else:
            args = parser().parse_args(argv)
        data, summary, code = _run(args)
    except (InputError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        if "--json" in argv:
            print(json.dumps({"schema_version": 1, "error": str(exc)}, ensure_ascii=True))
        else:
            _print(f"ieee-enago-check: {exc}", error=True)
        return 2
    if args.json:
        print(json.dumps(data, ensure_ascii=True, indent=2, allow_nan=False))
    else:
        _print(summary)
    return code

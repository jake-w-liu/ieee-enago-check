# Changelog

## 0.2.0

- Run a local check alongside a saved report with `check --paired-report REPORT RECORD`. The checker verifies the recorded files before displaying the saved score. Errors in either result affect the default exit status.
- Show how many prose sentences contain math and how many formula and reference placeholders the reader used. Recover simple text and numbers from literal zero-argument LaTeX commands.
- Improve agreement checks for gerunds, partitives, adverbs, pronouns and plural counts. Handle more modal verbs and flag missing spaces before clauses.
- Read wrapped score headings and compact report labels. Reject extra numeric fields, malformed scores, duplicate metadata and inconsistent pairing records.

## 0.1.3

- Recognize a gerund as the subject in sentences such as “Recycling the devices reduces waste.” The built-in checker previously treated the plural object as the subject. It still flags agreement errors in conditions and checks the following sentence independently.

## 0.1.2

- Distinguish compound nouns such as “rate change” from verbs when checking subject–verb agreement. Highlight the verb when a compound subject has the wrong predicate.
- Check agreement inside conditional clauses while allowing the subjunctive in phrases such as “if the price were lower”.
- Recognize “measure” in agreement and modal checks. Keep the scoring formula unchanged.

## 0.1.1

- Count prose without artificial citation and cross-reference numbers. Preserve common TeX accents and locate the first word of multiline captions, titles and headings.
- Check spacing after numeric inline math, ranges with symbolic endpoints, repeated words, subject agreement and verbs after modals.
- Keep local spelling advice inside long sentences. Reduce spurious suggestions on display continuations, panel letters, units and ordinal suffixes.
- Reject misplaced or conflicting report scores, including fields before the check date.
- Distinguish same-named projects in a batch, allow options between input paths, and return JSON for argument errors when requested.

## 0.1.0

- Check local LaTeX projects, plain text, Markdown and document text from the command line.
- Locate language and style warnings in their source files and return JSON for editors and CI.
- Read five-category language reports and compare all eleven numeric values.
- Record a user-supplied pairing and detect changes to the saved report and source files.
- Reject ambiguous scores, incomplete TeX input trees and inconsistent records.

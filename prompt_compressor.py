#!/usr/bin/env python3
"""prompt-compressor — strip token waste from prompts before they hit an LLM.

Prompts assembled by agents and templates accrete waste: repeated context
blocks pasted in twice, runs of blank lines, trailing whitespace, the same
instruction line repeated by three different template layers. Every wasted
character is paid for on every call. This tool removes the waste
conservatively and reports exactly what it removed.

Design rules:

- **Code is sacred.** Fenced code blocks (``` ... ```) pass through
  byte-identical in every mode. Their internal formatting is never
  touched.
- **Safe by default.** The default mode only removes things that cannot
  change meaning: trailing whitespace, excess blank lines, consecutive
  duplicate lines, and whole paragraphs repeated verbatim.
- **Aggressive is opt-in.** `--aggressive` additionally collapses runs of
  spaces/tabs inside prose lines and deduplicates non-consecutive
  duplicate lines. It still never touches fenced code.
- **Everything is reported.** Counts per removal type, before/after
  character counts, estimated tokens (chars / 4 — an estimate, labelled
  as one), and an optional unified diff of what changed.

Usage:

    python3 prompt_compressor.py prompt.txt                 # to stdout
    python3 prompt_compressor.py prompt.txt -o clean.txt    # to file
    cat prompt.txt | python3 prompt_compressor.py -         # stdin
    python3 prompt_compressor.py prompt.txt --diff          # show diff
    python3 prompt_compressor.py prompt.txt --aggressive
    python3 prompt_compressor.py prompt.txt --boilerplate bp.txt

A boilerplate file lists literal lines (one per line, `#` comments
allowed) to strip wherever they appear outside code blocks — for the
filler lines your own templates keep re-adding.

Library use:

    from prompt_compressor import compress, CompressionResult
    result = compress(text)
    print(result.text, result.stats)

Stdlib-only Python 3.10+. No network, no dependencies.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from dataclasses import dataclass, field

CHARS_PER_TOKEN = 4  # rough English-text heuristic; an estimate, not a tokenizer


def estimate_tokens(text: str) -> int:
    """Estimate token count as ceil(chars / 4). An estimate, not a count."""
    if not text:
        return 0
    return -(-len(text) // CHARS_PER_TOKEN)


@dataclass
class Stats:
    trailing_whitespace_lines: int = 0
    blank_lines_removed: int = 0
    duplicate_lines_removed: int = 0
    duplicate_paragraphs_removed: int = 0
    boilerplate_lines_removed: int = 0
    space_runs_collapsed: int = 0
    chars_before: int = 0
    chars_after: int = 0

    @property
    def tokens_before(self) -> int:
        return -(-self.chars_before // CHARS_PER_TOKEN) if self.chars_before else 0

    @property
    def tokens_after(self) -> int:
        return -(-self.chars_after // CHARS_PER_TOKEN) if self.chars_after else 0

    @property
    def chars_saved(self) -> int:
        return self.chars_before - self.chars_after

    @property
    def savings_pct(self) -> float:
        if not self.chars_before:
            return 0.0
        return 100.0 * self.chars_saved / self.chars_before

    def to_dict(self) -> dict:
        return {
            "trailing_whitespace_lines": self.trailing_whitespace_lines,
            "blank_lines_removed": self.blank_lines_removed,
            "duplicate_lines_removed": self.duplicate_lines_removed,
            "duplicate_paragraphs_removed": self.duplicate_paragraphs_removed,
            "boilerplate_lines_removed": self.boilerplate_lines_removed,
            "space_runs_collapsed": self.space_runs_collapsed,
            "chars_before": self.chars_before,
            "chars_after": self.chars_after,
            "chars_saved": self.chars_saved,
            "est_tokens_before": self.tokens_before,
            "est_tokens_after": self.tokens_after,
            "est_tokens_saved": self.tokens_before - self.tokens_after,
            "savings_pct": round(self.savings_pct, 1),
        }


@dataclass
class CompressionResult:
    text: str
    stats: Stats = field(default_factory=Stats)


_FENCE_RE = re.compile(r"^\s*(```|~~~)")


def _split_segments(lines: list[str]) -> list[tuple[bool, list[str]]]:
    """Split lines into (is_code, lines) segments on fenced code blocks.

    Fence marker lines belong to the code segment, so a block passes
    through untouched including its delimiters.
    """
    segments: list[tuple[bool, list[str]]] = []
    current: list[str] = []
    in_code = False
    for line in lines:
        if _FENCE_RE.match(line):
            if in_code:
                current.append(line)
                segments.append((True, current))
                current = []
                in_code = False
            else:
                if current:
                    segments.append((False, current))
                current = [line]
                in_code = True
        else:
            current.append(line)
    if current:
        segments.append((in_code, current))
    return segments


def _compress_prose(lines: list[str], stats: Stats, aggressive: bool,
                    boilerplate: set[str]) -> list[str]:
    out: list[str] = []
    for line in lines:
        stripped = line.rstrip()
        if stripped != line:
            stats.trailing_whitespace_lines += 1
        line = stripped
        if boilerplate and line.strip() in boilerplate:
            stats.boilerplate_lines_removed += 1
            continue
        if aggressive:
            collapsed = re.sub(r"[ \t]{2,}", " ", line)
            if collapsed != line:
                stats.space_runs_collapsed += 1
                line = collapsed
        out.append(line)

    # Collapse runs of blank lines to a single blank line.
    collapsed_blanks: list[str] = []
    prev_blank = False
    for line in out:
        if line == "":
            if prev_blank:
                stats.blank_lines_removed += 1
                continue
            prev_blank = True
        else:
            prev_blank = False
        collapsed_blanks.append(line)
    out = collapsed_blanks

    # Deduplicate lines: consecutive only in safe mode, global (keeping
    # first occurrence) in aggressive mode. Blank lines are exempt.
    deduped: list[str] = []
    seen: set[str] = set()
    for line in out:
        if line != "":
            if aggressive:
                if line in seen:
                    stats.duplicate_lines_removed += 1
                    continue
                seen.add(line)
            else:
                if deduped and deduped[-1] == line:
                    stats.duplicate_lines_removed += 1
                    continue
        deduped.append(line)
    return deduped


def _dedup_paragraphs(lines: list[str], stats: Stats) -> list[str]:
    """Remove whole paragraphs (blank-line-separated blocks) that repeat
    verbatim. The first occurrence wins. Single-line paragraphs are left
    to line dedup."""
    paragraphs: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line == "":
            paragraphs.append(current)
            current = []
        else:
            current.append(line)
    paragraphs.append(current)

    seen: set[tuple[str, ...]] = set()
    kept: list[list[str]] = []
    for para in paragraphs:
        key = tuple(para)
        if len(para) >= 2 and key in seen:
            stats.duplicate_paragraphs_removed += 1
            continue
        if len(para) >= 2:
            seen.add(key)
        kept.append(para)

    out: list[str] = []
    for i, para in enumerate(kept):
        if i:
            out.append("")
        out.extend(para)
    return out


def compress(text: str, aggressive: bool = False,
             boilerplate: set[str] | None = None) -> CompressionResult:
    """Compress a prompt. Fenced code blocks pass through byte-identical."""
    stats = Stats(chars_before=len(text))
    boilerplate = boilerplate or set()
    lines = text.split("\n")
    segments = _split_segments(lines)

    out_lines: list[str] = []
    for is_code, seg_lines in segments:
        if is_code:
            out_lines.extend(seg_lines)
        else:
            out_lines.extend(
                _dedup_paragraphs(
                    _compress_prose(seg_lines, stats, aggressive, boilerplate),
                    stats,
                )
            )

    # Trim leading/trailing blank lines of the whole document.
    while out_lines and out_lines[0] == "":
        out_lines.pop(0)
        stats.blank_lines_removed += 1
    while out_lines and out_lines[-1] == "":
        out_lines.pop()
        stats.blank_lines_removed += 1

    result_text = "\n".join(out_lines)
    if result_text and text.endswith("\n"):
        result_text += "\n"
    stats.chars_after = len(result_text)
    return CompressionResult(text=result_text, stats=stats)


def load_boilerplate(path: str) -> set[str]:
    entries: set[str] = set()
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if line and not line.startswith("#"):
                entries.add(line)
    return entries


def format_summary(stats: Stats) -> str:
    d = stats.to_dict()
    lines = [
        f"chars: {d['chars_before']} -> {d['chars_after']} "
        f"(saved {d['chars_saved']}, {d['savings_pct']}%)",
        f"est. tokens: {d['est_tokens_before']} -> {d['est_tokens_after']} "
        f"(saved {d['est_tokens_saved']}; chars/4 estimate, not a tokenizer)",
        "removed: "
        f"{d['duplicate_paragraphs_removed']} duplicate paragraphs, "
        f"{d['duplicate_lines_removed']} duplicate lines, "
        f"{d['blank_lines_removed']} blank lines, "
        f"{d['boilerplate_lines_removed']} boilerplate lines; "
        f"trimmed trailing whitespace on {d['trailing_whitespace_lines']} lines, "
        f"collapsed {d['space_runs_collapsed']} space runs",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Strip token waste from a prompt (code blocks untouched).")
    parser.add_argument("input", help="input file, or - for stdin")
    parser.add_argument("-o", "--output", help="write result here (default: stdout)")
    parser.add_argument("--aggressive", action="store_true",
                        help="also collapse internal space runs and dedupe "
                             "non-consecutive duplicate lines (prose only)")
    parser.add_argument("--boilerplate", metavar="FILE",
                        help="file of literal filler lines to strip")
    parser.add_argument("--diff", action="store_true",
                        help="print a unified diff of the changes to stderr")
    parser.add_argument("--json", action="store_true",
                        help="print the stats as JSON to stderr")
    parser.add_argument("--quiet", action="store_true",
                        help="suppress the summary on stderr")
    args = parser.parse_args(argv)

    if args.input == "-":
        original = sys.stdin.read()
    else:
        with open(args.input, encoding="utf-8") as fh:
            original = fh.read()

    boilerplate = load_boilerplate(args.boilerplate) if args.boilerplate else set()
    result = compress(original, aggressive=args.aggressive, boilerplate=boilerplate)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(result.text)
    else:
        sys.stdout.write(result.text)

    if args.diff:
        diff = difflib.unified_diff(
            original.splitlines(), result.text.splitlines(),
            fromfile="before", tofile="after", lineterm="")
        sys.stderr.write("\n".join(diff) + "\n")
    if args.json:
        sys.stderr.write(json.dumps(result.stats.to_dict(), indent=2) + "\n")
    elif not args.quiet:
        sys.stderr.write(format_summary(result.stats) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

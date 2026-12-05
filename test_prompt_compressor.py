#!/usr/bin/env python3
"""Offline self-tests for prompt_compressor. Run: python3 test_prompt_compressor.py"""

import io
import os
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from prompt_compressor import compress, estimate_tokens, load_boilerplate, main

FAILURES = []


def check(name, cond):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}")
        FAILURES.append(name)


CODE_BLOCK = "```python\ndef  f( x ):\n    return   x  +  1\n\n\n```"


def test_code_block_byte_identical():
    text = "Intro line.\n\n" + CODE_BLOCK + "\n\nOutro."
    result = compress(text)
    check("fenced code block passes through byte-identical",
          CODE_BLOCK in result.text)


def test_code_block_untouched_in_aggressive():
    text = "a  b   c\n\n" + CODE_BLOCK
    result = compress(text, aggressive=True)
    check("aggressive mode still never touches code", CODE_BLOCK in result.text)
    check("aggressive collapses prose space runs", "a b c" in result.text)


def test_blank_line_collapse():
    result = compress("one\n\n\n\n\ntwo")
    check("blank runs collapse to one blank line", result.text == "one\n\ntwo")
    check("blank lines counted", result.stats.blank_lines_removed == 3)


def test_trailing_whitespace():
    result = compress("hello   \nworld\t\n")
    check("trailing whitespace stripped", result.text == "hello\nworld\n")
    check("trailing whitespace counted", result.stats.trailing_whitespace_lines == 2)


def test_consecutive_duplicate_lines():
    result = compress("do the thing\ndo the thing\nnext")
    check("consecutive duplicate line removed", result.text == "do the thing\nnext")
    check("duplicate counted", result.stats.duplicate_lines_removed == 1)


def test_nonconsecutive_dupes_safe_vs_aggressive():
    text = "alpha\nbeta\nalpha"
    safe = compress(text)
    check("safe mode keeps non-consecutive dupes", safe.text == text)
    agg = compress(text, aggressive=True)
    check("aggressive removes non-consecutive dupes", agg.text == "alpha\nbeta")


def test_duplicate_paragraph_removed():
    para = "Context line one.\nContext line two."
    text = para + "\n\nMiddle.\n\n" + para
    result = compress(text)
    check("repeated paragraph removed", result.text == para + "\n\nMiddle.")
    check("paragraph removal counted", result.stats.duplicate_paragraphs_removed == 1)


def test_boilerplate_stripped():
    text = "Real content.\nPlease respond helpfully.\nMore content."
    result = compress(text, boilerplate={"Please respond helpfully."})
    check("boilerplate line stripped",
          result.text == "Real content.\nMore content.")
    check("boilerplate counted", result.stats.boilerplate_lines_removed == 1)


def test_boilerplate_file_loading():
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
        fh.write("# comment\nFiller line.\n\nAnother filler.\n")
        path = fh.name
    try:
        entries = load_boilerplate(path)
    finally:
        os.unlink(path)
    check("boilerplate file parses, comments skipped",
          entries == {"Filler line.", "Another filler."})


def test_stats_math():
    result = compress("aaaa\n\n\n\nbbbb")
    d = result.stats.to_dict()
    check("chars_before correct", d["chars_before"] == len("aaaa\n\n\n\nbbbb"))
    check("chars_after correct", d["chars_after"] == len(result.text))
    check("chars_saved = before - after",
          d["chars_saved"] == d["chars_before"] - d["chars_after"])
    check("estimate_tokens is ceil(chars/4)",
          estimate_tokens("123456789") == 3 and estimate_tokens("") == 0)


def test_idempotent():
    text = ("Header.   \n\n\nRepeated context A.\nRepeated context B.\n\n"
            "Body line.\nBody line.\n\nRepeated context A.\nRepeated context B.\n")
    once = compress(text).text
    twice = compress(once).text
    check("compression is idempotent", once == twice)


def test_empty_and_tiny():
    check("empty input stays empty", compress("").text == "")
    check("single line unchanged", compress("hello").text == "hello")


def test_cli_roundtrip():
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "in.txt")
        dst = os.path.join(td, "out.txt")
        with open(src, "w") as fh:
            fh.write("keep me\ndup\ndup\n\n\n\nend\n")
        err = io.StringIO()
        with redirect_stderr(err):
            rc = main([src, "-o", dst])
        with open(dst) as fh:
            out = fh.read()
    check("CLI exit 0", rc == 0)
    check("CLI output compressed", out == "keep me\ndup\n\nend\n")
    check("CLI prints summary to stderr", "chars:" in err.getvalue())


def test_cli_stdin_and_diff():
    stdin_backup = sys.stdin
    sys.stdin = io.StringIO("x\nx\ny")
    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(["-", "--diff"])
    finally:
        sys.stdin = stdin_backup
    check("CLI stdin works", rc == 0 and out.getvalue() == "x\ny")
    check("CLI --diff shows removal", "-x" in err.getvalue())


def main_tests():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"\n{len(tests)} test functions, {len(FAILURES)} failures")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main_tests())

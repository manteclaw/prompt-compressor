# prompt-compressor

Strip token waste from prompts before they are sent to an LLM — and see
exactly what was removed.

Prompts assembled by agents and templates accrete waste: the same context
block pasted in by two layers, runs of blank lines, trailing whitespace,
instruction lines repeated verbatim. Every wasted character is paid for on
every call. This tool removes the waste conservatively and reports the
savings in characters and estimated tokens.

## What it removes

- **Duplicate paragraphs** — whole blank-line-separated blocks that repeat
  verbatim (first occurrence wins).
- **Duplicate lines** — consecutive repeats in safe mode; in
  `--aggressive` mode, any repeated non-blank line.
- **Excess blank lines** — runs collapse to a single blank line; leading
  and trailing blank lines are trimmed.
- **Trailing whitespace** — stripped from every prose line.
- **Boilerplate lines** — literal filler lines you list in a
  `--boilerplate` file, stripped wherever they appear.
- **Space runs** (`--aggressive` only) — runs of spaces/tabs inside prose
  lines collapse to one space.

## The safety rule: code is sacred

Fenced code blocks (``` or ~~~) pass through **byte-identical in every
mode**. Their internal spacing, blank lines, and alignment are never
touched. Everything above applies to prose only. The default mode sticks
to removals that cannot change meaning; anything riskier is behind
`--aggressive`.

## Quick start

```bash
python3 prompt_compressor.py prompt.txt                  # compressed to stdout, summary to stderr
python3 prompt_compressor.py prompt.txt -o clean.txt     # write to a file
cat prompt.txt | python3 prompt_compressor.py -          # stdin
python3 prompt_compressor.py prompt.txt --diff           # also print a unified diff
python3 prompt_compressor.py prompt.txt --aggressive     # prose space-collapse + global line dedupe
python3 prompt_compressor.py prompt.txt --boilerplate bp.txt
python3 prompt_compressor.py prompt.txt --json           # stats as JSON (stderr)
python3 test_prompt_compressor.py                        # offline self-tests
```

Example summary (stderr):

```
chars: 1843 -> 1207 (saved 636, 34.5%)
est. tokens: 461 -> 302 (saved 159; chars/4 estimate, not a tokenizer)
removed: 1 duplicate paragraphs, 3 duplicate lines, 5 blank lines, 0 boilerplate lines; trimmed trailing whitespace on 12 lines, collapsed 0 space runs
```

Library use:

```python
from prompt_compressor import compress

result = compress(text)                    # safe mode
result = compress(text, aggressive=True)   # opt-in extras
print(result.text)
print(result.stats.to_dict())
```

A boilerplate file is one literal line per entry; blank lines and lines
starting with `#` are ignored:

```
# my template's filler
Please respond helpfully.
As an AI language model,
```

## Limits

- **Token counts are estimates.** Savings are computed as characters / 4,
  the usual rough heuristic for English text. It is labelled an estimate
  everywhere it appears; use a real tokenizer for billing-grade numbers.
- **Deduplication is verbatim.** Two paragraphs that say the same thing in
  different words are both kept — this is not semantic compression, and it
  never rewrites your text.
- **Only fenced code blocks are protected.** Indented code blocks and
  inline code spans are treated as prose; in safe mode the only changes
  that can reach them are trailing-whitespace trims and duplicate-line
  removal, but if your prompt is mostly indented code, review the
  `--diff` before sending.
- An unclosed fence makes the rest of the document "code" (protected,
  uncompressed) rather than risk mangling it.
- Stdlib-only Python 3.10+, no dependencies, no network.

## License

MIT — see `LICENSE`.

---
<!-- manteclaw-funnel -->
**More from Manteclaw:** free MCP server with 100 tools (no API key) — add `https://manteclaw-mcp-lite.fly.dev/mcp` to your MCP client. Paid per-call x402 APIs (signed receipts, five chains): https://manteclaw-x402.fly.dev/ · Offline dev-tool bundles: [Protocol Dev Toolkit](https://payhip.com/b/ek1vQ) and more at https://payhip.com/Manteclaw

<p align="center">
  <img src="assets/banner.png" alt="library-cli: give a small local AI a library card" width="100%">
</p>

<p align="center">
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-030B16?style=flat-square">
  <img alt="Runs on Ollama" src="https://img.shields.io/badge/runs%20on-Ollama-030B16?style=flat-square">
  <img alt="MIT license" src="https://img.shields.io/badge/license-MIT-030B16?style=flat-square">
</p>

`library` lets a small model that runs on your own computer (through [Ollama](https://ollama.com))
search and read **your own documents** (PDF, EPUB, saved web pages) or **Wikipedia**, then answer
with the page it read. The model decides by itself when it knows the answer and when it should
look it up. Nothing leaves your computer except Wikipedia searches, and only when you ask for them.

<p align="center">
  <img src="assets/demo-docs.gif" alt="The same question from memory and with a library of textbooks: from memory the model says it cannot be answered; with the books it searches, calculates and answers 8, citing page 44" width="100%">
</p>

<details>
<summary>The same run as plain text</summary>

```
$ library ask "Alphonso splits his weekly money between burgers and bus tickets. If he buys 3 burgers, how many bus tickets can he still buy?" --docs ~/Textbooks
> search words=burger bus ticket money
> calc expression=(10 - 3 * 2) / 0.5

Based on the information found in "Principles of Economics" (book 4), Alphonso has $10 in
spending money each week. Burgers cost $2 each, and bus tickets are 50 cents ($0.50) each.
...
**Answer: 8**

Source: Book 4 (Principles of Economics), page 44

[documents, qwen3.5:4b, 14.1s]
```

</details>

## What you need

- About 8 GB of RAM.
- [Ollama](https://ollama.com/download), then the model:
  ```bash
  ollama pull qwen3.5:4b
  ```
- Python 3.9 or newer.

## Install

With [pipx](https://pipx.pypa.io) (recommended):

```bash
pipx install git+https://github.com/lnferenza/library-cli
```

Or in a virtual environment:

```bash
python3 -m venv ~/.library-cli
~/.library-cli/bin/pip install git+https://github.com/lnferenza/library-cli
~/.library-cli/bin/library --version
```

## Use it

Put your PDFs, EPUBs or saved web pages (`.html`) in a folder, then:

```bash
library ask "Why does rent control cause a shortage?" --docs ~/StudyNotes
library ask "Who is the current UK prime minister?" --wiki
library ask "Who is the current UK prime minister?" --no-docs   # memory only, to compare
```

With `--wiki` it looks up anything that may have changed since the model was trained:

<p align="center">
  <img src="assets/demo-wiki.gif" alt="Who is the current pope? From memory the model says Pope Francis; with Wikipedia it searches, reads the article and answers Pope Leo XIV" width="100%">
</p>

Without `--docs`, it uses the folder you are in. The first time it opens a big book it reads
the whole file once (a 1,000-page PDF took about 10 seconds on a recent Mac); after that it is instant.

You can also look through the documents yourself, with the same tools the model uses:

```bash
library books --docs ~/StudyNotes            # list them, numbered
library contents 2 --docs ~/StudyNotes       # table of contents of document 2
library read 2 4.1 --docs ~/StudyNotes       # read section 4.1
library read 2 p88 --docs ~/StudyNotes       # read page 88
library search rent control --docs ~/StudyNotes
```

### Options for `ask`

| Option | What it does |
| --- | --- |
| `--docs FOLDER` | where your documents are (default: this folder) |
| `--wiki` | search Wikipedia instead of your documents |
| `--no-docs` | no tools: the model answers from memory |
| `--model NAME` | another Ollama model with tool calling (default `qwen3.5:4b`) |
| `--log FILE` | save every step (searches, pages read, answer) as JSON lines |
| `--think` | let the model think before it acts (slower, and small models can loop) |
| `--steps N` | most tool calls before it must answer (default 20) |

Ollama on another machine or port: set `OLLAMA_HOST`, as for Ollama itself
(`OLLAMA_HOST=192.0.2.10:11434 library ask ...`).

## What it is good at, and what it is not

It helps when **the answer is written somewhere**: a number, a definition, a rule, a dose in
a textbook, a date or a recent event on Wikipedia. In our tests a 4B model went from mostly
wrong to mostly right on questions like that, and it picked the right book by itself.

It does **not** make the model reason better. Multi-step problems stay hard, and it can still
misread a page or mix two numbers up: check the page it cites. It is not medical, legal or
financial advice.

Scanned PDFs (pictures of pages, with no text inside) cannot be read: `library` warns you.
Run them through OCR first.

## How it works

The model gets a few simple tools (`books`, `contents`, `read`, `search`, `calc`, or
`wiki_search` and `wiki_read`) and the list of your documents. It calls the tools through
Ollama's tool calling until it has what it needs, then answers. The tools are built for
small models: short outputs, forgiving arguments, and every error says what to try next.

Extracted text is cached in `~/.cache/library-cli` (change it with `LIBRARY_CLI_CACHE`).
Delete that folder any time.

## Tests

```bash
python3 -m pip install pypdf
python3 -m unittest discover -s tests
```

## License

MIT

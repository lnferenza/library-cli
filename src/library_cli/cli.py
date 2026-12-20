"""library: let a small local model search and read your documents (PDF, EPUB, HTML), or Wikipedia.

Examples:
  library ask "What does chapter 3 say about inflation?" --docs ~/StudyNotes
  library ask "Who won the last World Cup?" --wiki
  library search inflation rent control --docs ~/StudyNotes
"""
import argparse
import json
import sys
import time
import urllib.error
from pathlib import Path

from . import __version__, agent
from .books import Library
from .tools import Toolbox, calc

DEFAULT_MODEL = "qwen3.5:4b"


class Stop(Exception):
    """A problem the user can fix: printed as one line, exit code 1."""


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except Stop as problem:
        print(f"library: {problem}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


def build_parser():
    docs = argparse.ArgumentParser(add_help=False)
    docs.add_argument("--docs", default=".", type=Path, metavar="FOLDER",
                      help="folder with your PDF, EPUB or HTML files (default: this folder)")
    parser = argparse.ArgumentParser(prog="library", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"library-cli {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = commands.add_parser("ask", parents=[docs], help="let a local model answer a question")
    p.add_argument("question")
    p.add_argument("--wiki", action="store_true", help="search Wikipedia instead of your documents")
    p.add_argument("--no-docs", action="store_true", help="answer from memory only, to compare")
    p.add_argument("--model", default=DEFAULT_MODEL, help=f"Ollama model (default: {DEFAULT_MODEL})")
    p.add_argument("--no-calc", action="store_true", help="take away the calculator")
    p.add_argument("--think", action="store_true", help="let the model think first (slower)")
    p.add_argument("--steps", type=int, default=20, help="most tool calls before it must answer")
    p.add_argument("--log", type=Path, metavar="FILE", help="save every step to this file (JSON lines)")

    commands.add_parser("books", parents=[docs], help="list your documents")
    p = commands.add_parser("contents", parents=[docs], help="table of contents of a document")
    p.add_argument("book", help="document number")
    p.add_argument("section", nargs="?")
    p = commands.add_parser("read", parents=[docs], help="read a section (4.2) or a page (p12)")
    p.add_argument("book", help="document number")
    p.add_argument("section")
    p.add_argument("--part", type=int)
    p = commands.add_parser("search", parents=[docs], help="find words in your documents")
    p.add_argument("words", nargs="+")
    p = commands.add_parser("calc", help="calculator")
    p.add_argument("expression", nargs="+")
    return parser


def run(args):
    if args.command == "calc":
        print(calc(" ".join(args.expression)))
        return 0
    if args.command == "ask":
        return ask(args)

    box = Toolbox(load_library(args.docs))
    if args.command == "books":
        print(box.run("books", {}))
    elif args.command == "contents":
        print(box.run("contents", {"book": args.book, "section": args.section}))
    elif args.command == "read":
        where = {"page": args.section[1:]} if args.section.lower().startswith("p") else {"section": args.section}
        print(box.run("read", {"book": args.book, "part": args.part, **where}))
    else:
        print(box.run("search", {"words": " ".join(args.words)}))
    return 0


def load_library(folder):
    folder = folder.expanduser()
    if not folder.is_dir():
        raise Stop(f"Folder not found: {folder}")

    def announce(path):
        print(f"Reading {path.name} (first time only, big files take a while)...", file=sys.stderr, flush=True)

    library = Library(folder, on_read=announce)
    if not library.books:
        raise Stop(f"No PDF, EPUB or HTML files in {folder.resolve()}. Put your documents there or use --docs FOLDER.")
    for book in library.books:
        if sum(len(page.strip()) for page in book.pages) < 20:
            print(f"Warning: {book.path.name} has no text (a scanned PDF?). The model cannot read it.",
                  file=sys.stderr)
    return library


def ask(args):
    if args.no_docs:
        box, mode = None, "memory only"
    elif args.wiki:
        from .wiki import WikiToolbox
        box, mode = WikiToolbox(), "wikipedia"
    else:
        box, mode = Toolbox(load_library(args.docs), with_calc=not args.no_calc), "documents"

    started = time.time()
    log = args.log.expanduser().open("w", encoding="utf-8") if args.log else None

    def record(event):
        event.update(t=round(time.time() - started, 2), model=args.model, mode=mode)
        if log:
            log.write(json.dumps(event, ensure_ascii=False) + "\n")
            log.flush()
        if event["type"] == "tool_call":
            shown = " ".join(f"{k}={v}" for k, v in event["args"].items())
            print(f"> {event['name']} {shown}", flush=True)
        elif event["type"] == "answer":
            print(f"\n{event['text']}")

    try:
        agent.ask(args.question, agent.ollama_chat(args.model, args.think), box, record, args.steps)
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")
        if error.code == 404 and "not found" in detail:
            raise Stop(f"Ollama does not have the model {args.model}. Download it with: ollama pull {args.model}")
        raise Stop(f"Ollama error {error.code}: {detail}")
    except (urllib.error.URLError, ConnectionError) as error:
        reason = getattr(error, "reason", error)
        raise Stop(f"Cannot reach Ollama at {agent.ollama_host()} ({reason}). "
                   "Open the Ollama app or run: ollama serve")
    finally:
        if log:
            log.close()
    saved = f", log: {args.log}" if args.log else ""
    print(f"\n[{mode}, {args.model}, {time.time() - started:.1f}s{saved}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())

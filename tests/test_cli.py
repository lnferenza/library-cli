import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import support  # noqa: F401

from make_pdf import make_pdf

from library_cli import __version__
from library_cli.cli import main


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue(), err.getvalue()


class FakeOllama:
    """A local stand-in for Ollama's /api/chat: answers `reply` with `status`."""

    def __init__(self, status=200, reply=None):
        bodies = self.bodies = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                data = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.host = f"127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.docs = Path(self.tmp.name) / "docs"
        self.docs.mkdir()
        make_pdf(self.docs / "Notes.pdf", ["The capital of Atlantis is Poseidonia."])
        self.old_host = os.environ.get("OLLAMA_HOST")

    def tearDown(self):
        if self.old_host is None:
            os.environ.pop("OLLAMA_HOST", None)
        else:
            os.environ["OLLAMA_HOST"] = self.old_host
        self.tmp.cleanup()

    def fake(self, **kwargs):
        server = FakeOllama(**kwargs)
        self.addCleanup(server.close)
        os.environ["OLLAMA_HOST"] = server.host
        return server

    def test_version(self):
        code, out, _ = run("--version")
        self.assertEqual(code, 0)
        self.assertIn(__version__, out)

    def test_books_in_the_folder_given_with_docs(self):
        code, out, _ = run("books", "--docs", str(self.docs))
        self.assertEqual(code, 0)
        self.assertIn("Notes", out)

    def test_search_uses_the_current_folder_by_default(self):
        here = os.getcwd()
        os.chdir(self.docs)
        try:
            code, out, _ = run("search", "Atlantis")
        finally:
            os.chdir(here)
        self.assertEqual(code, 0)
        self.assertIn("Poseidonia", out)

    def test_missing_folder_is_one_clear_line(self):
        code, _, err = run("books", "--docs", str(self.docs / "nope"))
        self.assertEqual(code, 1)
        self.assertIn("Folder not found", err)
        self.assertNotIn("Traceback", err)

    def test_folder_without_documents_says_what_to_put_there(self):
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        code, _, err = run("books", "--docs", str(empty))
        self.assertEqual(code, 1)
        self.assertIn("No PDF, EPUB or HTML files", err)

    def test_scanned_pdf_gets_a_warning(self):
        make_pdf(self.docs / "Scan.pdf", [""])
        code, out, err = run("books", "--docs", str(self.docs))
        self.assertEqual(code, 0)
        self.assertIn("Scan.pdf has no text", err)
        self.assertIn("Notes", out)

    def test_first_read_of_a_book_is_announced_once(self):
        _, _, first = run("books", "--docs", str(self.docs))
        _, _, second = run("books", "--docs", str(self.docs))
        self.assertIn("Reading Notes.pdf", first)
        self.assertNotIn("Reading", second)

    def test_ollama_not_running(self):
        os.environ["OLLAMA_HOST"] = "127.0.0.1:1"
        code, _, err = run("ask", "Capital of Atlantis?", "--docs", str(self.docs))
        self.assertEqual(code, 1)
        self.assertIn("Cannot reach Ollama at http://127.0.0.1:1", err)
        self.assertIn("ollama serve", err)
        self.assertNotIn("Traceback", err)

    def test_model_not_pulled(self):
        self.fake(status=404, reply={"error": "model 'tiny' not found"})
        code, _, err = run("ask", "Capital of Atlantis?", "--docs", str(self.docs), "--model", "tiny")
        self.assertEqual(code, 1)
        self.assertIn("ollama pull tiny", err)

    def test_answer_and_log_file(self):
        server = self.fake(reply={"message": {"role": "assistant", "content": "Poseidonia"}})
        log = Path(self.tmp.name) / "run.jsonl"
        code, out, _ = run("ask", "Capital of Atlantis?", "--docs", str(self.docs), "--log", str(log))
        self.assertEqual(code, 0)
        self.assertIn("Poseidonia", out)
        self.assertIn("search", [t["function"]["name"] for t in server.bodies[0]["tools"]])
        events = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual(events[-1]["type"], "answer")

    def test_no_log_file_unless_asked(self):
        self.fake(reply={"message": {"role": "assistant", "content": "Poseidonia"}})
        run("ask", "Capital of Atlantis?", "--docs", str(self.docs))
        self.assertEqual([p.name for p in self.docs.iterdir()], ["Notes.pdf"])

    def test_no_docs_gives_the_model_no_tools(self):
        server = self.fake(reply={"message": {"role": "assistant", "content": "Gold"}})
        code, _, _ = run("ask", "Capital of Atlantis?", "--no-docs")
        self.assertEqual(code, 0)
        self.assertEqual(server.bodies[0]["tools"], [])

    def test_wiki_gives_the_wikipedia_tools_and_needs_no_folder(self):
        server = self.fake(reply={"message": {"role": "assistant", "content": "Rome"}})
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        code, _, _ = run("ask", "Capital of Italy?", "--wiki", "--docs", str(empty))
        self.assertEqual(code, 0)
        self.assertIn("wiki_search", [t["function"]["name"] for t in server.bodies[0]["tools"]])


if __name__ == "__main__":
    unittest.main()

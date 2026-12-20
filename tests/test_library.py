import os
import re
import tempfile
import unittest
from pathlib import Path

import support  # noqa: E402,F401

from make_epub import make_epub  # noqa: E402
from make_pdf import make_pdf  # noqa: E402

from library_cli import agent  # noqa: E402
from library_cli.books import Library  # noqa: E402
from library_cli.tools import Toolbox, calc  # noqa: E402


def sample_library(folder):
    make_pdf(folder / "Flight_Basics.pdf",
             ["Weight and Balance\nThe arm is the distance from the datum.\nMoment\nMoment equals weight times arm.",
              "More about moment.\nFuel Planning\nAvgas weighs 6 pounds per gallon.",
              "Keep a 30 minute fuel reserve by day."],
             outline=[("Weight and Balance", 1, None), ("Moment", 1, "Weight and Balance"),
                      ("Fuel Planning", 2, None)])
    make_pdf(folder / "No_Bookmarks.pdf", [f"Chapter page {n}\nwind correction angle {n}" for n in range(1, 13)])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        folder = Path(self.tmp.name)
        sample_library(folder)
        self.lib = Library(folder)
        self.box = Toolbox(self.lib)

    def tearDown(self):
        self.tmp.cleanup()


class BooksTest(Base):
    def test_books_are_numbered_with_readable_titles(self):
        out = self.box.run("books", {})
        self.assertIn("1. Flight Basics (3 pages)", out)
        self.assertIn("2. No Bookmarks (12 pages)", out)

    def test_contents_uses_bookmarks_as_numbered_sections(self):
        out = self.box.run("contents", {"book": 1})
        self.assertIn("1 Weight and Balance (p1)", out)
        self.assertIn("1.1 Moment (p1)", out)
        self.assertIn("2 Fuel Planning (p2)", out)

    def test_contents_without_bookmarks_splits_by_pages(self):
        out = self.box.run("contents", {"book": 2})
        self.assertIn("1 Chapter page 1 (p1)", out)
        self.assertIn("2 Chapter page 11 (p11)", out)

    def test_read_stops_where_the_next_section_starts(self):
        out = self.box.run("read", {"book": 1, "section": "1.1"})
        self.assertIn("Moment equals weight times arm.", out)
        self.assertIn("More about moment.", out)
        self.assertNotIn("datum", out)
        self.assertNotIn("Avgas", out)

    def test_parent_section_includes_its_children(self):
        out = self.box.run("read", {"book": 1, "section": "1"})
        self.assertIn("datum", out)
        self.assertIn("times arm", out)
        self.assertNotIn("Avgas", out)

    def test_reading_a_subsection_lists_the_rest_of_its_chapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_pdf(Path(tmp) / "Manual.pdf",
                     ["Loading\nIntro.", "Empty\nEmpty weight 400 kg.", "Seats\nPilot arm 1.4 m.", "Limits\nMax 600 kg."],
                     outline=[("Loading", 1, None), ("Empty", 2, "Loading"),
                              ("Seats", 3, "Loading"), ("Limits", 4, "Loading")])
            out = Toolbox(Library(Path(tmp))).run("read", {"book": 1, "section": "1.2"})
        self.assertIn("Pilot arm", out)
        self.assertIn("Same chapter: 1.1 Empty, 1.3 Limits", out)

    def test_page_and_section_together_reads_the_page(self):
        out = self.box.run("read", {"book": 1, "page": 3, "section": "1.1"})
        self.assertIn("30 minute fuel reserve", out)

    def test_long_section_is_cut_into_parts(self):
        box = Toolbox(self.lib, max_chars=60)
        first = box.run("read", {"book": 1, "section": "2"})
        self.assertIn("part 1 of", first)
        self.assertIn("part=2", first)
        self.assertIn("part 2 of", box.run("read", {"book": 1, "section": "2", "part": 2}))

    def test_search_returns_book_page_and_section(self):
        out = self.box.run("search", {"words": "avgas gallon"})
        self.assertIn("book 1 (Flight Basics), section 2, page 2", out)
        self.assertIn("6 pounds", out)

    def test_search_results_name_the_book(self):
        out = self.box.run("search", {"words": "avgas"})
        self.assertIn("book 1 (Flight Basics)", out)

    def test_search_without_hits_says_what_to_try(self):
        self.assertIn("Try", self.box.run("search", {"words": "zeppelin"}))

    def test_read_can_open_a_single_page(self):
        out = self.box.run("read", {"book": 2, "page": 7})
        self.assertIn("Chapter page 7", out)
        self.assertNotIn("Chapter page 8", out)

    def test_a_long_table_of_contents_shows_chapters_first(self):
        box = Toolbox(self.lib, max_lines=2)
        out = box.run("contents", {"book": 1})
        self.assertNotIn("1.1 Moment", out)
        self.assertIn("section=", out)
        self.assertIn("1.1 Moment", box.run("contents", {"book": 1, "section": "1"}))

    def test_sloppy_arguments_from_small_models_still_work(self):
        out = self.box.run("read", {"book": "book 1", "section": "Section 1.1."})
        self.assertIn("times arm", out)

    def test_wrong_arguments_explain_the_next_step(self):
        self.assertIn("1 to 2", self.box.run("contents", {"book": 9}))
        self.assertIn("contents", self.box.run("read", {"book": 1, "section": "7.7"}))
        self.assertIn("Missing", self.box.run("read", {"book": 1}))
        self.assertIn("No tool", self.box.run("fly", {}))


class EpubTest(unittest.TestCase):
    """Project Gutenberg books come as EPUB: chapters from the table of contents, text cut into pages."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        folder = Path(self.tmp.name)
        long_text = " ".join(f"Line {n} of the long chapter about Nero." for n in range(400))
        make_epub(folder / "Suetonius_Twelve_Caesars.epub",
                  [("a.html", '<h1 id="t">THE TWELVE CAESARS</h1><h2 id="j">JULIUS CAESAR</h2>'
                              '<p>Caesar was born in the consulship of Marius.</p>'
                              '<h2 id="a">AUGUSTUS</h2><p>Augustus lived seventy-six years.</p>'
                              '<p id="x">(427)</p><p>He was buried on the Campus Martius.</p>'),
                   ("b.html", f'<h2 id="n">NERO</h2><p>{long_text}</p><p>Nero died at thirty-two.</p>')],
                  [("THE TWELVE CAESARS", "a.html#t", 0), ("JULIUS CAESAR", "a.html#j", 1),
                   ("AUGUSTUS", "a.html#a", 1), ("(427)", "a.html#x", 1), ("NERO", "b.html#n", 1)])
        self.box = Toolbox(Library(folder))

    def tearDown(self):
        self.tmp.cleanup()

    def test_epub_books_are_listed(self):
        self.assertIn("1. Suetonius Twelve Caesars", self.box.run("books", {}))

    def test_contents_come_from_the_table_of_contents_without_page_numbers(self):
        out = self.box.run("contents", {"book": 1})
        self.assertIn("1.1 JULIUS CAESAR", out)
        self.assertIn("1.2 AUGUSTUS", out)
        self.assertIn("1.3 NERO", out)
        self.assertNotIn("427", out)

    def test_reading_a_chapter_stops_at_the_next_one(self):
        out = self.box.run("read", {"book": 1, "section": "1.2"})
        self.assertIn("seventy-six years", out)
        self.assertIn("Campus Martius", out)
        self.assertNotIn("Marius", out)
        self.assertNotIn("Nero", out)

    def test_long_chapters_are_cut_into_pages_that_search_finds(self):
        out = self.box.run("search", {"words": "Nero died thirty-two"})
        self.assertIn("section 1.3", out)
        page = int(re.search(r"page (\d+)", out).group(1))
        self.assertGreater(page, 2)
        self.assertIn("Nero died at thirty-two", self.box.run("read", {"book": 1, "page": page}))


class SearchRankTest(unittest.TestCase):
    """Big libraries: a rare word matters more than common ones, and the snippet shows where it is."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        filler = " ".join(["The legions marched along the road."] * 30)
        pages = [f"Rome and the emperor. {filler} The emperor of Rome spoke." for _ in range(6)]
        pages.append(f"Rome. {filler} At Masada the defenders of Rome were nine hundred and sixty.")
        make_pdf(Path(self.tmp.name) / "History.pdf", pages)
        self.box = Toolbox(Library(Path(self.tmp.name)))

    def tearDown(self):
        self.tmp.cleanup()

    def test_rare_word_ranks_first(self):
        out = self.box.run("search", {"words": "Masada Rome emperor"})
        first = next(l for l in out.split("\n") if l.startswith("- "))
        self.assertIn("page 7", first)

    def test_snippet_shows_the_matched_words(self):
        out = self.box.run("search", {"words": "Rome Masada"})
        self.assertIn("nine hundred and sixty", out)


class HtmlTest(unittest.TestCase):
    """Saved web pages (Wikipedia): headings become sections, citation marks are dropped."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        (Path(self.tmp.name) / "Pope_Leo_XIV.html").write_text(
            "<html><head><style>.x{}</style></head><body>"
            "<p>Pope Leo XIV is the head of the Catholic Church.[1]</p>"
            "<section><h2 id='Early_life'>Early life</h2><p>He was born in Chicago.[2][a]</p></section>"
            "<section><h2 id='Papacy'>Papacy</h2><p>He was elected on May 8, 2025.</p>"
            "<h3 id='Name'>Choice of name</h3><p>He chose the name Leo.</p></section>"
            "<section><h2 id='References'>References</h2><p>Smith (2025). Elected pope. Retrieved May 9.</p></section>"
            "<section><h2 id='External_links'>External links</h2><p>Official elected page</p></section>"
            "</body></html>", encoding="utf-8")
        self.box = Toolbox(Library(Path(self.tmp.name)))

    def tearDown(self):
        self.tmp.cleanup()

    def test_headings_become_sections(self):
        out = self.box.run("contents", {"book": 1})
        self.assertIn("1 Summary", out)
        self.assertIn("2 Early life", out)
        self.assertIn("3 Papacy", out)
        self.assertIn("3.1 Choice of name", out)
        self.assertIn("head of the Catholic Church", self.box.run("read", {"book": 1, "section": "1"}))

    def test_reading_a_section_without_citation_marks(self):
        out = self.box.run("read", {"book": 1, "section": "2"})
        self.assertIn("He was born in Chicago.", out)
        self.assertNotIn("[2]", out)
        self.assertNotIn("elected", out)

    def test_references_and_links_are_left_out(self):
        self.assertNotIn("References", self.box.run("contents", {"book": 1}))
        self.assertNotIn("Retrieved", self.box.run("search", {"words": "elected"}))

    def test_search_finds_the_page(self):
        self.assertIn("Pope Leo XIV", self.box.run("search", {"words": "elected May 2025"}))


class ChapterNumberTest(unittest.TestCase):
    """Textbooks start with Contents and a Preface, so section 3 is not chapter 3: the tools say so."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        (Path(self.tmp.name) / "Python_Book.html").write_text(
            "<html><body>"
            "<section><h2>Contents</h2><p>Chapter 1 Statements. Chapter 2 Loops.</p></section>"
            "<section><h2>Preface</h2><p>Welcome to the book.</p></section>"
            "<section><h2>Chapter 1 Statements</h2><p>A statement does one thing.</p></section>"
            "<section><h2>Chapter 2 Loops</h2><p>A loop repeats. Use break to stop it.</p></section>"
            "</body></html>", encoding="utf-8")
        self.box = Toolbox(Library(Path(self.tmp.name)))

    def tearDown(self):
        self.tmp.cleanup()

    def test_contents_points_from_section_to_the_chapter(self):
        out = self.box.run("contents", {"book": 1, "section": "2"})
        self.assertIn("Chapter 2 is section 4", out)

    def test_read_points_from_section_to_the_chapter(self):
        out = self.box.run("read", {"book": 1, "section": "1"})
        self.assertIn("Chapter 1 is section 3", out)

    def test_no_note_when_the_numbers_match(self):
        self.assertNotIn("Careful", self.box.run("contents", {"book": 1, "section": "5"}))


class CacheTest(unittest.TestCase):
    def test_the_cache_stays_out_of_the_documents_folder(self):
        with tempfile.TemporaryDirectory() as docs:
            sample_library(Path(docs))
            Library(docs)
            self.assertEqual(sorted(p.name for p in Path(docs).iterdir()), ["Flight_Basics.pdf", "No_Bookmarks.pdf"])
            cached = list((Path(os.environ["LIBRARY_CLI_CACHE"]) / "books").glob("*Flight_Basics.pdf.json"))
            self.assertTrue(cached)

    def test_same_file_name_in_two_folders_gets_two_cache_entries(self):
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            make_pdf(Path(one) / "Notes.pdf", ["apples are red"])
            make_pdf(Path(two) / "Notes.pdf", ["bananas are yellow"])
            Library(one)
            self.assertIn("bananas", Toolbox(Library(two)).run("search", {"words": "bananas"}))


class CalcTest(unittest.TestCase):
    def test_arithmetic_and_trigonometry(self):
        self.assertEqual(calc("(6 * 40) + 1500"), "1740")
        self.assertEqual(calc("sin(radians(30)) * 10"), "5")
        self.assertEqual(calc("7 / 3"), "2.333333")
        self.assertEqual(calc("2^3"), "8")
        self.assertEqual(calc("1,500 + 1"), "1501")

    def test_refuses_code_and_huge_numbers(self):
        for bad in ("__import__('os').system('ls')", "open('x')", "9**9**9"):
            self.assertTrue(calc(bad).startswith("Cannot"), bad)


def fake_model(*replies):
    sent = []

    def chat(messages, tools):
        sent.append((list(messages), tools))
        return replies[min(len(sent), len(replies)) - 1]

    return chat, sent


def tool_call(name, **args):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"function": {"name": name, "arguments": args}}]}


class AgentTest(Base):
    def test_runs_the_tool_and_feeds_the_result_back(self):
        chat, sent = fake_model(tool_call("search", words="avgas"),
                                {"role": "assistant", "content": "6 pounds"})
        events = []
        answer = agent.ask("How heavy is avgas?", chat, self.box, events.append)
        self.assertEqual(answer, "6 pounds")
        self.assertEqual(sent[1][0][-1]["role"], "tool")
        self.assertIn("6 pounds per gallon", sent[1][0][-1]["content"])
        self.assertEqual([e["type"] for e in events], ["question", "tool_call", "tool_result", "answer"])

    def test_thinking_text_is_left_out_of_the_answer(self):
        chat, _ = fake_model({"role": "assistant", "content": "let me think...\n</think>\n\n42"})
        self.assertEqual(agent.ask("q", chat, None), "42")

    def test_without_books_the_model_gets_no_tools(self):
        chat, sent = fake_model({"role": "assistant", "content": "a guess"})
        self.assertEqual(agent.ask("q", chat, None), "a guess")
        self.assertEqual(sent[0][1], [])

    def test_repeating_a_call_is_refused(self):
        chat, sent = fake_model(tool_call("search", words="avgas"), tool_call("search", words="avgas"),
                                {"role": "assistant", "content": "ok"})
        agent.ask("q", chat, self.box)
        self.assertIn("already", sent[2][0][-1]["content"])

    def test_step_limit_forces_a_final_answer(self):
        chat, sent = fake_model(tool_call("books"), tool_call("contents", book=1),
                                {"role": "assistant", "content": "final"})
        self.assertEqual(agent.ask("q", chat, self.box, max_steps=2), "final")
        self.assertEqual(sent[-1][1], [])

    def test_at_the_step_limit_the_model_may_say_it_did_not_find_it(self):
        chat, sent = fake_model(tool_call("books"), tool_call("contents", book=1),
                                {"role": "assistant", "content": "final"})
        agent.ask("q", chat, self.box, max_steps=2)
        last = sent[-1][0][-1]["content"]
        self.assertIn("did not find", last)
        self.assertIn("Never invent", last)

    def test_calculator_can_be_switched_off(self):
        names = [t["function"]["name"] for t in Toolbox(self.lib, with_calc=False).schemas()]
        self.assertNotIn("calc", names)
        self.assertIn("calc", [t["function"]["name"] for t in self.box.schemas()])


if __name__ == "__main__":
    unittest.main()

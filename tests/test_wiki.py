import json
import urllib.error
import tempfile
import unittest
from pathlib import Path

import support  # noqa: E402,F401

from library_cli import agent  # noqa: E402
from library_cli.wiki import WikiToolbox  # noqa: E402

PAGE = ("<html><body><p>Pope Leo XIV is the head of the Catholic Church.[1]</p>"
        "<section><h2>Early life</h2><p>He was born in Chicago.</p></section>"
        "<section><h2>Papacy</h2><p>He was elected on May 8, 2025.</p></section>"
        "<section><h2>References</h2><p>Retrieved May 9.</p></section></body></html>")


def fake_fetch(asked):
    def fetch(url):
        asked.append(url)
        if "api.php" in url:
            return json.dumps({"query": {"search": [
                {"title": "Pope Leo XIV", "snippet": 'the <span class="searchmatch">pope</span> &quot;since&quot; 2025'}]}})
        return PAGE if url.endswith("Pope_Leo_XIV") else None
    return fetch


INFOBOX_PAGE = ("<html><body><table class='infobox'>" + "".join(f"<tr><td>Field {n}</td><td>value {n}</td></tr>"
                                                                  for n in range(400)) + "</table>"
                "<p>The prime minister of the United Kingdom is the head of government. The current prime minister "
                "is Andy Burnham, who has held the office since 20 July 2026.</p>"
                "<section><h2>History</h2><p>Old things.</p></section></body></html>")


class WikiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.asked = []
        self.box = WikiToolbox(fetch=fake_fetch(self.asked), cache=self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_search_lists_titles_without_html(self):
        out = self.box.run("wiki_search", {"words": "current pope"})
        self.assertIn('- Pope Leo XIV: ...the pope "since" 2025...', out)
        self.assertIn("srsearch=current+pope", self.asked[0])

    def test_reading_an_article_gives_summary_and_sections(self):
        out = self.box.run("wiki_read", {"title": "Pope Leo XIV"})
        self.assertIn("head of the Catholic Church.", out)
        self.assertNotIn("[1]", out)
        self.assertIn("2 Early life", out)
        self.assertIn("3 Papacy", out)
        self.assertNotIn("References", out)

    def test_reading_a_section(self):
        out = self.box.run("wiki_read", {"title": "Pope_Leo_XIV", "section": "3"})
        self.assertIn("elected on May 8, 2025", out)
        self.assertNotIn("Chicago", out)
        self.assertEqual(sum("rest_v1" in u for u in self.asked), 1)

    def test_summary_puts_the_text_before_the_infobox(self):
        box = WikiToolbox(fetch=lambda url: INFOBOX_PAGE, cache=self.tmp.name, max_chars=800)
        out = box.run("wiki_read", {"title": "Prime Minister"})
        self.assertIn("The current prime minister is Andy Burnham", out)
        self.assertLess(out.index("Andy Burnham"), out.index("Field 0"))

    def test_unknown_title_says_what_to_do(self):
        self.assertIn("Use wiki_search", self.box.run("wiki_read", {"title": "Pope Nobody"}))

    def test_agent_uses_the_wikipedia_prompt(self):
        sent = []

        def chat(messages, tools):
            sent.append(messages)
            return {"role": "assistant", "content": "Leo XIV"}

        agent.ask("Who is the pope?", chat, self.box, today="2026-12-20")
        self.assertIn("search Wikipedia", sent[0][0]["content"])
        self.assertIn("Today is 2026-12-20.", sent[0][0]["content"])

    def test_closed_book_also_knows_the_date(self):
        sent = []

        def chat(messages, tools):
            sent.append(messages)
            return {"role": "assistant", "content": "x"}

        agent.ask("Who is the pope?", chat, None, today="2026-12-20")
        self.assertIn("Today is 2026-12-20.", sent[0][0]["content"])


class OfflineTest(unittest.TestCase):
    def test_no_internet_is_told_to_the_model_not_a_crash(self):
        def offline(url):
            raise urllib.error.URLError("no network")
        with tempfile.TemporaryDirectory() as cache:
            result = WikiToolbox(fetch=offline, cache=cache).run("wiki_search", {"words": "pope"})
        self.assertIn("Cannot reach Wikipedia", result)


if __name__ == "__main__":
    unittest.main()

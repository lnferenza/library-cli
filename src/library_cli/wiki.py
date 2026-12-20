"""Tools that search and read Wikipedia online, built like the library tools for small models."""
import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import REPO_URL, __version__
from .books import Book, _read_html, cache_dir
from .tools import ToolError, _number, _schema, _section_id, calc

API = "https://en.wikipedia.org/w/api.php"
PAGE = "https://en.wikipedia.org/api/rest_v1/page/html/"
AGENT = f"library-cli/{__version__} (+{REPO_URL})"

PROMPT = """You answer questions. You can also search Wikipedia and read its articles.

Your own knowledge stops at the date you were trained, and the world has changed since.
You decide: if the answer cannot have changed since then and you are sure, answer directly.
Otherwise search Wikipedia, then read the right article or section.
For the current, latest or most recent thing, put this year in your search words,
and do not search for the answer you remember: it may be out of date.
When Wikipedia says something different from what you remember, Wikipedia is right.
Before the answer, quote the sentence from Wikipedia that gives it.
Use calc for every calculation.
End with the answer. If you used Wikipedia, give the source as: article title, section.
Never name an article as a source unless you read it with a tool here."""


def http_get(url):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


class WikiToolbox:
    def __init__(self, fetch=http_get, cache=None, max_chars=2500):
        self.fetch = fetch
        self.cache = Path(cache) if cache else cache_dir() / "wiki"
        self.max_chars = max_chars
        self.articles = {}

    def prompt(self):
        return PROMPT

    def schemas(self):
        return [
            _schema("wiki_search", "Search Wikipedia. Start here.", ["words"],
                    words=("string", "2-4 keywords, not a sentence")),
            _schema("wiki_read", "Read a Wikipedia article: its summary and sections, or one section.", ["title"],
                    title=("string", "article title, as wiki_search gave it"),
                    section=("string", "optional section number, like 3 or 3.1"),
                    part=("integer", "part of a long section, starting at 1")),
            _schema("calc", "Calculator. Use it for every calculation.", ["expression"],
                    expression=("string", "like (6 * 40) + 1500")),
        ]

    def run(self, name, args):
        tools = {"wiki_search": self.search, "wiki_read": self.read,
                 "calc": lambda a: calc(a.get("expression", ""))}
        if name not in tools:
            return f"No tool called {name}. Tools: {', '.join(tools)}."
        try:
            return tools[name](args or {})
        except ToolError as error:
            return str(error)
        except OSError as error:  # no internet, timeout, Wikipedia down
            reason = getattr(error, "reason", error)
            return f"Cannot reach Wikipedia ({reason}). Tell the user to check the internet connection."

    def search(self, args):
        words = " ".join(str(args.get("words", "")).split())
        if not words:
            raise ToolError("Missing words. Give 2-4 keywords.")
        query = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": words,
                                        "srlimit": 5, "format": "json"})
        hits = json.loads(self.fetch(f"{API}?{query}"))["query"]["search"]
        if not hits:
            return f"Nothing found for: {words}. Try other words."
        lines = []
        for hit in hits:
            snippet = html.unescape(re.sub(r"<[^>]+>", "", hit.get("snippet", "")))
            lines.append(f"- {hit['title']}: ...{' '.join(snippet.split())}...")
        return "\n".join(lines) + "\nNext: wiki_read with one of these titles."

    def _article(self, title):
        title = " ".join(str(title).replace("_", " ").split())
        if not title:
            raise ToolError("Missing title. Use a title from wiki_search.")
        if title not in self.articles:
            html = self.fetch(PAGE + urllib.parse.quote(title.replace(" ", "_"), safe=""))
            if html is None:
                raise ToolError(f'No article called "{title}". Use wiki_search to find the exact title.')
            self.cache.mkdir(parents=True, exist_ok=True)
            path = self.cache / (re.sub(r"[^\w.-]+", "_", title)[:120] + ".html")
            path.write_text(html, encoding="utf-8")
            self.articles[title] = Book(1, path, *_read_html(path))
            self.articles[title].title = title
        return self.articles[title]

    def read(self, args):
        article = self._article(args.get("title", ""))
        if not args.get("section"):
            summary = article.text(article.sections[0]).split("\n") if article.sections else []
            # sentences first, then the short facts of the infobox
            prose = [line for line in summary if len(line) >= 80]
            facts = [line for line in summary if len(line) < 80]
            text = "\n".join(prose + facts)[:self.max_chars]
            listing = [f"{'  ' * s.level}{s.id} {s.title}" for s in article.sections[1:] if s.level == 0]
            return (f"{article.title} — summary\n{text}\n\nSections:\n" + "\n".join(listing)
                    + "\nNext: wiki_read with the same title and a section number.")
        section = article.section(_section_id(args["section"]))
        if section is None:
            raise ToolError(f'"{article.title}" has no section {args["section"]}. '
                            "Call wiki_read with only the title to see the sections.")
        text = article.text(section)
        parts = [text[i:i + self.max_chars] for i in range(0, len(text), self.max_chars)] or [""]
        part = _number(args, "part") if args.get("part") else 1
        if not 1 <= part <= len(parts):
            raise ToolError(f"This section has parts 1 to {len(parts)}.")
        where = f"{article.title}, section {section.id} {section.title}"
        if len(parts) > 1:
            where += f", part {part} of {len(parts)}"
        more = f"\n[more: same call with part={part + 1}]" if part < len(parts) else ""
        return f"{where}\n{parts[part - 1]}{more}"

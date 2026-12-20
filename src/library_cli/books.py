"""Load a folder of PDFs, EPUBs and saved web pages as numbered books made of numbered sections."""
import hashlib
import json
import os
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

PAGES_PER_CHUNK = 10  # used when a PDF has no bookmarks
PAGE_CHARS = 2500  # an EPUB has no pages: its text is cut into pages this long
CACHE_VERSION = 3  # raise it when the way text is extracted changes


def cache_dir():
    """Where extracted text is kept: LIBRARY_CLI_CACHE, else the user's cache folder."""
    if os.environ.get("LIBRARY_CLI_CACHE"):
        return Path(os.environ["LIBRARY_CLI_CACHE"])
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "library-cli"


@dataclass
class Section:
    id: str          # "4.2"
    title: str
    level: int       # 0 = chapter
    start: int       # first PDF page, 1-based
    end: int = 0     # last PDF page, inclusive
    stop_at: str = ""  # heading that ends this section on its last page


def _heading_line(lines, title):
    """Index of the line that is this heading ("Moment" or "1.2 Moment"), else None."""
    want = " ".join(title.lower().split())
    for i, line in enumerate(lines):
        have = " ".join(line.lower().split())
        if have == want or (have.endswith(" " + want) and len(have) <= len(want) + 12):
            return i
    return None


class Book:
    def __init__(self, number, path, pages, outline):
        self.number = number
        self.path = path
        self.title = " ".join(path.stem.replace("_", " ").replace("-", " ").split())
        self.pages = pages
        self.sections = self._sections(outline)

    def _sections(self, outline):
        counters, sections = [], []
        for title, page, level in sorted(outline, key=lambda item: item[1]):
            level = min(level, len(counters))
            counters = counters[:level + 1]
            if len(counters) == level:
                counters.append(0)
            counters[level] += 1
            sections.append(Section(".".join(map(str, counters)), title, level, page))

        if not sections:
            for n, start in enumerate(range(1, len(self.pages) + 1, PAGES_PER_CHUNK), 1):
                first = next((l.strip() for l in self.pages[start - 1].split("\n") if l.strip()), "Pages")
                sections.append(Section(str(n), first[:60], 0, start,
                                        min(start + PAGES_PER_CHUNK - 1, len(self.pages))))
            return sections

        for i, section in enumerate(sections):
            after = next((s for s in sections[i + 1:] if s.level <= section.level), None)
            if after is None:
                section.end = len(self.pages)
            elif _heading_line(self.pages[after.start - 1].split("\n"), after.title) is not None:
                section.end, section.stop_at = after.start, after.title
            else:
                section.end = max(section.start, after.start - 1)
        return sections

    def section(self, section_id):
        return next((s for s in self.sections if s.id == section_id), None)

    def section_of_page(self, page):
        return next((s for s in reversed(self.sections) if s.start <= page), None)

    def text(self, section):
        pages = [self.pages[n - 1].split("\n") for n in range(section.start, section.end + 1)]
        if section.stop_at:
            cut = _heading_line(pages[-1], section.stop_at)
            pages[-1] = pages[-1][:cut]
        begin = _heading_line(pages[0], section.title)
        if begin is not None:
            pages[0] = pages[0][begin:]
        return "\n".join(line for page in pages for line in page).strip()


def _flatten(reader, items, level=0):
    for item in items:
        if isinstance(item, list):
            yield from _flatten(reader, item, level + 1)
        else:
            number = reader.get_destination_page_number(item)
            if number is not None and number >= 0:
                yield [" ".join(str(item.title).split()), number + 1, level]


class _HtmlText(HTMLParser):
    """Text of one HTML file as lines (one per paragraph or heading), and the line each id is on."""
    BLOCKS = {"p", "div", "br", "li", "tr", "td", "th", "pre", "blockquote", "table", "hr",
              "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self.ids, self.buffer, self.hidden = [], {}, [], 0
        self.headings, self._heading = [], None  # (text, line, tag level)

    def flush(self):
        line = " ".join("".join(self.buffer).split())
        if line:
            self.lines.append(line)
        self.buffer = []

    def handle_starttag(self, tag, attrs):
        if tag in ("head", "style", "script"):
            self.hidden += 1
        if tag in self.BLOCKS:
            self.flush()
        if tag in ("h1", "h2", "h3", "h4"):
            self._heading = (int(tag[1]), len(self.lines))
        for name, value in attrs:
            if name == "id" and value:
                self.ids.setdefault(value, len(self.lines))

    def handle_endtag(self, tag):
        if tag in ("head", "style", "script"):
            self.hidden = max(0, self.hidden - 1)
        if tag in self.BLOCKS:
            self.flush()
        if tag in ("h1", "h2", "h3", "h4") and self._heading:
            level, line = self._heading
            if len(self.lines) > line:
                self.headings.append((self.lines[line], line, level))
            self._heading = None

    def handle_data(self, data):
        if not self.hidden:
            self.buffer.append(data)


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _split_long(line):
    """A paragraph longer than a page is cut between sentences."""
    if len(line) <= PAGE_CHARS:
        return [line]
    pieces, current = [], ""
    for sentence in re.split(r"(?<=[.;!?])\s+", line):
        if current and len(current) + len(sentence) > PAGE_CHARS:
            pieces.append(current)
            current = ""
        current = f"{current} {sentence}".strip()
    return pieces + [current] if current else pieces


def _read_epub(path):
    """Pages and outline of an EPUB: the spine's text, a new page at every chapter of the table of contents."""
    with zipfile.ZipFile(path) as z:
        container = ET.fromstring(z.read("META-INF/container.xml"))
        opf_path = next(e.get("full-path") for e in container.iter() if _local(e.tag) == "rootfile")
        root = posixpath.dirname(opf_path)
        opf = ET.fromstring(z.read(opf_path))
        items = {e.get("id"): e for e in opf.iter() if _local(e.tag) == "item"}
        spine = [items[e.get("idref")].get("href") for e in opf.iter()
                 if _local(e.tag) == "itemref" and e.get("idref") in items]
        ncx = next((e.get("href") for e in items.values()
                    if e.get("media-type") == "application/x-dtbncx+xml"), None)

        lines, anchors = [], {}
        for href in spine:
            reader = _HtmlText()
            reader.feed(z.read(posixpath.join(root, href)).decode("utf-8", "replace"))
            reader.close()
            reader.flush()
            name = posixpath.basename(href)
            anchors[(name, "")] = len(lines)
            for key, line in reader.ids.items():
                anchors[(name, key)] = len(lines) + line
            lines += reader.lines

        toc = []  # (title, first line, level)

        def walk(node, level):
            for point in node:
                if _local(point.tag) != "navPoint":
                    continue
                own = [c for c in point if _local(c.tag) in ("navLabel", "content")]
                label = " ".join("".join(t.text or "" for c in own for t in c.iter() if _local(t.tag) == "text").split())
                src = next((c.get("src") for c in own if _local(c.tag) == "content"), "")
                name, _, key = src.partition("#")
                line = anchors.get((posixpath.basename(name), key))
                if line is not None and re.search(r"[A-Za-z]", label):
                    toc.append((label, line, level))
                walk(point, level + 1)

        if ncx:
            nav = next((e for e in ET.fromstring(z.read(posixpath.join(root, ncx))).iter()
                        if _local(e.tag) == "navMap"), None)
            if nav is not None:
                walk(nav, 0)

    return _paginate(lines, toc)


def _paginate(lines, toc):
    """Cut lines into pages of about PAGE_CHARS, a new page at every entry of the table of contents."""
    breaks = {line for _, line, _ in toc}
    pages, page_of_line, current = [], {}, []
    for number, line in enumerate(lines):
        if current and (number in breaks or sum(map(len, current)) + len(line) > PAGE_CHARS):
            pages.append("\n".join(current))
            current = []
        page_of_line[number] = len(pages) + 1
        for piece in _split_long(line):
            if current and sum(map(len, current)) + len(piece) > PAGE_CHARS:
                pages.append("\n".join(current))
                current = []
            current.append(piece)
    if current:
        pages.append("\n".join(current))
    outline = [[title, page_of_line.get(line, len(pages)), level] for title, line, level in toc]
    return pages, outline


CITATION = re.compile(r"\[(\d+|[a-z]{1,2}|update|citation needed|note \d+)\]")


BACK_MATTER = {"references", "notes", "sources", "citations", "external links", "further reading",
               "see also", "bibliography", "explanatory notes", "footnotes"}


def _read_html(path):
    """A saved web page: its headings are the sections, citation marks like [12] are left out."""
    reader = _HtmlText()
    reader.feed(path.read_text(encoding="utf-8", errors="replace"))
    reader.close()
    reader.flush()
    lines = [" ".join(CITATION.sub("", line).split()) for line in reader.lines]
    headings = [(CITATION.sub("", text).strip(), line, level) for text, line, level in reader.headings]
    # the reference lists at the end only add noise to the search
    cut = next((line for text, line, level in headings if text.lower() in BACK_MATTER), len(lines))
    lines, headings = lines[:cut], [h for h in headings if h[1] < cut]
    top = min((level for _, _, level in headings if level > 1), default=2)
    toc = [(text, line, level - top) for text, line, level in headings if level >= top]
    if lines and (not toc or toc[0][1] > 0):
        toc.insert(0, ("Summary", 0, 0))  # the opening paragraphs, before the first heading
    return _paginate(lines, toc)


def _extract(path, on_read=None):
    """Read a book once and keep its text in the cache folder: big books are slow to read."""
    stat = path.stat()
    stamp = [stat.st_size, int(stat.st_mtime), CACHE_VERSION]
    key = hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:12]
    cache = cache_dir() / "books" / f"{key}-{path.name}.json"
    if cache.exists():
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data["stamp"] == stamp:
            return data["pages"], data["outline"]
    if on_read:
        on_read(path)
    if path.suffix.lower() == ".epub":
        pages, outline = _read_epub(path)
    elif path.suffix.lower() in (".html", ".htm"):
        pages, outline = _read_html(path)
    else:
        reader = PdfReader(path)
        pages = [page.extract_text() or "" for page in reader.pages]
        outline = list(_flatten(reader, reader.outline))
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"stamp": stamp, "pages": pages, "outline": outline}), encoding="utf-8")
    return pages, outline


class Library:
    def __init__(self, folder, on_read=None):
        """on_read(path) is called before a book is read for the first time (it can be slow)."""
        paths = sorted((p for p in Path(folder).iterdir()
                        if p.is_file() and p.suffix.lower() in (".pdf", ".epub", ".html", ".htm")),
                       key=lambda p: p.name.lower())
        self.books = [Book(n, p, *_extract(p, on_read)) for n, p in enumerate(paths, 1)]

    def book(self, number):
        return self.books[number - 1] if 1 <= number <= len(self.books) else None

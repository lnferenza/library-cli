"""The tools. The CLI and the model call the same code and get the same text.

Built for small models: few tools, short outputs, forgiving arguments, and every
error says what to do next.
"""
import ast
import math
import operator
import re

STOPWORDS = {"a", "an", "and", "are", "be", "by", "do", "does", "for", "from", "how", "i", "in", "is",
             "it", "of", "on", "or", "the", "to", "what", "when", "which", "with"}

_OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
              ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
              ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCTIONS = {name: getattr(math, name) for name in
              ("sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "radians", "degrees",
               "log", "log10", "exp", "floor", "ceil", "hypot")}
_FUNCTIONS.update(abs=abs, round=round, min=min, max=max)


def _evaluate(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.Name) and node.id in ("pi", "e"):
        return getattr(math, node.id)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_evaluate(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 1e12):
            raise ValueError("number too large")
        return _OPERATORS[type(node.op)](left, right)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in _FUNCTIONS and not node.keywords):
        return _FUNCTIONS[node.func.id](*[_evaluate(a) for a in node.args])
    raise ValueError("only numbers, + - * / ^ and math functions")


def calc(expression):
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", str(expression)).replace("^", "**")
    try:
        value = _evaluate(ast.parse(text.strip(), mode="eval").body)
        value = round(float(value), 6)
    except Exception as error:
        return f"Cannot compute: {error}. Example: (6 * 40) + 1500"
    return str(int(value)) if value.is_integer() else str(value)


class ToolError(Exception):
    pass


def _number(args, key):
    found = re.search(r"\d+", str(args.get(key, "")))
    if not found:
        raise ToolError(f"Missing {key}. It is a number, for example {key}=1.")
    return int(found.group())


def _section_id(value):
    found = re.search(r"\d+(\.\d+)*", str(value))
    return found.group() if found else ""


def _schema(name, description, required, **properties):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "required": required,
                       "properties": {k: {"type": t, "description": d} for k, (t, d) in properties.items()}}}}


def _snippet(flat, low, words, weight, width=260):
    """The stretch of the page with the most (and rarest) of the searched words."""
    best, best_at = -1, 0
    for w in words:
        for m in re.finditer(re.escape(w), low):
            window = low[max(0, m.start() - width // 2): m.start() + width // 2]
            score = sum(weight[x] for x in words if x in window)
            if score > best:
                best, best_at = score, m.start()
    begin = max(0, best_at - width // 2)
    return flat[begin:begin + width]


class Toolbox:
    def __init__(self, library, with_calc=True, max_chars=2500, max_lines=60):
        self.library = library
        self.with_calc = with_calc
        self.max_chars = max_chars
        self.max_lines = max_lines

    def schemas(self):
        book = ("integer", "book number")
        tools = [
            _schema("search", "Find words in all books. Start here.", ["words"],
                    words=("string", "2-3 keywords, not a sentence")),
            _schema("contents", "Table of contents of one book.", ["book"],
                    book=book, section=("string", "optional chapter to expand, like 4")),
            _schema("read", "Read one section (or one page) of a book.", ["book"],
                    book=book, section=("string", "section number, like 4.2"),
                    page=("integer", "page number, instead of section"),
                    part=("integer", "part of a long section, starting at 1")),
        ]
        if self.with_calc:
            tools.append(_schema("calc", "Calculator. Use it for every calculation.", ["expression"],
                                 expression=("string", "like (6 * 40) + 1500 or sin(radians(30))")))
        return tools

    def run(self, name, args):
        tools = {"books": self.books, "contents": self.contents, "read": self.read,
                 "search": self.search}
        if self.with_calc:
            tools["calc"] = lambda a: calc(a.get("expression", ""))
        if name not in tools:
            return f"No tool called {name}. Tools: {', '.join(tools)}."
        try:
            return tools[name](args or {})
        except ToolError as error:
            return str(error)

    def _book(self, args):
        book = self.library.book(_number(args, "book"))
        if book is None:
            raise ToolError(f"No such book. Books are numbered 1 to {len(self.library.books)}.")
        return book

    def _find_section(self, book, value):
        section = book.section(_section_id(value))
        if section is None:
            raise ToolError(f"Book {book.number} has no section {value}. "
                            f"Call contents with book={book.number} to see the numbers.")
        return section

    def books(self, args):
        if not self.library.books:
            return "The library is empty."
        return "\n".join(f"{b.number}. {b.title} ({len(b.pages)} pages)" for b in self.library.books)

    def _chapter_note(self, book, value):
        """Section N is often not chapter N (Contents and Preface come first): say where chapter N is."""
        number = str(value).strip().lower().removeprefix("chapter").strip()
        if not number.isdigit():
            return ""
        asked = next((s for s in book.sections if s.id == number), None)
        chapter = next((s for s in book.sections if s.level == 0
                        and re.match(rf"(chapter\s+)?{number}\b", s.title, re.I)), None)
        if not chapter or chapter is asked:
            return ""
        title = f'"{asked.title}"' if asked else "missing"
        return (f'Careful: section {number} is {title}, not chapter {number}. '
                f'Chapter {number} is section {chapter.id}: {chapter.title}.\n')

    def contents(self, args):
        book = self._book(args)
        shown, footer = book.sections, ""
        if args.get("section"):
            top = self._find_section(book, args["section"])
            shown = [s for s in book.sections if s.id == top.id or s.id.startswith(top.id + ".")]
        elif len(shown) > self.max_lines:
            shown = [s for s in shown if s.level == 0]
            footer = f"\nTo open a chapter: contents book={book.number} section=N"
        lines = [f"{'  ' * s.level}{s.id} {s.title} (p{s.start})" for s in shown]
        note = self._chapter_note(book, args["section"]) if args.get("section") else ""
        return note + f"{book.title}\n" + "\n".join(lines) + footer

    def read(self, args):
        book = self._book(args)
        section = None
        if args.get("page"):
            page = _number(args, "page")
            if not 1 <= page <= len(book.pages):
                raise ToolError(f"Book {book.number} has pages 1 to {len(book.pages)}.")
            text = book.pages[page - 1].strip()
            where = f"book {book.number}, page {page}"
        elif args.get("section"):
            section = self._find_section(book, args["section"])
            text = book.text(section)
            where = (f"book {book.number}, section {section.id} {section.title}, "
                     f"pages {section.start}-{section.end}")
            where = self._chapter_note(book, args["section"]) + where
        else:
            raise ToolError("Missing section. Give section=4.2 or page=12.")
        if not text:
            return f"{where}\n(no readable text here, it may be a picture)"

        parts = [text[i:i + self.max_chars] for i in range(0, len(text), self.max_chars)]
        part = _number(args, "part") if args.get("part") else 1
        if not 1 <= part <= len(parts):
            raise ToolError(f"This has parts 1 to {len(parts)}.")
        if len(parts) > 1:
            where += f", part {part} of {len(parts)}"
        more = f"\n[more: same call with part={part + 1}]" if part < len(parts) else ""
        if not more and section and "." in section.id:
            parent = section.id.rsplit(".", 1)[0]
            others = [f"{s.id} {s.title}" for s in book.sections if s.level == section.level
                      and s.id != section.id and s.id.rsplit(".", 1)[0] == parent]
            if others:
                more = f"\n[Same chapter: {', '.join(others)}]"
        return f"{where}\n{parts[part - 1]}{more}"

    def _flat_pages(self):
        """Every page as one lowercase line, kept after the first search."""
        if not hasattr(self, "_flat"):
            self._flat = [(book, number, " ".join(page.split()))
                          for book in self.library.books for number, page in enumerate(book.pages, 1)]
            self._low = [flat.lower() for _, _, flat in self._flat]
        return self._flat, self._low

    def search(self, args):
        words = re.findall(r"[a-z0-9]+", str(args.get("words", "")).lower())
        words = list(dict.fromkeys(w for w in words if w not in STOPWORDS)) or words
        if not words:
            raise ToolError("Missing words. Give 2-3 keywords.")
        flat_pages, low_pages = self._flat_pages()
        found_on = {w: [i for i, low in enumerate(low_pages) if w in low] for w in words}
        # a word on few pages counts more than one on every page
        weight = {w: math.log((len(low_pages) + 1) / (len(pages) + 0.5)) for w, pages in found_on.items()}
        scores = {}
        for w, pages in found_on.items():
            for i in pages:
                scores[i] = scores.get(i, 0) + weight[w] + 0.1 * math.log(1 + low_pages[i].count(w))
        if not scores:
            return f"Nothing found for: {' '.join(words)}. Try one simpler word, or open contents."
        ranked = sorted(scores, key=lambda i: (-scores[i], i))[:5]
        complete = any(all(w in low_pages[i] for w in words) for i in ranked[:1])
        lines = [] if complete else ["No page has all the words. Closest pages:"]
        for i in ranked:
            book, number, flat = flat_pages[i]
            snippet = _snippet(flat, low_pages[i], [w for w in words if w in low_pages[i]], weight)
            section = book.section_of_page(number)
            label = f"section {section.id}, " if section else ""
            lines.append(f"- book {book.number} ({book.title}), {label}page {number}: ...{snippet}...")
        return "\n".join(lines)

"""Build tiny real PDFs for the tests (no extra libraries beyond pypdf)."""
import io

from pypdf import PdfReader, PdfWriter


def _escape(text):
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(path, pages, outline=()):
    """pages: list of strings (one line per "\\n"). outline: (title, page_no, parent_title|None)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        ops = ["BT /F1 12 Tf 72 720 Td 14 TL"]
        ops += [f"({_escape(line)}) Tj T*" for line in text.split("\n")]
        stream = "\n".join(ops + ["ET"])
        page_id = len(objs) + 1
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {page_id + 1} 0 R >>")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        kids.append(f"{page_id} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"

    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()

    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(out)))
    refs = {}
    for title, page_no, parent in outline:
        refs[title] = writer.add_outline_item(title=title, page_number=page_no - 1, parent=refs.get(parent))
    with open(path, "wb") as f:
        writer.write(f)

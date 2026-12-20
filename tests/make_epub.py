"""Build a tiny EPUB like the ones Project Gutenberg makes, for the tests."""
import zipfile

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""


def make_epub(path, files, toc):
    """files: list of (name, html body). toc: list of (label, "name#id", depth) in reading order."""
    manifest = "".join(f'<item id="f{i}" href="{name}" media-type="application/xhtml+xml"/>'
                       for i, (name, _) in enumerate(files))
    spine = "".join(f'<itemref idref="f{i}"/>' for i in range(len(files)))
    opf = (f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
           f'<manifest>{manifest}<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest>'
           f'<spine toc="ncx">{spine}</spine></package>')
    ncx, depth = "", 0
    for i, (label, src, level) in enumerate(toc):
        while depth > level:
            ncx, depth = ncx + "</navPoint>", depth - 1
        if i and depth == level:
            ncx += "</navPoint>"
        ncx += f'<navPoint id="n{i}"><navLabel><text>{label}</text></navLabel><content src="{src}"/>'
        depth = level
    ncx += "</navPoint>" * (depth + 1) if toc else ""
    ncx = f'<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>{ncx}</navMap></ncx>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/toc.ncx", ncx)
        for name, body in files:
            z.writestr(f"OEBPS/{name}", f"<html><head><style>p{{}}</style></head><body>{body}</body></html>")

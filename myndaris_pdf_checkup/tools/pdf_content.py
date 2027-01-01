"""What is inside a PDF: enough to know if it was printed with its styles, images and fonts."""
import io
import logging
import re
from typing import NamedTuple

from odoo.tools.pdf import PdfFileReader

_logger = logging.getLogger(__name__)

STYLE_BUNDLE = 'web.report_assets_common'
MARKER_CLASS = 'o_myndaris_pdf_marker'
# A tiny link that the style sheet of the documents hides. It only reaches the PDF if the styles were not loaded.
# Its name only has letters: the other characters change when Odoo saves the PDF again to split it, join it or attach files.
MARKER_NAME = 'pdfprintedwithoutstyles'
MARKER_URL = f'https://{MARKER_NAME}.invalid/'
MARKER = (
    f'<a class="{MARKER_CLASS}" href="{MARKER_URL}" '
    'style="position: absolute; top: 0; left: 0; font-size: 4px; color: white; text-decoration: none;">.</a>'
)
MAX_PAGES = 30
POINTS_PER_MM = 72 / 25.4


class PdfContent(NamedTuple):
    pages: int
    size: int  # bytes
    width: int  # millimeters
    height: int
    text_length: int | None  # None if the text cannot be read
    fonts: frozenset
    images: frozenset  # (width, height) in pixels
    without_styles: bool

    @property
    def is_blank(self):
        return not self.pages or (self.text_length == 0 and not self.images)


def add_marker(html):
    """Add the mark to the HTML of a document, if it uses the style sheet that hides it."""
    html = str(html)
    if STYLE_BUNDLE not in html or MARKER_CLASS in html:
        return html
    before, end, after = html.rpartition('</body>')
    return f'{before}{MARKER}{end}{after}' if end else html


def is_without_styles(content):
    return MARKER_NAME.encode() in content


def read_pdf(content):
    pages = PdfFileReader(io.BytesIO(content), strict=False).pages
    fonts, images = set(), set()
    text_length = 0
    width = height = 0
    for index, page in enumerate(pages):
        if index == MAX_PAGES:
            break
        if not index and '/MediaBox' in page:
            left, bottom, right, top = (float(value) for value in page['/MediaBox'])
            width, height = round((right - left) / POINTS_PER_MM), round((top - bottom) / POINTS_PER_MM)
        _read_resources(page, fonts, images)
        if text_length is not None:
            text_length = _add_text_length(page, text_length)
    return PdfContent(
        pages=len(pages),
        size=len(content),
        width=width,
        height=height,
        text_length=text_length,
        fonts=frozenset(fonts),
        images=frozenset(images),
        without_styles=is_without_styles(content),
    )


def _read_resources(page, fonts, images):
    resources = page['/Resources'] if '/Resources' in page else {}
    if '/Font' in resources:
        for name in resources['/Font']:
            font = resources['/Font'][name]
            if '/BaseFont' in font:
                # The first six letters are added when only a part of the font is saved: ABCDEF+Lato-Regular
                fonts.add(re.sub(r'^/?([A-Z]{6}\+)?', '', str(font['/BaseFont'])))
    if '/XObject' in resources:
        for name in resources['/XObject']:
            image = resources['/XObject'][name]
            if '/Width' in image and '/Height' in image:
                images.add((int(image['/Width']), int(image['/Height'])))


def _add_text_length(page, length):
    try:
        text = page.extract_text() if hasattr(page, 'extract_text') else page.extractText()
    except Exception:  # noqa: BLE001 - each library fails in its own way with unusual fonts
        _logger.info("The text of a PDF could not be read", exc_info=True)
        return None
    return length + len(''.join(text.split()))

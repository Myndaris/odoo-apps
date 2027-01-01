"""Size and side of the logo on the printed documents.

The functions receive a company or the document layout wizard: both have the same fields, and the
wizard shows the result in its preview before anything is saved. The measures are CSS pixels, except
those that the user sees, which are millimeters on paper.
"""
import math
import re
from typing import NamedTuple

from lxml import etree
from markupsafe import Markup, escape

from odoo.tools import html2plaintext
from odoo.tools.image import binary_to_image

# Largest logo in Odoo's style sheet, by CSS class: height and width
TINY = (48, 144)  # o_company_logo_xs
NORMAL = (96, 192)  # o_company_logo
MEDIUM = (112, 224)  # o_company_logo_mid
BIG = (128, 256)  # o_company_logo_big

PRESETS = {'small': 0.7, 'large': 1.3, 'xlarge': 1.6}
# Pixels of each unit in the measures of an SVG image
UNITS = {'': 1, 'px': 1, 'pt': 4 / 3, 'pc': 16, 'mm': 96 / 25.4, 'cm': 96 / 2.54, 'in': 96}
PAGE_WIDTH = 210  # in millimeters
PAGE_PADDING = 42  # $o-default-report-margins
GAP = 26  # between the logo and the texts beside it
HTML_HEADER = 238  # height of the header in the HTML version of the documents
LINE_HEIGHT = 24
LINE_LENGTH = 90  # letters of the tagline in the whole width


class Layout(NamedTuple):
    """What a document layout does with the logo."""
    limits: tuple = BIG
    share: float = 1 / 2  # part of the width that belongs to the logo
    widest: float = 3 / 5  # part of the width that a wide logo can take
    above: bool = False  # the company details are under the logo instead of beside it
    tagline: bool = False  # the tagline is under the logo
    bottom: int = 0  # part of the header that has to stay free under the logo
    row: str = ''  # element that has the logo and the texts beside it
    logo_cell: str = ':first-child'  # place of the logo in that element
    has_sides: bool = True  # the logo can go to the other side


LAYOUTS = {
    'web.external_layout_standard': Layout(share=3 / 5, row='table'),
    'web.external_layout_wave': Layout(NORMAL, tagline=True, row='.d-flex'),
    # The logo and the company details stay over the bubble, on the right
    'web.external_layout_bubble': Layout(TINY, widest=1 / 2, above=True, has_sides=False),
    'web.external_layout_folder': Layout(tagline=True, bottom=57, row='.d-flex'),
    # The logo is in the middle, between the company and the customer
    'web.external_layout_center': Layout(
        MEDIUM, share=1 / 3, widest=0.42, tagline=True, bottom=21,
        row='.o_layout_center_header > table', logo_cell=':nth-child(2)', has_sides=False),
    'web.external_layout_compact': Layout(
        MEDIUM, share=1 / 3, widest=0.42, tagline=True, bottom=12,
        row='table', logo_cell=':nth-child(2)', has_sides=False),
    'web.external_layout_dual': Layout(share=3 / 5, bottom=12, row='table'),
    'web.external_layout_lines': Layout(share=3 / 5, row='table', logo_cell=':last-child'),
}


class Picture(NamedTuple):
    """Measures of the image of the logo."""
    ratio: float  # width divided by height
    height: float  # its own height in pixels, or infinite if it does not have one
    is_drawing: bool  # an SVG image, that is sharp at any size


class Logo(NamedTuple):
    """Size of the logo, in pixels."""
    width: float
    height: float
    growth: float  # how much taller it is than with Odoo's own size
    is_widest: bool  # there is no room for a wider one
    quality: float  # pixels of the image for each pixel of its place, or 0 if it is a drawing
    is_exact: bool  # if not, the proportions are unknown and these are the maximum measures


def get_pixel_size(paperformat):
    """Return the millimeters that a pixel measures on paper. It depends on the resolution of the PDF."""
    pixel = 25.4 / (paperformat.dpi or 90)
    return pixel if paperformat.disable_shrinking else pixel / 1.25


def get_layout(record):
    """Return the layout of the documents, or None if it does not use Odoo's styles for the logo."""
    view = record.external_report_layout_id.sudo()
    layout = LAYOUTS.get(view.key or 'web.external_layout_standard')
    if not layout:
        return Layout(widest=1 / 2, has_sides=False) if 'o_company_logo' in (view.arch or '') else None
    return layout


def count_tagline_lines(record, layout):
    text = html2plaintext(record.report_header or '').strip()
    return sum(math.ceil(len(line) / LINE_LENGTH / layout.share) for line in text.splitlines())


def get_content_width(record):
    page_width = record.paperformat_id.print_page_width or PAGE_WIDTH
    return page_width / get_pixel_size(record.paperformat_id) - 2 * PAGE_PADDING


def read_picture(record):
    """Return the measures of the image, or None if it does not tell its proportions."""
    try:
        width, height = binary_to_image(record.logo.content).size
    except Exception:  # noqa: BLE001 - Pillow raises many different errors with what it cannot read
        return measure_drawing(parse_drawing(record.logo.content))
    return Picture(width / height, height, False)


def parse_drawing(data):
    """Return the main element of an SVG image, or None if the file is not valid."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    try:
        return etree.fromstring(data, parser)
    except (etree.XMLSyntaxError, ValueError):
        return None


def get_view_box(root):
    """Return the width and height of the content of an SVG image, or None if it does not have them."""
    box = [get_pixels(number) for number in re.split(r'[\s,]+', root.get('viewBox', '').strip())]
    return box[2:] if len(box) == 4 and box[2] and box[3] else None


def measure_drawing(root):
    """Return the measures of an SVG image, or None if it does not tell its proportions."""
    if root is None:
        return None
    width, height = get_pixels(root.get('width')), get_pixels(root.get('height'))
    box_width, box_height = get_view_box(root) or (width, height)
    if not box_width or not box_height or not 1 / 100 < box_width / box_height < 100:
        return None
    ratio = box_width / box_height
    return Picture(ratio, height or width / ratio or math.inf, True)


def get_pixels(measure):
    """Convert a length of an SVG image to pixels. Return 0 if it is missing or relative."""
    match = re.fullmatch(r'\s*(\d*\.?\d+)\s*([a-z]*)\s*', measure or '', re.IGNORECASE)
    return float(match[1]) * UNITS.get(match[2].lower(), 0) if match else 0


def has_own_size(record):
    """Tell whether the logo has a size different from Odoo's.

    Letters sent by post need the address in an exact place: they keep the logo of Odoo.
    """
    size = record.myndaris_logo_size or 'normal'
    return size != 'normal' and not record.env.context.get('snailmail_layout')


def measure_logo(record):
    """Return the size of the logo with the settings of the record, or None if it cannot be changed."""
    layout = get_layout(record)
    if not layout or not record.logo:
        return None
    max_height, max_width = layout.limits
    picture = read_picture(record)
    ratio = picture.ratio if picture else max_width / max_height
    own_height = min(max_height, max_width / ratio, picture.height if picture else max_height)

    size = record.myndaris_logo_size
    if size == 'custom':
        pixel = get_pixel_size(record.paperformat_id)
        height, width = record.myndaris_logo_height / pixel, record.myndaris_logo_width / pixel
    else:
        scale = PRESETS.get(size, 1)
        height, width = (max_height if scale > 1 else own_height) * scale, max_width * scale
    room = max(get_content_width(record) * layout.widest - GAP, own_height * ratio)
    if not picture:
        return Logo(max(min(width, room), 1), height, height - own_height, False, 0, False)
    wanted = min(width, height * ratio)
    width = max(min(wanted, room), 1)
    height = width / ratio
    quality = 0 if picture.is_drawing else picture.height / height
    return Logo(width, height, height - own_height, wanted > room, quality, True)


def get_sized_drawing(record):
    """Return an SVG logo with its final measures written in the file, or None if it does not need them.

    Otherwise the PDF engine supposes that it measures 300 × 150 pixels, and deforms it.
    """
    logo = measure_logo(record) if has_own_size(record) else None
    if not logo or logo.quality or not logo.is_exact:
        return None
    root = parse_drawing(record.logo.content)
    if not get_view_box(root):
        return None
    root.set('width', f'{logo.width:.0f}')
    root.set('height', f'{logo.height:.0f}')
    return etree.tostring(root.getroottree())


def get_extra_space(record, paperformat):
    """Return how many millimeters the document starts lower, so that the logo does not cover it."""
    if not has_own_size(record):
        return 0
    layout, logo, pixel = get_layout(record), measure_logo(record), get_pixel_size(paperformat)
    if not logo or logo.growth <= 0:
        return 0
    if layout.above:
        return math.ceil(logo.growth * pixel)
    header = (PAGE_PADDING if paperformat.css_margins else 0) + logo.height + layout.bottom + 8
    if layout.tagline:
        header += count_tagline_lines(record, layout) * LINE_HEIGHT
    return max(0, math.ceil(header * pixel - paperformat.header_spacing))


def get_background_height(record, height):
    """Return the height of the drawing behind the header, that grows with the logo."""
    paperformat = record.paperformat_id
    return str(round(int(height) + get_extra_space(record, paperformat) / get_pixel_size(paperformat)))


def get_logo_css(record):
    """Return the style rules of the logo. They change nothing with the default settings."""
    logo = measure_logo(record)
    if not logo or record.env.context.get('snailmail_layout'):
        return Markup()
    layout = get_layout(record)
    header = f'.header.o_company_{escape(record.id)}_layout'
    row = f'{header} > {layout.row}'
    is_table = layout.row.endswith('table')
    cells = f'{row} > tbody > tr > td' if is_table else f'{row} > *'
    logo_cell = cells + layout.logo_cell
    rules = []

    if has_own_size(record):
        height = 'auto' if logo.quality else f'{logo.height:.0f}px'
        size = f'width: {logo.width:.0f}px; height: {height}; max-width: none; max-height: none;'
        if not logo.is_exact:
            size = f'max-width: {logo.width:.0f}px; max-height: {logo.height:.0f}px;'
        rules.append(f'{header} img[class*="o_company_logo"] {{{size}}}')
        share = (logo.width + GAP) / get_content_width(record)
        if layout.row and share > layout.share + 0.001:
            other_cells = 2 if layout.logo_cell == ':nth-child(2)' else 1
            rules += [
                f'{cells} {{width: {(1 - share) / other_cells:.1%} !important; margin-left: 0 !important;}}',
                f'{logo_cell} {{width: {share:.1%} !important; max-width: none !important;}}',
            ]
        if extra := get_extra_space(record, record.paperformat_id):
            height = HTML_HEADER + extra / get_pixel_size(record.paperformat_id)
            rules.append(f'.o_body_html {header} {{min-height: {height:.0f}px;}}')
        if 'center' in layout.row:
            rules.append(f'{header} > .o_layout_center_header {{max-height: none;}}')

    side = record.myndaris_logo_side
    if side not in ('left', 'right') or not layout.has_sides:
        return Markup('\n'.join(rules))
    logo_is_first = layout.logo_cell == ':first-child'
    direction = 'ltr' if logo_is_first == (side == 'left') else 'rtl'
    other_side = 'right' if side == 'left' else 'left'
    margin = 'padding' if is_table else 'margin'
    rules += [
        f'{row} {{direction: {direction}; -webkit-box-pack: justify; justify-content: space-between;}}',
        f'{cells} {{direction: ltr; text-align: {other_side} !important; '
        f'{margin}-{side}: {16 if is_table else 0}px !important; {margin}-{other_side}: 0 !important;}}',
        f'body[dir="rtl"] {cells} {{direction: rtl;}}',
        f'{logo_cell} {{text-align: {side} !important; {margin}-{side}: 0 !important;}}',
    ]
    return Markup('\n'.join(rules))

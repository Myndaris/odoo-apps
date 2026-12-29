"""Drawing of the harmonised label (EU GARAN label), without any dependency on the database.

The backgrounds in `static/label` are the colour files of the European Commission without their
editable fields. Only those fields are written here, with the same font, size, spacing and colour as
in the official files: the duration, the brand and the model identifier (Annex II to Commission
Implementing Regulation (EU) 2025/1960, elements VI, VII and VIII).

https://eur-lex.europa.eu/eli/reg_impl/2025/1960/oj
https://commission.europa.eu/publications/practical-guidelines-and-high-resolution-vector-files-eu-notice-and-label-product-guarantees_en
"""
import io

from PIL import Image, ImageDraw, ImageFont

from odoo.tools import file_path

MODULE_PATH = 'myndaris_legal_guarantee_notice/static'
TEXT_COLOR = '#231F20'

# Positions and sizes come from the official SVG files, in the units of their `viewBox`. `right` is
# the right edge of the letters "XX", next to the calendar.
LABEL = {
    'background': 'label/label.png',
    'width': 269.29,
    'years': {'size': 80, 'left': 6.3, 'right': 117.5, 'baseline': 150.57, 'spacing': -0.03},
}
NESTED_LABEL = {
    'background': 'label/nested.png',
    'width': 368.5,
    'years': {'size': 41.56, 'left': 10.4, 'right': 68.6, 'baseline': 46.65, 'spacing': -0.02},
}
TEXT_SIZE = 9
TEXT_LEFT = 6.32
TEXT_RIGHT = 262.97
TEXT_BASELINE = 74.52
TEXT_GAP = 12  # between the brand and the model identifier
PRINT_DPI = 300  # the label is then 95 x 100 mm, the minimum size of a printed one


def _get_font(name, size):
    return ImageFont.truetype(file_path(f'{MODULE_PATH}/fonts/{name}.ttf'), size)


def format_years(years):
    """ Return the duration as it is written on the label: "5" or, for half years, "2,5". """
    return f'{years:.1f}'.removesuffix('.0').replace('.', ',')


def get_missing_characters(text):
    """ Return the characters of the text that the font does not have, without repetitions. """
    font = _get_font('Inter-Regular', TEXT_SIZE * 10)

    def get_drawing(character):
        mask = font.getmask(character)
        return mask.size, bytes(mask)

    # U+FFFE is never a character: the font draws for it the same box as for any missing one.
    missing = get_drawing('\ufffe')
    return [character for character in dict.fromkeys(text) if get_drawing(character) == missing]


def do_texts_fit(brand, model):
    """ Tell whether the brand and the model identifier fit on their line of the label. """
    font = _get_font('Inter-Regular', TEXT_SIZE * 10)
    width = (font.getlength(brand) + font.getlength(model)) / 10
    return width + TEXT_GAP <= TEXT_RIGHT - TEXT_LEFT


def _draw_years(draw, years, position, scale):
    text = format_years(years)

    def get_layout(size):
        """ Return the font, the offset of each character and the edges of the ink. """
        font = _get_font('Inter-ExtraBold', round(size * scale))
        offsets, offset = [], 0
        for character in text:
            offsets.append(offset)
            offset += font.getlength(character) + position['spacing'] * font.size
        left = font.getbbox(text[0], anchor='ls')[0]
        right = offsets[-1] + font.getbbox(text[-1], anchor='ls')[2]
        return font, offsets, left, right

    font, offsets, left, right = get_layout(position['size'])
    available = (position['right'] - position['left']) * scale
    if right - left > available:
        # Only half years are wider than the "XX" of the official file.
        font, offsets, left, right = get_layout(position['size'] * available / (right - left))
    start = position['right'] * scale - right
    for character, offset in zip(text, offsets):
        draw.text(
            (start + offset, position['baseline'] * scale), character,
            font=font, fill=TEXT_COLOR, anchor='ls')


def _get_png(image):
    buffer = io.BytesIO()
    image.save(buffer, format='PNG', optimize=True, dpi=(PRINT_DPI, PRINT_DPI))
    return buffer.getvalue()


def _open_background(design):
    with Image.open(file_path(f"{MODULE_PATH}/{design['background']}")) as background:
        image = background.convert('RGB')
    return image, ImageDraw.Draw(image), image.width / design['width']


def draw_label(years, brand, model):
    """ Return the full label as the content of a PNG file. """
    image, draw, scale = _open_background(LABEL)
    _draw_years(draw, years, LABEL['years'], scale)
    font = _get_font('Inter-Regular', round(TEXT_SIZE * scale))
    baseline = TEXT_BASELINE * scale
    draw.text((TEXT_LEFT * scale, baseline), brand, font=font, fill=TEXT_COLOR, anchor='ls')
    draw.text((TEXT_RIGHT * scale, baseline), model, font=font, fill=TEXT_COLOR, anchor='rs')
    return _get_png(image)


def draw_nested_label(years):
    """ Return the compact version that opens the full label, as the content of a PNG file. """
    image, draw, scale = _open_background(NESTED_LABEL)
    _draw_years(draw, years, NESTED_LABEL['years'], scale)
    return _get_png(image)

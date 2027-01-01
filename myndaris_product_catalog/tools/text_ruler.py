"""Measures texts with the font that goes inside the PDF, to know beforehand where each line breaks."""
from functools import lru_cache

from PIL import ImageFont

from odoo.tools.misc import file_path

# Fonts that Odoo offers for the documents of the company. Lato has its own folder and file names.
_LATO = ('web/static/fonts/lato/Lato-Reg-webfont.ttf', 'web/static/fonts/lato/Lato-Bol-webfont.ttf')
_MEASURE_SIZE = 100
# The PDF engine does not join the letters as tightly as the ruler, and it rounds the width of the small ones:
# with some fonts, a line takes up to 6 % more
_MARGIN = 1.08


@lru_cache(maxsize=16)
def font_files(font_name):
    """Paths of the regular and the bold file of a company font."""
    if font_name and font_name != 'Lato':
        try:
            return tuple(file_path(f'web/static/fonts/google/{font_name}/{font_name}-{weight}.ttf') for weight in ('Regular', 'Bold'))
        except (FileNotFoundError, ValueError):
            pass
    return tuple(file_path(path) for path in _LATO)


@lru_cache(maxsize=16)
def _load(path):
    return ImageFont.truetype(path, _MEASURE_SIZE, layout_engine=ImageFont.Layout.BASIC)


class TextRuler:

    def __init__(self, font_name):
        regular, bold = font_files(font_name)
        self.fonts = {False: _load(regular), True: _load(bold)}

    def width(self, text, size, bold=False):
        # Chinese, Japanese and Korean letters are not in these fonts: they are as wide as they are tall
        wide = sum(1 for letter in text if ord(letter) >= 0x2E80)
        if wide:
            text = ''.join(letter for letter in text if ord(letter) < 0x2E80)
        return (self.fonts[bool(bold)].getlength(text) / _MEASURE_SIZE * _MARGIN + wide) * size

    def wrap(self, text, size, width, max_lines=0, bold=False):
        """Lines of ``text`` for a box of that width. With ``max_lines``, the rest is cut with an ellipsis."""
        lines = []
        for paragraph in (text or '').strip().splitlines():
            line = ''
            for word in paragraph.split():
                candidate = f'{line} {word}' if line else word
                if self.width(candidate, size, bold) <= width:
                    line = candidate
                    continue
                if line:
                    lines.append(line)
                while len(word) > 1 and self.width(word, size, bold) > width:
                    # A very long word, or a language without spaces
                    end = next((n for n in range(2, len(word) + 1) if self.width(word[:n], size, bold) > width), len(word) + 1) - 1
                    lines.append(word[:end])
                    word = word[end:]
                line = word
                if max_lines and len(lines) > max_lines:
                    break
            lines.append(line)
            if max_lines and len(lines) > max_lines:
                break
        if max_lines:
            lines = [line for line in lines if line]
            if len(lines) > max_lines:
                last = lines[max_lines - 1]
                while last and self.width(last + '…', size, bold) > width:
                    last = last.rpartition(' ')[0] or last[:-1]
                lines = lines[:max_lines - 1] + [last.rstrip(' ,.;:-') + '…']
        return lines

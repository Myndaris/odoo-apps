"""Decides what goes on each page of the catalog.

Every block has a fixed height in CSS pixels (96 per inch), so the pages are known before the PDF is made. That
way a product is never cut in two, the table of contents has the right numbers and the PDF can be made in parts.
"""
from odoo.tools import split_every

PAPERS = {'a4': (794, 1122), 'letter': (816, 1056)}
MARGIN = 46        # left and right
TOP = 64           # where the products start, under the header
BOTTOM = 58        # free space for the footer
GAP = 14           # between the cards of a grid
HEADING = 46       # name of a category
COLUMN_TITLES = 28  # first line of the price list
TOC_TITLE = 76
TOC_LINES = (40, 25)  # height of each line: with few entries, they are larger
INTRO_TITLE = 100
INTRO_SIZE = 16
INTRO_LINE = 28

GRID_COLUMNS = {'grid_2': 2, 'grid_3': 3, 'grid_4': 4}
GRID_ROWS = {'grid_2': 2, 'grid_3': 3, 'grid_4': 4}
LIST_ROWS = 7
# Height of each line of the table of variants
VARIANT_LINE = {'grid_2': 16, 'grid_3': 14, 'grid_4': 13, 'list': 16, 'sheet': 20, 'price_list': 19}
GRID_VARIANTS = 12          # lines of variants in a card: the last one says how many more there are
LIST_VARIANTS = 30          # a longer table continues in another block
SHEET_VARIANTS = (10, 44)   # first page of the product and the following ones


class PagePlan:

    def __init__(self, layout, paper, page_per_category=False, with_description=True, two_codes=False):
        self.layout = layout
        self.width, self.height = PAPERS[paper]
        self.body_width = self.width - 2 * MARGIN
        self.body_height = self.height - TOP - BOTTOM
        self.page_per_category = page_per_category
        self.with_description = with_description
        self.columns = GRID_COLUMNS.get(layout, 1)
        self.variant_line = VARIANT_LINE[layout]
        # In a narrow card the QR code goes above the barcode, and the photos need fewer rows in the page
        self.stacked_codes = two_codes and self.columns > 2

    @property
    def card_width(self):
        return (self.body_width - (self.columns - 1) * GAP) // self.columns

    def products(self, groups):
        """Pages for the products.

        :param groups: list of ``{'name': category or '', 'entries': [{'product': id, 'variant': id or False,
            'variants': number of variants for the table}]}``
        :return: list of ``{'kind': 'products', 'category': name, 'opens': [categories that start here], 'blocks': [...]}``
        """
        return self._sheets(groups) if self.layout == 'sheet' else self._flow(groups)

    # A card, or a part of it: the variants from "start" to "end" are in its table

    @staticmethod
    def _piece(entry, start, end, more=0):
        return {'product': entry['product'], 'variant': entry['variant'], 'start': start, 'end': end, 'more': more}

    def _pieces(self, entry, first, following):
        """Splits a long table of variants in several blocks."""
        pieces = [self._piece(entry, 0, min(entry['variants'], first))]
        while pieces[-1]['end'] < entry['variants']:
            start = pieces[-1]['end']
            pieces.append(self._piece(entry, start, min(entry['variants'], start + following)))
        return pieces

    def _sheets(self, groups):
        pages = []
        for group in groups:
            pieces = [piece for entry in group['entries'] for piece in self._pieces(entry, *SHEET_VARIANTS)]
            for index, piece in enumerate(pieces):
                pages.append({
                    'kind': 'products',
                    'category': group['name'],
                    'opens': [group['name']] if group['name'] and not index else [],
                    'blocks': [{'type': 'row', 'y': 0, 'height': self.body_height, 'variants_height': 0, 'pieces': [piece]}],
                })
        return pages

    def _row_heights(self, with_headings):
        """Least and greatest height of a row without variants. The rows grow to fill their page."""
        if self.layout == 'price_list':
            height = 40 if self.with_description else 25
            return height, height
        rows = GRID_ROWS.get(self.layout, LIST_ROWS) - self.stacked_codes
        gaps = GAP * (rows - 1) if self.columns > 1 else 0
        usual = (self.body_height - gaps - (HEADING if with_headings else 0)) // rows
        return int(usual * 0.87), (self.body_height - gaps) // rows

    def _rows(self, entries):
        """Pieces of each row and the extra height for its variants."""
        if self.columns == 1:
            for entry in entries:
                for piece in self._pieces(entry, LIST_VARIANTS, LIST_VARIANTS):
                    yield [piece], self._variants_height(piece['end'] - piece['start'])
            return
        for row in split_every(self.columns, entries, list):
            pieces = [
                self._piece(entry, 0, entry['variants']) if entry['variants'] <= GRID_VARIANTS
                else self._piece(entry, 0, GRID_VARIANTS - 1, more=entry['variants'] - GRID_VARIANTS + 1)
                for entry in row
            ]
            yield pieces, max(self._variants_height(min(entry['variants'], GRID_VARIANTS)) for entry in row)

    def _variants_height(self, lines):
        return lines * self.variant_line + 8 if lines else 0

    def _flow(self, groups):
        least, greatest = self._row_heights(any(group['name'] for group in groups))
        gap = GAP if self.columns > 1 else 0
        pages = []
        page = None

        def new_page(category):
            blocks = []
            if self.layout == 'price_list':
                blocks.append({'type': 'titles', 'height': COLUMN_TITLES})
            pages.append({'kind': 'products', 'category': category, 'opens': [], 'blocks': blocks})
            return pages[-1]

        def used(page):
            rows = sum(block['type'] == 'row' for block in page['blocks'])
            return sum(block['height'] for block in page['blocks']) + gap * rows

        for group in groups:
            started = False
            for pieces, extra in self._rows(group['entries']):
                heading = HEADING if group['name'] and not started else 0
                if (
                    page is None
                    or (self.page_per_category and not started)
                    or used(page) + heading + least + extra > self.body_height
                ):
                    page = new_page(group['name'])
                if heading:
                    page['opens'].append(group['name'])
                    page['blocks'].append({'type': 'heading', 'height': HEADING, 'name': group['name']})
                page['blocks'].append({'type': 'row', 'height': least + extra, 'variants_height': extra, 'pieces': pieces})
                started = True

        for page in pages:
            rows = [block for block in page['blocks'] if block['type'] == 'row']
            spare = self.body_height - used(page) + gap
            growth = max(0, min(spare // len(rows), greatest - least))
            top = 0
            for block in page['blocks']:
                block['y'] = top
                if block['type'] == 'row':
                    block['height'] += growth
                    top += gap
                top += block['height']
        return pages

    def contents(self, entries):
        """Pages of the table of contents for ``[(text, index of its page among the products)]``."""
        space = self.body_height - TOC_TITLE
        line = next((line for line in TOC_LINES if len(entries) * line <= space), TOC_LINES[-1])
        return [{'kind': 'contents', 'entries': list(part), 'line': line} for part in split_every(space // line, entries)]

    def introduction(self, lines):
        size = (self.body_height - INTRO_TITLE) // INTRO_LINE
        return [
            {'kind': 'introduction', 'lines': list(part), 'first': not index}
            for index, part in enumerate(split_every(size, lines))
        ]


def split_in_parts(pages, max_pages, max_photos):
    """Groups the pages so that the PDF engine never receives too many pages or photos at once."""
    parts = [[]]
    photos = 0
    for page in pages:
        on_page = sum(len(block.get('pieces', ())) for block in page.get('blocks', ()))
        if parts[-1] and (len(parts[-1]) >= max_pages or photos + on_page > max_photos):
            parts.append([])
            photos = 0
        parts[-1].append(page)
        photos += on_page
    return parts

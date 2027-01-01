"""Turns the planned pages of a catalog into HTML.

The document needs nothing else: styles, fonts and photos go inside it. The PDF engine does not have to ask the
server for anything, and it only receives photos of the size that is printed.
"""
import base64
import io
from urllib.parse import urljoin

from PIL import Image, ImageOps, features

from odoo.tools import float_compare, float_round
from odoo.tools.misc import format_date, formatLang

from .colors import WHITE, ink_on, mix, readable
from .page_plan import COLUMN_TITLES, GAP, INTRO_LINE, INTRO_SIZE, INTRO_TITLE, MARGIN, TOC_TITLE, TOP
from .text_ruler import TextRuler, font_files

# Pixels of the photo for each CSS pixel: about 210 per inch on paper
DENSITY = 2.2
JPEG_QUALITY = 82
IMAGE_SIZES = (256, 512, 1024)

# Sizes in CSS pixels. Texts are (letter size, line height, number of lines).
CARD_TEXT = {
    'grid_2': {'padding': 14, 'name': (17, 22, 2), 'meta': (11, 17, 1), 'description': (12, 17, 4), 'attributes': (11, 16, 2), 'price': 21, 'foot': 34, 'variant': 11, 'code': 42, 'qr': 64},
    'grid_3': {'padding': 11, 'name': (13.5, 18, 2), 'meta': (10, 15, 1), 'description': (10.5, 14, 3), 'attributes': (10, 14, 2), 'price': 17, 'foot': 28, 'variant': 9.5, 'code': 38, 'qr': 52},
    'grid_4': {'padding': 9, 'name': (11.5, 15, 2), 'meta': (9, 13, 1), 'description': (9.5, 12, 2), 'attributes': (9, 12, 1), 'price': 14, 'foot': 23, 'variant': 8.5, 'code': 34, 'qr': 44},
}
LIST_RIGHT = 150
LIST_QR = 46
SHEET_PHOTO = (400, 600)  # the photo grows if the texts leave space
SHEET_RIGHT = 232
COVER_PHOTO = 0.62  # share of the page


class CatalogRenderer:

    def __init__(self, catalog):
        """:param catalog: record with the user, company and language of the PDF in its environment."""
        self.catalog = catalog
        self.env = catalog.env
        self.company = catalog.company_id
        self.layout = catalog.layout
        self.plan = catalog._get_page_plan()
        self.ruler = TextRuler(self.company.font)
        self.currency = catalog._get_currency()
        # In the list, the QR code goes to the left of the barcode
        self.list_right = LIST_RIGHT + (LIST_QR + 14 if catalog.show_barcode and catalog._prints_qr() else 0)

    def render(self, pages):
        """HTML document with these pages."""
        entries = self._get_entries(pages)
        views = []
        title = self._get_header(self.catalog._get_title())
        for page in pages:
            if page['kind'] == 'products':
                view = {'blocks': self._get_blocks(page['blocks'], entries)}
            else:
                view = getattr(self, f"_get_{page['kind']}")(page)
            views.append({**page, **view, 'header': (title, self._get_header(page.get('category') or self.company.name))})
        primary, secondary = self.catalog.color_primary, self.catalog.color_secondary
        html = self.env['ir.qweb']._render('myndaris_product_catalog.pdf_document', {
            'catalog': self.catalog,
            'company': self.company,
            'plan': self.plan,
            'pages': views,
            'fonts': [_data_uri(_read(path), 'font/ttf') for path in font_files(self.company.font)],
            'style': CARD_TEXT.get(self.layout),
            'margin': MARGIN,
            'top': TOP,
            'titles_height': COLUMN_TITLES,
            'list_right': self.list_right,
            'widths': self._get_column_widths() if self.layout == 'price_list' else {},
            'note': self._get_note(),
            'color': {
                'primary': primary,
                'primary_ink': ink_on(primary),
                'primary_text': readable(primary),
                'primary_soft': mix(readable(primary), WHITE, 0.07),
                'primary_line': mix(readable(primary), WHITE, 0.28),
                'primary_shape': mix(ink_on(primary), primary, 0.08),
                'secondary': secondary,
                'secondary_ink': ink_on(secondary),
            },
        })
        return '<!DOCTYPE html>\n' + str(html)

    # -------------------------------------------------------------------------
    # Products and prices
    # -------------------------------------------------------------------------

    def _get_entries(self, pages):
        """Products of the pages, read at once: ``{(product id, variant id): records and prices}``"""
        keys = {
            (piece['product'], piece['variant'])
            for page in pages for block in page.get('blocks', ()) for piece in block.get('pieces', ())
        }
        templates = self.env['product.template'].browse({product for product, _variant in keys}).exists()
        by_id = {template.id: template for template in templates}
        entries = {}
        for product_id, variant_id in keys:
            template = by_id.get(product_id)
            if template:
                variants = self.catalog._get_variants(template)
                chosen = variants.filtered(lambda variant: variant.id == variant_id)  # noqa: B023
                if chosen or not variant_id:
                    entries[product_id, variant_id] = {'template': template, 'variant': chosen, 'variants': chosen or variants}
        if self.catalog.price_mode != 'none':
            self._add_prices(entries.values())
        return entries

    def _add_prices(self, entries):
        variants = self.env['product.product'].union(*(entry['variants'] for entry in entries))
        # Products whose variants are created in the first order
        templates = self.env['product.template'].union(*(entry['template'] for entry in entries if not entry['variants']))
        prices = {**self._get_prices(variants), **self._get_prices(templates)}
        for entry in entries:
            entry['prices'] = [prices[product] for product in entry['variants'] or entry['template']]

    def _get_prices(self, products):
        """Prices of the pricelist, with or without taxes, calculated by Odoo: ``{product: (price, decimals)}``"""
        if not products:
            return {}
        catalog = self.catalog
        prices = catalog.pricelist_id._get_products_price(products, 1.0, currency=self.currency, date=catalog.generation_start)
        precision = self.env['decimal.precision'].precision_get('Product Price')
        fiscal_position = self.env['account.fiscal.position']
        if catalog.partner_id:
            fiscal_position = fiscal_position._get_fiscal_position(catalog.partner_id)
        result = {}
        for product in products:
            price = prices[product.id]
            product_taxes = product.sudo().taxes_id._filter_taxes_by_company(self.company)
            taxes = fiscal_position.map_tax(product_taxes) if product_taxes else product_taxes
            price = self.env['product.product']._get_tax_included_unit_price_from_price(
                price, product_taxes, product_taxes_after_fp=taxes)
            price = total = float_round(price, precision_digits=precision)  # like the unit price of a sales order
            if product_taxes:
                total = self._add_taxes(product, price, taxes.with_context(round_base=False), rounding_method='round_globally')
            decimals = self._get_decimals(price, total, precision)
            if product_taxes and decimals == self.currency.decimal_places:
                total = self._add_taxes(product, price, taxes)  # rounded like the lines of a sales order
            result[product] = float_round(total, precision_digits=decimals), decimals
        return result

    def _add_taxes(self, product, price, taxes, **options):
        total = 'total_included' if self.catalog.tax_mode == 'included' else 'total_excluded'
        return taxes.compute_all(price, self.currency, 1, product, self.catalog.partner_id, **options)[total]

    def _get_decimals(self, price, total, precision):
        """Decimals of the currency, or more for the prices that need them: a screw can cost 0.0125.

        :param price: unit price, before adding or removing taxes.
        :param total: the price that is printed, not rounded yet.
        :param precision: decimals that the company uses in the prices of the products.
        """
        usual = self.currency.decimal_places
        if total < 100 * self.currency.rounding:
            price = total  # below one euro, or below one hundred yen, every decimal counts
        elif not usual:
            return usual
        # In the other prices, the decimals that only come from the taxes do not count
        return next(
            (number for number in range(usual, precision) if not float_compare(price, float_round(price, precision_digits=number), precision_digits=precision)),
            max(usual, precision))

    def _get_price(self, entry):
        """Price of an entry: the lowest one when its variants have different prices."""
        if 'prices' not in entry:
            return None
        lowest, decimals = min(entry['prices'])
        if not lowest:
            return {'text': self.env._("On request"), 'from': False, 'unit': False}
        different = any(price != lowest for price, _decimals in entry['prices'])
        return {
            'from': different or self.catalog.price_mode == 'from' or self._has_paid_options(entry),
            'text': self._format_price(lowest, decimals),
            'unit': entry['template'].uom_id.name if self.catalog.show_uom else False,
        }

    def _has_paid_options(self, entry):
        """Options that have no variant of their own and raise the price when they are chosen."""
        lines = entry['template'].valid_product_template_attribute_line_ids
        if entry['variants']:
            lines = lines.filtered(lambda line: line.attribute_id.create_variant == 'no_variant')
        return any(lines.product_template_value_ids._only_active().mapped('price_extra'))

    def _format_price(self, price, decimals):
        texts = [formatLang(self.env, price, digits=decimals), self.currency.symbol or self.currency.name]
        if self.currency.position != 'after':
            texts.reverse()
        return ' '.join(texts).replace(' ', '\N{NO-BREAK SPACE}')

    # -------------------------------------------------------------------------
    # Blocks of products
    # -------------------------------------------------------------------------

    def _get_blocks(self, blocks, entries):
        blocks = [self._get_block(block, entries) for block in blocks]
        if self.plan.columns > 1:
            self._add_grid_photos(blocks)
        return blocks

    def _get_block(self, block, entries):
        if block['type'] != 'row':
            return block
        fill = self._fill_grid if self.plan.columns > 1 else getattr(self, f'_fill_{self.layout}')
        cards = []
        for column, piece in enumerate(block['pieces']):
            entry = entries.get((piece['product'], piece['variant']))
            if entry:  # the product can have been deleted or archived a moment ago
                card = self._get_card(entry, piece)
                card['left'] = column * (self.plan.card_width + GAP)
                fill(card, entry, block['height'] - block['variants_height'])
                cards.append(card)
        return {**block, 'cards': cards}

    def _get_card(self, entry, piece):
        """What every layout prints of a product."""
        catalog = self.catalog
        template, variant = entry['template'], entry['variant']
        product = variant or template
        attributes = []
        if variant:
            attributes = [('', variant.product_template_attribute_value_ids._get_combination_name())]
        elif catalog.show_attributes:
            attributes = [
                (line.attribute_id.name, ', '.join(line.product_template_value_ids._only_active().mapped('name')))
                for line in template.valid_product_template_attribute_line_ids
                # The table of variants already has these values
                if not piece['end'] or line.attribute_id.create_variant == 'no_variant' or line.value_count < 2
            ]
        return {
            'name': template.name,
            'reference': catalog.show_reference and product.default_code or '',
            'description': catalog.show_description and template.description_sale or '',
            'attributes': [(name, values) for name, values in attributes if values],
            'price': self._get_price(entry),
            'barcode': catalog.show_barcode and product.barcode or '',
            'url': self._get_shop_url(product),
            'continued': piece['start'] > 0,
            'variants': self._get_variant_lines(entry, piece),
            'more': self.env._("and %s more", piece['more']) if piece['more'] else '',
        }

    def _get_variant_lines(self, entry, piece):
        catalog = self.catalog
        lines = []
        for index, variant in enumerate(entry['variants'][piece['start']:piece['end']], piece['start']):
            price = ''
            if catalog.price_mode == 'exact':
                amount, decimals = entry['prices'][index]
                price = self._format_price(amount, decimals) if amount else self.env._("On request")
            lines.append({
                'name': variant.product_template_attribute_value_ids._get_combination_name() or variant.name,
                'reference': catalog.show_reference and variant.default_code or '',
                'barcode': catalog.show_barcode and variant.barcode or '',
                'price': price,
            })
        return lines

    def _get_shop_url(self, product):
        """Address of the product in the online shop, if it can be seen there."""
        if not self.catalog._prints_qr() or not product.is_published:
            return ''
        # The website of the product or, if it is in all of them, the one of the company of the catalog
        base_url = (product.sudo().website_id or self.catalog).get_base_url()
        return urljoin(base_url, product.website_url)

    def _fill_grid(self, card, entry, height):
        catalog = self.catalog
        style = CARD_TEXT[self.layout]
        width = self.plan.card_width - 2 * style['padding'] - 2
        foot = style['foot'] if catalog.price_mode != 'none' else 0
        codes = style['code'] if catalog.show_barcode else 0
        if not catalog._prints_qr():
            foot += codes
        elif self.plan.stacked_codes:
            foot = max(foot, style['qr'] + 6) + codes
        else:
            foot = max(foot + codes, style['qr'] + 6)
        size, _line, lines = style['name']
        card.update({
            'entry': entry,
            'foot': foot,
            'name_lines': self.ruler.wrap(card['name'], size, width, lines, bold=True),
            'description_lines': self._wrap(card['description'], style['description'], width),
            'attribute_lines': self._wrap_attributes(card['attributes'], style['attributes'], width),
            'barcode_image': self._get_barcode(card['barcode'], min(width, 150), style['code'] - 18),
            'qr': self._get_qr(card['url'], style['qr']),
        })
        card['texts_height'] = (
            len(card['name_lines']) * style['name'][1]
            + (style['meta'][1] if card['reference'] else 0)
            + len(card['description_lines']) * style['description'][1]
            + len(card['attribute_lines']) * style['attributes'][1])

    def _add_grid_photos(self, blocks):
        """The photos of a page take what its longest texts leave free, so all of them are alike."""
        cards = [card for block in blocks for card in block.get('cards', ())]
        texts = max((card['texts_height'] for card in cards), default=0)
        for block in blocks:
            for card in block.get('cards', ()):
                height = block['height'] - block['variants_height'] - texts - card['foot'] - 2 * CARD_TEXT[self.layout]['padding']
                card['photo_height'] = int(height)
                card['photo'] = self._get_photo(card['entry'], self.plan.card_width - 2, card['photo_height'])

    def _fill_list(self, card, entry, height):
        side = int(height - 20)
        left = side + 18
        width = self.plan.body_width - left - self.list_right - 16
        used = 20 + (16 if card['reference'] else 0) + (15 if card['attributes'] else 0)
        lines = max(1, min(4, int((height - 20 - used) // 15)))
        card.update({
            'photo': self._get_photo(entry, side, side),
            'side': side,
            'text_left': left,
            'text_width': width,
            'table_width': self.plan.body_width - left,
            'name_lines': self.ruler.wrap(card['name'], 15, width, 1, bold=True),
            'description_lines': self._wrap(card['description'], (11, 15, lines), width),
            'attribute_lines': self._wrap_attributes(card['attributes'], (10.5, 15, 1), width),
            'barcode_image': self._get_barcode(card['barcode'], LIST_RIGHT - 10, 24),
            'qr': self._get_qr(card['url'], LIST_QR),
        })

    def _fill_price_list(self, card, entry, height):
        width = self._get_column_widths()['name'] - 16
        name = card['name']
        if card['attributes'] and entry['variant']:
            name = f"{name} ({card['attributes'][0][1]})"
        card.update({
            'name_lines': self.ruler.wrap(name, 11.5, width, 1, bold=True),
            'description_lines': self._wrap(card['description'], (9.5, 13, 1), width),
        })

    def _fill_sheet(self, card, entry, height):
        """One product per page: photo, then description and price, and the variants at the bottom."""
        plan = self.plan
        width = plan.body_width
        left_width = width - SHEET_RIGHT - 30
        names = self.ruler.wrap(card['name'], 28, width, 2, bold=True)
        top = 24 + 36 * len(names) + (20 if card['reference'] else 0) + 12
        table_height = 28 + plan.variant_line * len(card['variants']) if card['variants'] else 0
        card.update({'name_lines': names, 'photo_top': top})
        if card['continued']:
            card['table_top'] = top
            return
        photo_height, largest = SHEET_PHOTO
        info_top = top + photo_height + 20
        card['table_top'] = height - table_height
        rows = []
        space = card['table_top'] - info_top - (12 if table_height else 0)
        for name, values in card['attributes']:
            lines = self._wrap(values, (11.5, 17, 2), left_width - 130)
            if space - 17 * len(lines) - 9 < 0:
                break
            space -= 17 * len(lines) + 9
            rows.append((self._wrap(name, (11.5, 17, 1), 110), lines))
        description = self._wrap(card['description'], (12.5, 19, int(space // 19)), left_width) if space > 38 else []
        # The column of the price: its box, the barcode and the QR code
        right = (98 if card['price'] else 0) + (74 if card['barcode'] else 0) + (92 if card['url'] else 0)
        left = len(description) * 19 + sum(17 * len(lines) + 9 for _name, lines in rows) + 12
        growth = max(0, min(largest - photo_height, int(card['table_top'] - info_top - max(left, right) - 24)))
        photo_height += growth
        info_top += growth
        card.update({
            'photo_height': photo_height,
            'info_top': info_top,
            'left_width': left_width,
            'right_width': SHEET_RIGHT,
            'photo': self._get_photo(entry, width, photo_height),
            'description_lines': description,
            'attribute_rows': rows,
            'barcode_image': self._get_barcode(card['barcode'], SHEET_RIGHT - 32, 44),
            'qr': self._get_qr(card['url'], 92),
        })

    def _get_column_widths(self):
        """Columns of the price list."""
        catalog = self.catalog
        widths = {
            'reference': 104 if catalog.show_reference else 0,
            'barcode': 104 if catalog.show_barcode else 0,
            'unit': 74 if catalog.show_uom else 0,
            'price': 126 if catalog.price_mode != 'none' else 0,
        }
        widths['name'] = self.plan.body_width - sum(widths.values())
        return widths

    def _wrap(self, text, style, width):
        size, _line, lines = style
        return self.ruler.wrap(text, size, width, lines)

    def _wrap_attributes(self, attributes, style, width):
        size, _line, lines = style
        texts = [f'{name}: {values}' if name else values for name, values in attributes]
        if len(texts) > lines:
            texts = texts[:lines - 1] + [' · '.join(texts[lines - 1:])]
        return [line for text in texts for line in self.ruler.wrap(text, size, width, 1)]

    # -------------------------------------------------------------------------
    # The other pages
    # -------------------------------------------------------------------------

    def _get_cover(self, page):
        catalog = self.catalog
        width = self.plan.width - 120
        size = next((size for size in (58, 50, 42) if len(self._get_title(size, width)) <= 2), 36)
        photo_height = int(self.plan.height * COVER_PHOTO)
        return {
            'photo': self._crop(self._open(catalog.cover_image), self.plan.width, photo_height),
            'photo_height': photo_height,
            'title_size': size,
            'title_lines': self._get_title(size, width)[:4],
            'subtitle_lines': self._wrap(catalog.cover_subtitle, (18, 27, 3), width),
            'logo': self._get_logo(230, 76) if catalog.show_logo else None,
        }

    def _get_title(self, size, width):
        return self.ruler.wrap(self.catalog._get_title(), size, width, bold=True)

    def _get_introduction(self, page):
        return {'title_height': INTRO_TITLE, 'line_height': INTRO_LINE, 'size': INTRO_SIZE}

    def _get_contents(self, page):
        size = 17 if page['line'] > 30 else 13
        return {
            'title_height': TOC_TITLE,
            'size': size,
            'entries': [
                {'name': (self.ruler.wrap(name, size, self.plan.body_width - 80, 1) or [''])[0], 'number': number}
                for name, number in page['entries']
            ],
        }

    def _get_back(self, page):
        company = self.company
        lines = company.partner_id._display_address(without_company=True).splitlines()
        return {
            'logo': self._get_logo(260, 90) if self.catalog.show_logo else None,
            'text_lines': self._wrap(self.catalog.back_text, (16, 25, 14), self.plan.width - 200),
            'address': [line.strip() for line in lines if line.strip()],
        }

    def _get_header(self, text):
        """A text for half of the top of a page. Its capital letters with more space are as wide as larger ones."""
        return ''.join(self.ruler.wrap(text.upper(), 11.4, self.plan.body_width // 2 - 12, 1))

    def _get_note(self):
        """Small print at the foot of the pages."""
        catalog = self.catalog
        notes = []
        if catalog.price_mode != 'none':
            taxes = self.env._("taxes included") if catalog.tax_mode == 'included' else self.env._("taxes not included")
            notes.append(self.env._("Prices in %(currency)s, %(taxes)s", currency=self.currency.name, taxes=taxes))
        if catalog._get_valid_until():
            notes.append(self.env._("Valid until %s", format_date(self.env, catalog.valid_until)))
        return ' · '.join(notes)

    # -------------------------------------------------------------------------
    # Images
    # -------------------------------------------------------------------------

    def _get_photo(self, entry, width, height):
        """Photo of the product for a box of that size, or False."""
        size = next((size for size in IMAGE_SIZES if size >= max(width, height) * DENSITY), IMAGE_SIZES[-1])
        value = (entry['variant'] or entry['template'])[f'image_{size}']
        if not value:
            # Some shops only have photos in the variants
            value = next((variant[f'image_{size}'] for variant in entry['variants'] if variant[f'image_{size}']), False)
        image = self._open(value)
        if self.catalog.image_fit == 'cover':
            return self._crop(image, width, height)
        return self._fit(image, width, height)

    def _get_logo(self, width, height):
        """The logo of the company, unless it is still the sample one of Odoo."""
        if self.company.uses_default_logo:
            return None
        return self._fit(self._open(self.company.logo), width, height)

    def _get_barcode(self, value, width, height):
        if not value:
            return None
        try:
            image = self.env['ir.actions.report'].barcode('auto', value, width=600, height=int(600 * height / width), quiet=0)
        except ValueError:
            return None
        return {'uri': _data_uri(image, 'image/png'), 'width': int(width), 'height': int(height)}

    def _get_qr(self, url, side):
        if not url:
            return None
        image = self.env['ir.actions.report'].barcode('QR', url, width=300, height=300, quiet=1)  # without margin: for QR codes this option works the other way round
        return {'uri': _data_uri(image, 'image/png'), 'width': side, 'height': side}

    def _open(self, value):
        """Image of a binary field without transparency, or None."""
        data = base64.b64decode(value or b'')
        if _is_webp(data):
            # Odoo keeps a JPEG copy of the WebP photos that are uploaded in the product form
            uri = self.env['ir.qweb'].with_context(webp_as_jpg=True)._get_converted_image_data_uri(value)
            data = base64.b64decode(uri.partition(',')[2])
        if not data or data.lstrip()[:1] == b'<':  # SVG drawings cannot be resized here
            return None
        try:
            if _is_webp(data):
                if not features.check('webp'):
                    return None
                from PIL.WebPImagePlugin import WebPImageFile  # noqa: PLC0415 Odoo does not load this format
                image = WebPImageFile(io.BytesIO(data))
            else:
                image = Image.open(io.BytesIO(data))
            if image.mode in ('RGBA', 'LA', 'P', 'PA'):
                image = image.convert('RGBA')
                background = Image.new('RGBA', image.size, WHITE)
                image = Image.alpha_composite(background, image)
            return image.convert('RGB')
        except (OSError, SyntaxError, ValueError):
            return None

    def _fit(self, image, width, height):
        """The whole image, as large as possible inside the box."""
        if not image or width < 8 or height < 8:
            return None
        scale = min(width / image.width, height / image.height)
        shown = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
        return self._print(image, shown, (int(width - shown[0]) // 2, int(height - shown[1]) // 2))

    def _crop(self, image, width, height):
        """Fills the whole box: what does not fit is cut off."""
        if not image or width < 8 or height < 8:
            return None
        return self._print(ImageOps.fit(image, _print_size(image, width, height), Image.LANCZOS), (width, height), (0, 0))

    def _print(self, image, shown, offset):
        density = min(DENSITY, image.width / shown[0])
        pixels = (max(1, round(shown[0] * density)), max(1, round(shown[1] * density)))
        if pixels != image.size:
            image = image.resize(pixels, Image.LANCZOS)
        stream = io.BytesIO()
        image.save(stream, 'JPEG', quality=JPEG_QUALITY)
        return {
            'uri': _data_uri(stream.getvalue(), 'image/jpeg'),
            'width': shown[0], 'height': shown[1], 'left': offset[0], 'top': offset[1],
        }


def _print_size(image, width, height):
    """Pixels for a box of that shape, without making the image larger than it is."""
    density = min(DENSITY, image.width / width, image.height / height)
    return max(1, round(width * density)), max(1, round(height * density))


def _is_webp(data):
    return data[:4] == b'RIFF' and data[8:12] == b'WEBP'


def _read(path):
    with open(path, 'rb') as file:
        return file.read()


def _data_uri(data, mimetype):
    return f'data:{mimetype};base64,{base64.b64encode(data).decode()}'

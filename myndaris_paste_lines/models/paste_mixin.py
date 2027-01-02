import base64
import binascii
import math
import re
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import formatLang, get_lang
from odoo.tools.sql import escape_psql

from ..tools import paste_table
from ..tools.paste_table import PasteError, clean, parse_number, simplify

ROW_TYPES = ('product', 'section', 'note', 'skip')
LARGE_QUANTITY = 10000
LEVELS = ('ready', 'info', 'warning', 'problem')
COPIED_KINDS = ('reference', 'name', 'quantity', 'unit', 'price', 'discount', 'description')


class PasteLinesMixin(models.AbstractModel):
    """Lines pasted from a spreadsheet, for documents with an `order_line` field.

    The window sends the rows of the table as dictionaries and nothing is kept between calls: every call reads
    the rows again with the access rights of the user, and only `myndaris_paste_add` changes the document.
    """
    _name = 'myndaris.paste.lines.mixin'
    _description = "Pasting of Order Lines"

    myndaris_paste_allowed = fields.Boolean(string="Lines Can Be Pasted", compute='_compute_myndaris_paste_allowed')
    myndaris_paste_last = fields.Integer(string="Number of the Last Paste", compute='_compute_myndaris_paste_last')
    myndaris_paste_count = fields.Integer(string="Lines of the Last Paste", compute='_compute_myndaris_paste_last')

    def _compute_myndaris_paste_allowed(self):
        """Each document has its own conditions, and the user needs the right to create its lines."""
        self.myndaris_paste_allowed = False

    @api.depends('order_line.myndaris_paste_number')
    def _compute_myndaris_paste_last(self):
        for order in self:
            order.myndaris_paste_last = max(order.order_line.mapped('myndaris_paste_number'), default=0)
            order.myndaris_paste_count = len(order._myndaris_paste_last_lines())

    # ----- What each document defines -----

    def _myndaris_paste_settings(self):
        """Document kind, line model, and names of the fields of the lines and of the products."""
        raise NotImplementedError

    def _myndaris_paste_new_line(self, virtual_order, product):
        """Line in memory with the values that Odoo gives to a product, as when it is chosen in the form."""
        raise NotImplementedError

    def _myndaris_paste_line_values(self, result):
        """Values to create the line of a row, apart from the order and the sequence."""
        raise NotImplementedError

    def _myndaris_paste_line_text(self, line):
        """Description that Odoo gives to a line without changes."""
        raise NotImplementedError

    def _myndaris_paste_product_notice(self, product):
        """(level, text) with the notice that the company wrote for a product, or None."""
        return None

    def _myndaris_paste_has_discounts(self):
        """Whether the lines show their discount. If not, it is included in the price."""
        return True

    def _myndaris_paste_vendor_products(self, texts):
        """Products by the code of the vendor: {code in lower case: products}."""
        return {}

    # ----- Calls from the window -----

    def myndaris_paste_open(self):
        self._myndaris_paste_check_allowed()
        return {
            'contact': self.partner_id.commercial_partner_id.display_name,
            'currency_id': self.currency_id.id,
            'kinds': [{'id': kind, 'name': name} for kind, name in self._myndaris_paste_kind_names().items()],
            'max_rows': paste_table.MAX_ROWS,
            'max_file': paste_table.MAX_FILE,
        }

    def myndaris_paste_read(self, source, options=None):
        """Read a text or a file as a table and guess what each column has."""
        self._myndaris_paste_check_allowed()
        source, options = self._myndaris_paste_dict(source), self._myndaris_paste_dict(options)
        rows, separator, sheets, sheet = self._myndaris_paste_read_source(source, options)
        if not rows:
            raise UserError(_("There is nothing to read. Copy the cells with your products and paste them here."))
        names = self._myndaris_paste_kind_names()
        own_titles = {simplify(name): kind for kind, name in names.items() if kind != 'ignore'}
        header, columns = paste_table.find_header(rows, own_titles, self._myndaris_paste_has_products)
        columns = self._myndaris_paste_guess_columns(rows[header + 1:], columns)
        decimal = options.get('decimal')
        is_certain = decimal in ('.', ',')
        if not is_certain:
            numbers = [
                row[index] for row in rows[header + 1:] for index, kind in enumerate(columns) if kind in ('quantity', 'price', 'discount')]
            # The numbers of an XLSX file are not texts: they always come with a point
            decimal = '.' if sheets else paste_table.find_decimal(numbers)
            is_certain = bool(decimal)
            user_decimal = get_lang(self.env).decimal_point
            decimal = decimal or (user_decimal if user_decimal in ('.', ',') else '.')
        return {
            'rows': rows,
            'header': header,
            'columns': columns,
            'separator': separator,
            'decimal': decimal,
            'is_certain': is_certain,
            'sheets': sheets,
            'sheet': sheet,
            'is_copied': header >= 0 and rows[header] == self._myndaris_paste_copied_titles(),
        }

    def myndaris_paste_check(self, rows, options=None):
        """What would be added for each row, without changing anything."""
        self._myndaris_paste_check_allowed()
        options = self._myndaris_paste_dict(options)
        return [self._myndaris_paste_result_data(result) for result in self._myndaris_paste_evaluate(self._myndaris_paste_clean_rows(rows), options)]

    def myndaris_paste_search(self, text):
        """Products for the search box of a row. Without results, it tries again with fewer words."""
        self._myndaris_paste_check_allowed()
        settings = self._myndaris_paste_settings()
        Product = self.env['product.product'].with_context(**settings['search_context'])
        domain = [(settings['product_ok'], '=', True), ('type', '!=', 'combo'), *Product._check_company_domain(self.company_id)]
        words = clean(text)[:200].split()
        for size in range(len(words), max(len(words) - 5, 0), -1) if words else [0]:
            found = Product.name_search(' '.join(words[:size]), domain, 'ilike', 8)
            if found:
                return [{'id': product_id, 'name': name} for product_id, name in found]
        return []

    def myndaris_paste_add(self, rows, options=None):
        """Create the lines of the rows, in one go."""
        self._myndaris_paste_check_allowed()
        options = self._myndaris_paste_dict(options)
        settings = self._myndaris_paste_settings()
        rows = self._myndaris_paste_clean_rows(rows)
        chosen = {
            texts[0]: row['product_id'] for row in rows
            if row['product_id'] and row['type'] in ('', 'product') and (texts := self._myndaris_paste_product_texts(row))
        }
        created = self._myndaris_paste_create_products(rows, options)
        results = self._myndaris_paste_evaluate(rows, options)
        pending = [str(result['index'] + 1) for result in results if result['state'] == 'problem']
        if pending:
            raise UserError(_("Some rows still need a decision: %s", ", ".join(pending[:20])))
        number = self.myndaris_paste_last + 1
        sequence = max(self.order_line.mapped('sequence'), default=9) + 1
        values, texts = [], 0
        for result in results:
            if result['type'] in ('section', 'note'):
                texts += 1
                line = {'display_type': f"line_{result['type']}", 'name': result['text'], settings['quantity']: 0}
            elif result['line'] is not None:
                line = self._myndaris_paste_line_values(result)
            else:
                continue
            values.append({**line, 'order_id': self.id, 'sequence': sequence + len(values), 'myndaris_paste_number': number})
        if not values:
            raise UserError(_("There are no lines to add: all the rows are skipped."))
        self.env[settings['line_model']].with_company(self.company_id).create(values)
        if options.get('remember') and chosen:
            Product = self.env['product.product']
            self.env['myndaris.paste.choice']._remember(
                self, settings['document'], {text: Product.browse(product_id) for text, product_id in chosen.items()})
        return {'number': number, 'lines': len(values) - texts, 'texts': texts, 'created': created}

    def myndaris_paste_undo(self, number):
        """Delete the lines of the last paste, if it is still the one that the user knows."""
        self._myndaris_paste_check_allowed()
        lines = self._myndaris_paste_last_lines()
        if not lines:
            raise UserError(_("There is no paste to undo in this document."))
        if number != self.myndaris_paste_last:
            raise UserError(_("Nothing has been deleted: this is no longer the last paste of the document. Reload the page to see its present lines."))
        count = len(lines)
        lines.unlink()
        return count

    def myndaris_paste_copy(self):
        """The lines as a table with the columns that can be pasted back."""
        self.ensure_one()
        self.check_access('read')
        settings = self._myndaris_paste_settings()
        decimal_point = get_lang(self.env).decimal_point

        def number(value):
            return f'{value:.6f}'.rstrip('0').rstrip('.').replace('.', decimal_point)

        rows = []
        for line in self.order_line.filtered(lambda line: not line.is_downpayment):
            if line.display_type or not line.product_id:
                # When they are pasted back, the texts under the names are sections and the ones under the descriptions are notes
                is_note = line.display_type == 'line_note'
                rows.append(['', '' if is_note else line.name or '', '', '', '', '', line.name or '' if is_note else ''])
                continue
            product = line.product_id.with_context(display_default_code=False, partner_id=False)
            text, default = line.name or '', self._myndaris_paste_line_text(line)
            if text.startswith(default):
                text = text[len(default):]
            elif product.name in text.split('\n')[0]:
                text = '\n'.join(text.split('\n')[1:])
            rows.append([
                product.default_code or '', product.display_name, number(line[settings['quantity']]), line[settings['unit']].name or '',
                number(line.price_unit), number(line.discount), text.strip(),
            ])
        return {'header': self._myndaris_paste_copied_titles(), 'rows': rows}

    # ----- Reading -----

    def _myndaris_paste_check_allowed(self):
        self.ensure_one()
        self.check_access('write')
        if not self.myndaris_paste_allowed:
            raise UserError(_("This document is confirmed, locked or cancelled, so its lines cannot be pasted or undone."))

    def _myndaris_paste_last_lines(self):
        last = self.myndaris_paste_last
        return self.order_line.filtered(lambda line: last and line.myndaris_paste_number == last)

    @api.model
    def _myndaris_paste_dict(self, value):
        return value if isinstance(value, dict) else {}

    @api.model
    def _myndaris_paste_kind_names(self):
        return {
            'reference': _("Reference"),
            'barcode': _("Barcode"),
            'name': _("Product name"),
            'quantity': _("Quantity"),
            'unit': _("Unit"),
            'price': _("Price"),
            'discount': _("Discount (%)"),
            'description': _("Description"),
            'ignore': _("Do not use"),
        }

    @api.model
    def _myndaris_paste_copied_titles(self):
        names = self._myndaris_paste_kind_names()
        return [names[kind] for kind in COPIED_KINDS]

    def _myndaris_paste_read_source(self, source, options):
        separator = options.get('separator')
        try:
            if source.get('file'):
                encoded = str(source['file'])
                if len(encoded) > paste_table.MAX_FILE * 1.4:
                    raise PasteError('file_too_big')
                content = base64.b64decode(encoded, validate=True)
                return paste_table.read_file(content, source.get('name'), separator, options.get('sheet'))
            return *paste_table.read_text(str(source.get('text') or ''), separator), [], 0
        except binascii.Error as error:
            raise UserError(_("The file is damaged.")) from error
        except PasteError as error:
            messages = {
                'too_long': _("The text is too long. Paste it in several parts."),
                'too_many_rows': _("There are more than %s rows. Paste them in several parts.", paste_table.MAX_ROWS),
                'file_too_big': _("The file is too big. The limit is %s MB.", paste_table.MAX_FILE // 1024 // 1024),
                'bad_format': _("This file cannot be read. Save it as XLSX or CSV, or copy its cells and paste them here."),
                'no_xlsx': _("This Odoo cannot read XLSX files. Save the file as CSV, or copy its cells and paste them here."),
            }
            raise UserError(messages[error.args[0]]) from error

    def _myndaris_paste_has_products(self, texts):
        levels = self._myndaris_paste_lookup(list(dict.fromkeys(text for text in texts if len(text) <= 200)))
        return any(products for level, products in levels.items() if level != 'similar')

    def _myndaris_paste_guess_columns(self, rows, columns):
        """Fill in the columns without a known title, looking at their content and at the products of the database."""
        if not rows:
            return [kind or 'ignore' for kind in columns]
        if columns and {'reference', 'barcode', 'name'} & set(columns) and 'quantity' in columns:
            return [kind or 'ignore' for kind in columns]
        sample = [cell for row in rows[:50] for cell in row if cell and len(cell) <= 200]
        levels = self._myndaris_paste_lookup(list(dict.fromkeys(sample)))
        units = self.env['uom.uom'].search([], limit=500)
        guessed = paste_table.guess_columns(
            rows,
            known_products={text for level in ('remembered', 'reference', 'barcode', 'vendor') for text in levels[level]},
            known_names=set(levels['name']),
            known_units={*paste_table.UNIT_BY_ALIAS, *(simplify(unit.name) for unit in units)},
        )
        if not columns:
            return guessed
        return [kind or (guess if guess not in columns else 'ignore') for kind, guess in zip(columns, guessed, strict=True)]

    @api.model
    def _myndaris_paste_clean_rows(self, rows):
        if not isinstance(rows, list) or len(rows) > paste_table.MAX_ROWS or not all(isinstance(row, dict) for row in rows):
            raise UserError(_("There are more than %s rows. Paste them in several parts.", paste_table.MAX_ROWS))
        result = []
        for position, row in enumerate(rows):
            item = {kind: clean(row.get(kind))[:paste_table.MAX_CELL] for kind in paste_table.KINDS if kind != 'ignore'}
            number = row.get('quantity')
            product_id, index = row.get('product_id'), row.get('index')
            item.update(
                # A number instead of a text is a quantity written in the window
                quantity_number=float(number) if type(number) in (int, float) and math.isfinite(number) else None,
                index=index if type(index) is int else position,
                type=row.get('type') if row.get('type') in ROW_TYPES else '',
                product_id=product_id if type(product_id) is int and 0 < product_id < 2 ** 31 else False,
                unit_id=str(row.get('unit_id') or ''),
                create=row.get('create') is True,
            )
            result.append(item)
        return result

    # ----- Search of the products -----

    @api.model
    def _myndaris_paste_product_texts(self, row):
        """Texts of a row that can identify its product. "[CODE] Name" are two."""
        texts = []
        for kind in ('reference', 'barcode', 'name'):
            text = ' '.join(row[kind].split())
            code = re.match(r'\[([^\]]+)\]\s*(.*)$', text)
            texts += [code[1].strip(), code[2].strip()] if code else [text]
        return [text for text in dict.fromkeys(texts) if text and len(text) <= 200]

    def _myndaris_paste_is_usable(self, product):
        return product.active and product[self._myndaris_paste_settings()['product_ok']] and product.type != 'combo'

    @api.model
    def _myndaris_paste_search_codes(self, records, field, texts, domain):
        """Records with one of these codes, also if they have other capital letters or a space at the end."""
        codes = {f'{code}{end}' for text in texts for code in (text, text.upper(), text.lower()) for end in ('', ' ')}
        if not codes:
            return records
        found = records.search([(field, 'in', list(codes)), *domain], limit=5000)
        known = {clean(record[field]).lower() for record in found}
        # A mix of capital and small letters needs a slower search: first the texts of one word, and without what can only be a name
        others = [
            text for text in texts
            if text.lower() not in known and text.lower() != text.upper() and (' ' not in text or re.search(r'\d', text))]
        others = [escape_psql(text) for text in sorted(others, key=lambda text: ' ' in text)[:500]]
        for start in range(0, len(others), 50):
            part = others[start:start + 50]
            found |= records.search([*['|'] * (len(part) - 1), *((field, '=ilike', code) for code in part), *domain], limit=1000)
        return found

    def _myndaris_paste_lookup(self, texts):
        """Products by each way of finding them: {way: {text in lower case: products}}."""
        settings = self._myndaris_paste_settings()
        Product = self.env['product.product'].with_context(active_test=False)
        company_domain = Product._check_company_domain(self.company_id)

        def search_codes(field, codes):
            found = defaultdict(lambda: Product)
            for product in self._myndaris_paste_search_codes(Product, field, codes, company_domain):
                found[clean(product[field]).lower()] |= product
            return dict(found)

        levels = {
            'remembered': {
                text: product.with_context(active_test=False)
                for text, product in self.env['myndaris.paste.choice']._get_products(self, settings['document'], texts).items()
            },
            'reference': search_codes('default_code', texts),
            'barcode': search_codes('barcode', texts),
            'vendor': self._myndaris_paste_vendor_products(texts),
        }
        # Read together the data of all the products: one by one it is much slower
        everything = Product.browse({product.id for found in levels.values() for products in found.values() for product in products})
        everything.mapped('active')
        everything.product_tmpl_id.mapped('active')
        everything.product_tmpl_id.mapped('taxes_id')
        known = {text for found in levels.values() for text, products in found.items() if any(map(self._myndaris_paste_is_usable, products))}
        pending = [text for text in texts if text.lower() not in known]
        levels['name'] = self._myndaris_paste_lookup_names(pending)
        # Spreadsheets take away the zeros at the beginning of a code. These products are only proposed.
        numbers = {text for text in pending if text.isdigit() and text.lower() not in levels['name']}
        padded = {number.zfill(size): number for number in numbers for size in range(len(number) + 1, 15)}
        padded.update({number.lstrip('0'): number for number in numbers if number.startswith('0') and number.strip('0')})
        similar = defaultdict(lambda: Product)
        for field in ('default_code', 'barcode'):
            for code, products in search_codes(field, padded).items():
                similar[padded[code]] |= products.filtered(self._myndaris_paste_is_usable)
        levels['similar'] = {text: products for text, products in similar.items() if products}
        return levels

    def _myndaris_paste_lookup_names(self, texts):
        """Products by their exact name, also with the values of the variant as in "Chair (White)"."""
        wanted = {text.lower() for text in texts}
        names = list(dict.fromkeys([*texts, *(re.sub(r'\s*\([^()]*\)$', '', text) for text in texts)]))
        found = defaultdict(lambda: self.env['product.product'])
        for lang in dict.fromkeys([get_lang(self.env).code, self.partner_id.lang or get_lang(self.env).code]):
            Product = self.env['product.product'].with_context(active_test=False, lang=lang, display_default_code=False)
            company_domain = Product._check_company_domain(self.company_id)
            products = Product.search([('name', 'in', names), *company_domain], limit=5000) if names else Product
            exact = {product.name for product in products}
            others = [escape_psql(name) for name in names if name not in exact][:300]
            for start in range(0, len(others), 50):
                part = others[start:start + 50]
                domain = ['|'] * (len(part) - 1) + [('name', '=ilike', name) for name in part]
                products |= Product.search([*domain, *company_domain], limit=1000)
            for product in products:
                for name in {clean(product.name).lower(), clean(product.display_name).lower()} & wanted:
                    found[name] |= product.with_context(active_test=False)
        return dict(found)

    def _myndaris_paste_find(self, row, levels):
        """(products, how they were found). Several products mean that the user has to choose."""
        texts = self._myndaris_paste_product_texts(row)
        unusable = self.env['product.product']
        for level in ('remembered', 'reference', 'barcode', 'vendor', 'name', 'similar'):
            for text in texts:
                products = levels[level].get(text.lower()) or self.env['product.product']
                usable = products.filtered(self._myndaris_paste_is_usable)
                unusable |= products
                if usable and level in ('reference', 'barcode'):
                    # The same code can be one product for the company and another one for the vendor
                    for other in texts:
                        usable |= (levels['vendor'].get(other.lower()) or usable).filtered(self._myndaris_paste_is_usable)
                if usable:
                    return usable, level
        return unusable[:1], 'unusable'

    # ----- Evaluation of the rows -----

    def _myndaris_paste_evaluate(self, rows, options):
        """What each row will be. The results have records and, for products, a line in memory with its prices."""
        order = self.with_company(self.company_id)
        searched = [row for row in rows if row['type'] in ('', 'product') and not row['product_id'] and not row['create']]
        quantities = defaultdict(float)
        settings = order._myndaris_paste_settings()
        for line in order.order_line.filtered('product_id'):
            quantities[line.product_id.id] += line[settings['quantity']]
        common = {
            'levels': order._myndaris_paste_lookup(list(dict.fromkeys(
                text for row in searched for text in order._myndaris_paste_product_texts(row)))),
            'virtual_order': order.new(origin=order),
            'quantities': quantities,
            'decimal': ',' if options.get('decimal') == ',' else '.',
            'is_certain': options.get('is_certain') is True,
            'use_prices': options.get('use_prices') is True,
            'has_quantities': options.get('has_quantities') is not False,
            'is_email': options.get('is_email') is True,
            'is_copied': options.get('is_copied') is True,
            'currencies': order._myndaris_paste_currencies(),
            'can_create': order._myndaris_paste_can_create(),
            'unit_names': {},
        }
        results = [order._myndaris_paste_row(row, common) for row in rows]
        if options.get('merge') is True:
            order._myndaris_paste_merge(results)
        for result in results:
            order._myndaris_paste_price(result, common)
        return results

    @api.model
    def _myndaris_paste_can_create(self):
        return self.env['product.product'].has_access('create') and self.env['product.template'].has_access('create')

    @api.model
    def _myndaris_paste_say(self, result, level, text):
        result['messages'].append({'level': level, 'text': text})
        result['state'] = max(result['state'], level, key=LEVELS.index)

    def _myndaris_paste_row(self, row, common):
        """Product, quantity, unit and price of a row, before knowing the prices of Odoo."""
        Product = self.env['product.product']
        result = {
            'index': row['index'], 'type': row['type'] or 'product', 'state': 'ready', 'messages': [], 'row': row, 'by': '', 'line': None,
            'product': Product, 'candidates': Product, 'create': False, 'can_create': False, 'merged_into': False,
            'quantity': 0.0, 'unit': '', 'units': [], 'price': None, 'discount': None, 'pasted_price': None, 'text': '', 'key': '',
            'no_quantity': False,
        }
        say = self._myndaris_paste_say
        full_text = ' '.join(dict.fromkeys(filter(None, (row[kind] for kind in ('reference', 'barcode', 'name', 'description')))))
        result['text'] = ' '.join(full_text.split())
        if result['type'] == 'skip':
            return result
        if result['type'] == 'product':
            if row['type'] or not self._myndaris_paste_row_copied_text(result, common):
                self._myndaris_paste_row_product(result, common)
            if not row['type'] and not result['create'] and result['type'] == 'product':
                self._myndaris_paste_row_not_ordered(result, common)
        if result['type'] in ('section', 'note'):
            if result['type'] == 'note' or common['is_copied']:
                result['text'] = full_text
            if not full_text:
                say(result, 'problem', _("This row has no text."))
            return result
        if result['type'] == 'skip':
            return result
        if not result['product'] and not result['create'] and not result['candidates'] and result['state'] != 'problem':
            result['can_create'] = common['can_create']
            say(result, 'problem', self._myndaris_paste_missing_message(row))
        self._myndaris_paste_row_numbers(result, common)
        return result

    @api.model
    def _myndaris_paste_missing_message(self, row):
        if any(re.fullmatch(r'\d(?:[.,]\d+)?E\+\d+', text, re.I) for text in self._myndaris_paste_product_texts(row)):
            return _("The spreadsheet has shortened this code. Format that column as text or make it wider, and copy it again.")
        return _("Product not found.")

    def _myndaris_paste_row_product(self, result, common):
        """Find the product of a row."""
        row, say = result['row'], self._myndaris_paste_say
        settings = self._myndaris_paste_settings()
        if row['create']:
            result['create'] = common['can_create'] and bool(self._myndaris_paste_product_texts(row))
            if result['create']:
                return
        if row['product_id']:
            Product = self.env['product.product'].with_context(active_test=False)
            products, level = Product.search([('id', '=', row['product_id']), *Product._check_company_domain(self.company_id)]), 'chosen'
            if not any(map(self._myndaris_paste_is_usable, products)):
                level = 'unusable'
        else:
            products, level = self._myndaris_paste_find(row, common['levels'])
        if not products:
            return
        if level == 'unusable':
            if not products.active:
                message = _("%s is archived.", products.display_name)
            elif products.type == 'combo':
                message = _("%s is a combo: add it from the document, to choose its products.", products.display_name)
            else:
                message = settings['not_ok_message'] % products.display_name
            say(result, 'problem', message)
        elif len(products) > 1 or level == 'similar':
            result['candidates'] = products.with_context(active_test=True)[:20]
            say(result, 'problem', _("Is it this one? The zeros at the beginning are different.") if level == 'similar'
                else _("There are several products. Choose one."))
        else:
            result['product'] = products.with_context(active_test=True)
            result['by'] = level

    def _myndaris_paste_row_copied_text(self, result, common):
        """In the lines copied from a document, the rows with only one text are its sections and its notes."""
        row = result['row']
        if not common['is_copied'] or not result['text'] or any(row[kind] for kind in ('reference', 'barcode', 'quantity', 'price')):
            return False
        self._myndaris_paste_make_text(result, is_note=not row['name'])
        return True

    @api.model
    def _myndaris_paste_make_text(self, result, is_note):
        result['type'] = 'note' if is_note else 'section'
        self._myndaris_paste_say(result, 'info', _("There is no product or quantity: it will be a note.") if is_note
            else _("There is no product or quantity: it will be a title."))

    def _myndaris_paste_row_not_ordered(self, result, common):
        """Rows that are not added unless the user wants it: the ones without product and, in a list with quantities, without quantity."""
        row, text, say = result['row'], result['text'], self._myndaris_paste_say
        is_unknown = not result['product'] and not result['candidates'] and result['state'] != 'problem'
        if is_unknown and not text:
            result['type'] = 'skip'
            say(result, 'warning', _("There is no product in this row."))
        elif is_unknown and not row['quantity'] and not (row['reference'] and row['name']) and paste_table.is_total(text):
            result['type'] = 'skip'
            say(result, 'info', _("It looks like a total."))
        elif is_unknown and not row['quantity'] and common['is_email']:
            result['type'] = 'skip'
            say(result, 'warning', _("There is no product or quantity: it is skipped."))
        elif not common['has_quantities'] or row['quantity_number'] is not None:
            return
        elif is_unknown and not row['quantity'] and not row['price'] and self._myndaris_paste_is_title(row):
            has_breaks = any('\n' in row[kind] for kind in ('reference', 'name', 'description'))
            self._myndaris_paste_make_text(result, is_note=len(text) > 60 or has_breaks or not (row['reference'] or row['name']))
        elif (not common['is_email'] and not row['quantity']) or parse_number(row['quantity'], common['decimal'])[0] == 0:
            Product = self.env['product.product']
            result.update(type='skip', state='ready', messages=[], product=Product, candidates=Product, by='', no_quantity=not row['quantity'])
            if is_unknown:
                say(result, 'warning', self._myndaris_paste_missing_message(row))
            say(result, 'info', _("The quantity is 0: it is skipped.") if row['quantity'] else _("Without quantity: it is skipped."))

    @api.model
    def _myndaris_paste_is_title(self, row):
        """Whether a row without product can be a text between the lines. With a reference, it is a product that is missing."""
        if row['barcode'] or (row['reference'] and row['name']):
            return False
        if row['reference']:
            return not paste_table.is_code(row['reference'])
        return ' ' in row['name'] or not re.search(r'\d', row['name'])

    @api.model
    def _myndaris_paste_currencies(self):
        """Currencies by their code and by their symbol, in capital letters."""
        found = defaultdict(lambda: self.env['res.currency'])
        for currency in self.env['res.currency'].with_context(active_test=False).search([]):
            for mark in {currency.name, currency.symbol} - {False}:
                found[mark.upper()] |= currency
        return dict(found)

    def _myndaris_paste_other_currency(self, before, after, common):
        """Currency written next to a price, when it is not the one of the document."""
        for mark in (before, after.split('/')[0]):
            mark = mark.strip(' .').upper()
            currencies = common['currencies'].get('USD' if mark == 'US$' else mark)
            if currencies and paste_table.is_currency(mark) and self.currency_id not in currencies:
                return currencies.name if len(currencies) == 1 else mark
        return ''

    def _myndaris_paste_row_numbers(self, result, common):
        """Quantity, unit, price and discount of a row with product."""
        row, say, product = result['row'], self._myndaris_paste_say, result['product']
        quantity, doubtful, before, after = 1.0, False, '', ''
        if row['quantity_number'] is not None:
            quantity = row['quantity_number']
        elif row['quantity']:
            quantity, doubtful, before, after = parse_number(row['quantity'], common['decimal'])
            if quantity is None or before.lower() not in ('', 'x', '×'):
                quantity = 0.0
                say(result, 'problem', _("The quantity “%s” is not a number.", row['quantity']))
        else:
            say(result, 'warning', _("Without quantity: 1 is used."))
        quantity = round(quantity, self.env['decimal.precision'].precision_get(self._myndaris_paste_settings()['unit_precision']))
        result['quantity'] = quantity
        if doubtful and not common['is_certain']:
            say(result, 'warning', _("“%(text)s” is read as %(number)s.", text=row['quantity'], number=self._myndaris_paste_number_text(quantity)))
        if result['state'] != 'problem' and quantity <= 0:
            say(result, 'warning', _("The quantity is not positive."))
        elif quantity >= LARGE_QUANTITY:
            say(result, 'warning', _("It is a very large quantity."))
        self._myndaris_paste_row_prices(result, common)
        unit_text = row['unit'] or ('' if after.lower() in ('x', '×', '*') else after)
        if result['create']:
            say(result, 'info', _("It will be created as a new product."))
            if not result['price']:
                say(result, 'warning', _("The new product will have no price."))
            result['key'] = '|'.join(map(str, (
                'new', *self._myndaris_paste_product_texts(row), unit_text, result['price'], result['discount'], row['description']))).lower()
            return
        if not product:
            return
        result['line'] = line = self._myndaris_paste_new_line(common['virtual_order'], product)
        result['units'] = self._myndaris_paste_units(line)
        known_units = {unit['id'] for unit in result['units']}
        if row['unit_id'] in known_units:
            result['unit'] = row['unit_id']
        elif unit_text:
            result['unit'] = self._myndaris_paste_find_unit(unit_text, result['units'], common)
            if not result['unit']:
                say(result, 'problem', _("“%s” is not a unit of this product. Choose its unit.", unit_text))
        else:
            result['unit'] = self._myndaris_paste_line_unit(line)
        unit = self.env.ref('uom.product_uom_unit', raise_if_not_found=False)
        if unit and result['unit'] == str(unit.id) and quantity != int(quantity):
            say(result, 'warning', _("It is not a whole number."))
        if product.id in common['quantities']:
            say(result, 'info', _("It is already in this document. Quantity: %s", self._myndaris_paste_number_text(common['quantities'][product.id])))
        notice = self._myndaris_paste_product_notice(product)
        if notice:
            say(result, *notice)
        if any(attribute.attribute_id.create_variant == 'no_variant' and len(attribute.value_ids) > 1 for attribute in product.attribute_line_ids):
            say(result, 'warning', _("This product has options to choose. Choose them in the line after adding it."))
        result['key'] = f"{product.id}|{result['unit']}|{result['price']}|{result['discount']}|{row['description']}"

    def _myndaris_paste_row_prices(self, result, common):
        """Price and discount of the list, if they are going to be used."""
        row, say = result['row'], self._myndaris_paste_say
        if not common['use_prices'] and not result['create'] and not row.get('is_new'):
            # Only shown next to the price of Odoo
            number, _doubtful, before, after = parse_number(row['price'], common['decimal'])
            result['pasted_price'] = None if self._myndaris_paste_other_currency(before, after, common) else number
            return
        for kind in ('price', 'discount'):
            if not row[kind]:
                continue
            number, doubtful, before, after = parse_number(row[kind], common['decimal'])
            if number is None or (before and not paste_table.is_currency(before)):
                say(result, 'warning', _("The price “%s” is not a number: it is not used.", row[kind]) if kind == 'price'
                    else _("The discount “%s” is not a number: it is not used.", row[kind]))
                continue
            if kind == 'discount' and not 0 <= number <= 100:
                say(result, 'warning', _("The discount “%s” is not between 0 and 100: it is not used.", row[kind]))
                continue
            result[kind] = number
            other_currency = kind == 'price' and self._myndaris_paste_other_currency(before, after, common)
            if other_currency:
                say(result, 'warning', _(
                    "The price is in %(price_currency)s and this document is in %(currency)s.",
                    price_currency=other_currency, currency=self.currency_id.name))
            if doubtful and not common['is_certain']:
                say(result, 'warning', _("“%(text)s” is read as %(number)s.", text=row[kind], number=self._myndaris_paste_number_text(number)))
        if result['price'] is not None and result['price'] <= 0:
            say(result, 'warning', _("The price is not positive."))

    def _myndaris_paste_number_text(self, number):
        return formatLang(self.env, number, digits=6).rstrip('0').rstrip(get_lang(self.env).decimal_point)

    def _myndaris_paste_units(self, line):
        """Units and packagings that the line admits, if the user works with them."""
        settings = self._myndaris_paste_settings()
        unit, product = line[settings['unit']]._origin, line.product_id._origin
        uoms = unit | unit.category_id.uom_ids if self.env.user.has_group('uom.group_uom') else unit
        units = [{'id': str(uom.id), 'name': uom.name, 'record': uom} for uom in uoms]
        if self.env.user.has_group('product.group_stock_packaging'):
            units += [
                {'id': f'pack-{pack.id}', 'name': pack.name, 'record': pack} for pack in product.packaging_ids
                if pack[settings['packaging_ok']] and pack.qty > 0 and pack.company_id <= self.company_id]
        return units

    def _myndaris_paste_line_unit(self, line):
        return str(line[self._myndaris_paste_settings()['unit']]._origin.id or '')

    def _myndaris_paste_set_unit(self, line, unit, quantity):
        """Put the quantity and the unit in a line in memory."""
        settings, record = self._myndaris_paste_settings(), unit['record']
        if record._name == 'product.packaging':
            line[settings['unit']] = record.product_uom_id
            line[settings['quantity']] = quantity * record.qty
            line.product_packaging_id = record
        else:
            line[settings['unit']] = record
            line[settings['quantity']] = quantity

    def _myndaris_paste_find_unit(self, text, units, common):
        """Unit of a product with that name or one of its usual abbreviations."""
        text = simplify(text)
        names = common['unit_names']
        for unit in units:
            record = unit['record']
            if record not in names:
                langs = {get_lang(self.env).code, self.partner_id.lang or 'en_US', 'en_US'}
                names[record] = {simplify(record.with_context(lang=lang).name) for lang in langs}
            if text in names[record]:
                return unit['id']
        alias = self.env.ref(f'uom.{paste_table.UNIT_BY_ALIAS[text]}', raise_if_not_found=False) if text in paste_table.UNIT_BY_ALIAS else None
        return next((unit['id'] for unit in units if alias and unit['record'] == alias), '')

    def _myndaris_paste_merge(self, results):
        """Add up the rows with the same product, unit, price and description in the first one."""
        first_by_key = {}
        for result in results:
            if result['type'] != 'product' or result['state'] == 'problem' or not result['key']:
                continue
            first = first_by_key.setdefault(result['key'], result)
            if first is not result:
                first['quantity'] += result['quantity']
                first.setdefault('merged', []).append(str(result['index'] + 1))
                result.update(type='merged', line=None, merged_into=first['index'], state='ready', messages=[])
        for result in first_by_key.values():
            if result.get('merged'):
                self._myndaris_paste_say(result, 'info', _("Added up with the rows: %s", ", ".join(result['merged'])))

    def _myndaris_paste_price(self, result, common):
        """Put the quantity and the prices in the line in memory, which calculates the rest."""
        line, settings = result['line'], self._myndaris_paste_settings()
        result.update(unit_price=0.0, line_discount=0.0, subtotal=0.0, odoo_price=0.0)
        if result['create'] and result['type'] == 'product':
            price, discount = result['price'] or 0.0, result['discount'] or 0.0
            result.update(unit_price=price, line_discount=discount, subtotal=price * (1 - discount / 100) * result['quantity'])
        if line is None or not result['unit']:
            return
        unit = next(unit for unit in result['units'] if unit['id'] == result['unit'])
        self._myndaris_paste_set_unit(line, unit, result['quantity'])
        # The lines have the price of a unit, also when they are sold in packagings
        size = unit['record'].qty if unit['record']._name == 'product.packaging' else 1
        odoo_price = result['odoo_price'] = line.price_unit
        if result['price'] is not None:
            price, discount = result['price'] / size, result['discount'] or 0.0
            if discount and not self._myndaris_paste_has_discounts():
                price, discount = price * (1 - discount / 100), 0.0
            line.price_unit = price
            line.discount = discount
            if odoo_price and not 0.5 <= price * (1 - discount / 100) / odoo_price <= 2:
                self._myndaris_paste_say(
                    result, 'warning', _("Very different from the price in Odoo: %s", self._myndaris_paste_money_text(odoo_price * size)))
        elif result['discount'] is not None:
            if self._myndaris_paste_has_discounts():
                line.discount = result['discount']
            else:
                line.price_unit = odoo_price * (1 - result['discount'] / 100)
        elif not odoo_price:
            self._myndaris_paste_say(result, 'warning', _("This product has no price in Odoo."))
        result.update(unit_price=line.price_unit * size, line_discount=line.discount, subtotal=line.price_subtotal)

    def _myndaris_paste_money_text(self, amount):
        return self.currency_id.format(amount)

    def _myndaris_paste_result_data(self, result):
        """What the window needs to show a row."""
        found_by = {
            'remembered': _("Remembered for this contact"),
            'reference': _("Found by its reference"),
            'barcode': _("Found by its barcode"),
            'vendor': _("Found by the vendor's code"),
            'name': _("Found by its name"),
            'chosen': _("Chosen by you"),
        }
        return {
            **{name: result[name] for name in (
                'index', 'type', 'state', 'messages', 'create', 'can_create', 'merged_into', 'quantity', 'unit', 'text', 'key',
                'unit_price', 'subtotal', 'pasted_price', 'no_quantity')},
            'discount': result['line_discount'],
            'by': found_by.get(result['by'], ''),
            'product': {'id': result['product'].id, 'name': result['product'].display_name} if result['product'] else False,
            'candidates': [{'id': product.id, 'name': product.display_name} for product in result['candidates']],
            'units': [{'id': unit['id'], 'name': unit['name']} for unit in result['units']],
        }

    # ----- New products -----

    def _myndaris_paste_create_products(self, rows, options):
        """Create the products of the rows that ask for it, once for each one, and choose them in their rows."""
        pending = defaultdict(list)
        for row in rows:
            if row['create'] and row['type'] in ('', 'product'):
                pending['|'.join(self._myndaris_paste_product_texts(row)).lower()].append(row)
        pending.pop('', None)
        if not pending:
            return 0
        if not self._myndaris_paste_can_create():
            raise UserError(_("You do not have permission to create products."))
        decimal = ',' if options.get('decimal') == ',' else '.'
        products = self.env['product.product'].with_company(self.company_id).create(
            [self._myndaris_paste_product_values(group[0], decimal) for group in pending.values()])
        for product, group in zip(products, pending.values(), strict=True):
            for row in group:
                row.update(product_id=product.id, create=False, is_new=True)
        return len(products)

    def _myndaris_paste_product_values(self, row, decimal):
        code = re.match(r'\[([^\]]+)\]\s*(.+)$', row['name'])
        name = ' '.join((code[2] if code else row['name']).split())
        # With only one column, the name of the product can be in the place of the reference
        reference = row['reference'] if name or paste_table.is_code(row['reference']) else ''
        values = {
            'name': name or row['reference'] or row['barcode'],
            'default_code': reference or (code[1] if code else False),
            'barcode': row['barcode'] or False,
        }
        unit_text = row['unit'] or parse_number(row['quantity'], decimal)[3]
        if unit_text:
            units = [{'id': str(uom.id), 'name': uom.name, 'record': uom} for uom in self.env['uom.uom'].search([], limit=500)]
            unit_id = self._myndaris_paste_find_unit(unit_text, units, {'unit_names': {}})
            if unit_id:
                values['uom_id'] = int(unit_id)
        return values

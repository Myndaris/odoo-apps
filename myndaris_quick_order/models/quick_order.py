import math
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.fields import Domain
from odoo.tools import format_date, html2plaintext

from ..tools import MAX_QUANTITY, read_quantity

MAX_TEXT_LENGTH = 200
# Products offered when a reference belongs to several of them.
MAX_CHOICES = 20
MAX_SUGGESTIONS = 8
MAX_USUAL_PRODUCTS = 24
# Past order lines that are read to find the usual products.
MAX_PAST_LINES = 1000
SEARCH_BATCH = 100


class QuickOrder(models.AbstractModel):
    """ What the quick order page knows about the products, always for the visitor and the website of the request.

    Nothing received from the browser is trusted: products, quantities and prices are worked out again here every time.
    """
    _name = 'myndaris.quick.order'
    _description = "Quick Order Form"

    # === PRODUCTS === #

    @api.model
    def _get_product_domain(self, website):
        """ Return the domain of the products that the page may show. Employees see the same ones as the visitors. """
        domain = Domain(website.sale_product_domain()) & Domain('is_published', '=', True)
        categories = website.sudo().myndaris_quick_order_category_ids
        if categories:
            domain &= Domain('public_categ_ids', 'child_of', categories.ids)
        return domain

    @api.model
    def _search_products(self, website, domain, **kwargs):
        return self.env['product.product'].search(self._get_product_domain(website) & Domain(domain), **kwargs)

    @api.model
    def _find_products(self, website, texts):
        """ Find the products of several references, barcodes or exact names.

        :return: a dictionary with the products, the unit and the kind of match of each text that was found
        """
        found = {}
        # Exactly as written, or in capital or small letters: these searches use the indexes of the database.
        for fname in ('default_code', 'barcode'):
            missing = {text for text in texts if text not in found}
            spellings = {spelling for text in missing for spelling in (text, text.upper(), text.lower())}
            if spellings:
                products = self._search_products(website, [(fname, 'in', list(spellings))])
                self._add_matches(found, missing, products, fname)
        self._add_packaging_matches(website, found, {text for text in texts if text not in found})
        for fname in ('default_code', 'name'):
            missing = [text for text in texts if text not in found]
            for start in range(0, len(missing), SEARCH_BATCH):
                batch = missing[start:start + SEARCH_BATCH]
                domain = Domain.OR(Domain(fname, '=ilike', self._escape_like(text)) for text in batch)
                if fname == 'name':
                    domain = Domain('product_tmpl_id', 'any', domain)
                self._add_matches(found, batch, self._search_products(website, domain), fname)
        return found

    @api.model
    def _escape_like(self, text):
        return text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')

    @api.model
    def _add_matches(self, found, texts, products, fname):
        by_value = defaultdict(self.env['product.product'].browse)
        for product in products:
            by_value[(product[fname] or '').strip().casefold()] |= product
        for text in texts:
            if matches := by_value.get(text.casefold()):
                found[text] = {'products': matches, 'uom_id': False, 'match': fname}

    @api.model
    def _add_packaging_matches(self, website, found, texts):
        """ The barcode of a packaging means its product in that unit. """
        if not texts:
            return
        # sudo: visitors cannot read the packagings. Only those of the products that they can see are used.
        packagings = self.env['product.uom'].sudo().search([('barcode', 'in', list(texts))])
        products = self._search_products(website, [('id', 'in', packagings.product_id.ids)])
        for packaging in packagings:
            product = products.filtered(lambda product, packaging=packaging: product.id == packaging.product_id.id)
            if product and packaging.uom_id in self._get_units(product):
                found[packaging.barcode] = {
                    'products': product, 'uom_id': packaging.uom_id.id, 'match': 'barcode'}

    @api.model
    def _get_units(self, product):
        """ Return the units in which the shop sells the product. The first one is used when nobody chooses. """
        # sudo: visitors cannot read the units.
        product = product.sudo()
        template = product.product_tmpl_id
        return template._get_available_uoms() if template._has_multiple_uoms() else product.uom_id

    @api.model
    def _needs_configuration(self, product):
        """ Return whether the customer has to choose or write something in the page of the product. """
        product = product.sudo()
        if product.type == 'combo':
            return True
        if product.product_template_attribute_value_ids.filtered('is_custom'):
            return True
        for line in product.product_tmpl_id.valid_product_template_attribute_line_ids:
            if line.attribute_id.create_variant == 'no_variant':
                values = line.product_template_value_ids._only_active()
                if (
                    len(values) > 1 or line.attribute_id.display_type == 'multi'
                    or any(value.is_custom or value.price_extra for value in values)
                ):
                    return True
        return bool(product.product_template_attribute_value_ids) and not product._is_variant_possible()

    # === LINES === #

    @api.model
    def _get_clean_lines(self, lines, limit):
        """ Keep only what is understood of the lines received from the browser. """
        clean_lines = []
        for line in lines[:limit] if isinstance(lines, list) else []:
            if not isinstance(line, dict):
                continue
            product_id, uom_id = (
                value if isinstance(value, int) and 0 < value < 2 ** 31 else False
                for value in (line.get('product_id'), line.get('uom_id')))
            text = ' '.join(str(line.get('text') or '').split())[:MAX_TEXT_LENGTH]
            if product_id or text:
                clean_lines.append({
                    'key': str(line.get('key') or '')[:20], 'text': text, 'product_id': product_id, 'uom_id': uom_id,
                    'quantity': line.get('quantity')})
        return clean_lines

    @api.model
    def _read_quantity(self, line, language):
        """ Return the quantity to order and, if it is not the written one, what to tell the customer. """
        value = line['quantity']
        if value is None or value == '':
            return 1, False
        if isinstance(value, (int, float)):
            asked, is_doubtful = value, False
        else:
            asked, is_doubtful = read_quantity(value, language.decimal_point, language.thousands_sep)
        if not 0 < (asked or 0) <= MAX_QUANTITY:
            return 1, _("\"%s\" is not a valid quantity, so it is 1 now.", str(value)[:20])
        quantity = math.ceil(asked)
        if quantity != asked:
            return quantity, _(
                "Only whole quantities can be ordered: %(asked)s is now %(quantity)s.",
                asked=str(value)[:20], quantity=quantity)
        if is_doubtful:
            return quantity, _(
                "\"%(asked)s\" has been read as %(quantity)s.", asked=str(value)[:20], quantity=quantity)
        return quantity, False

    @api.model
    def _resolve_lines(self, website, lines):
        """ Find the product, the unit and the quantity of each line, and add up the repeated ones. """
        language = self.env['res.lang']._get_data(code=self.env.lang or 'en_US')
        visible = self._search_products(
            website, [('id', 'in', [line['product_id'] for line in lines if line['product_id']])]).grouped('id')
        found = self._find_products(website, list(dict.fromkeys(
            line['text'] for line in lines if line['text'] and not line['product_id'])))
        # With all of them together, the database is only asked once for the data of the products.
        product_ids = [*visible, *(product_id for match in found.values() for product_id in match['products'].ids)]
        entries = {}
        for line in lines:
            entry = {
                'key': line['key'], 'text': line['text'], 'chosen': bool(line['product_id']), 'match': False,
                'notes': [], 'merged_keys': []}
            if line['product_id']:
                products = visible.get(line['product_id'], self.env['product.product'])
                uom_id = line['uom_id']
            else:
                match = found.get(line['text'], {})
                products = match.get('products', self.env['product.product'])
                uom_id = match.get('uom_id') or line['uom_id']
                entry['match'] = match.get('match', False)
            products = products.with_prefetch(product_ids)
            entry.update(products=products, uom=self.env['uom.uom'])
            if len(products) == 1:
                units = self._get_units(products)
                entry['uom'] = units.filtered(lambda unit, uom_id=uom_id: unit.id == uom_id) or units[:1]
                merge_key = (products.id, entry['uom'].id)
            else:
                merge_key = (line['product_id'], line['text'].casefold())
            entry['quantity'], note = self._read_quantity(line, language)
            if note:
                entry['notes'].append(note)
            first = entries.setdefault(merge_key, entry)
            if first is not entry:
                first.setdefault('parts', [first['quantity']]).append(entry['quantity'])
                first['quantity'] += entry['quantity']
                first['merged_keys'].append(entry['key'])
                first['notes'] += [note for note in entry['notes'] if note not in first['notes']]
        for entry in entries.values():
            entry['asked'] = entry['quantity']
            if parts := entry.get('parts'):
                shown = ' + '.join(map(str, parts)) if len(parts) <= 6 else '…'
                entry['notes'].append(_(
                    "Repeated, so it is added up: %(quantities)s = %(total)s.", quantities=shown,
                    total=entry['quantity']))
        return list(entries.values())

    @api.model
    def _evaluate_lines(self, website, cart, lines):
        """ Work out what the shop answers to each line: its product, its price, its stock and what to correct.

        :param cart: the cart of the visitor, that may be empty. It is not changed.
        """
        entries = self._resolve_lines(website, lines)
        SaleOrder = self.env['sale.order'].sudo()
        order_values = website._prepare_sale_order_values(self.env.user.partner_id.sudo())
        # These orders only live in the memory: the prices are those of the cart because the cart works them out.
        price_order = SaleOrder.new(order_values)
        stock_order = SaleOrder.new(origin=cart) if cart else SaleOrder.new(order_values)
        for entry in entries:
            product = entry['products'] if len(entry['products']) == 1 else self.env['product.product']
            entry.update(product=product, price=False)
            if not entry['products']:
                entry['status'] = 'not_found'
                entry['message'] = (
                    _("This product is no longer available in the shop.") if entry['chosen']
                    else _("Not found. Check it, or write part of the name and press Enter."))
            elif not product:
                entry['status'] = 'choose'
                entry['message'] = _("Several products match. Choose one of them.")
            elif self._needs_configuration(product):
                entry['status'] = 'configure'
                entry['message'] = _("This product has options to choose. Add it from its page.")
            else:
                self._evaluate_product(website, price_order, stock_order, entry)
        return entries

    @api.model
    def _evaluate_product(self, website, price_order, stock_order, entry):
        product, uom = entry['product'], entry['uom']
        quantity = stock_order._myndaris_quick_order_get_allowed(product, uom, entry['quantity'])
        if quantity < 1:
            entry.update(
                status='unavailable',
                message=self._get_out_of_stock_message(product) or _("There is no stock left right now."))
            return
        if quantity < entry['quantity']:
            entry['notes'].append(_(
                "Only %(quantity)s left: the quantity was %(asked)s.", quantity=quantity, asked=entry['quantity']))
        elif quantity > entry['quantity']:
            entry['notes'].append(_(
                "The minimum order is %(quantity)s: the quantity was %(asked)s.", quantity=quantity,
                asked=entry['quantity']))
        entry['quantity'] = quantity
        price = price_order._myndaris_quick_order_get_price(product, uom, quantity)
        if not price:
            entry.update(status='unavailable', message=_("This product cannot be ordered online. See its page."))
            return
        entry.update(status='ok', message=False, price=price)

    # === ANSWERS FOR THE PAGE === #

    @api.model
    def _get_out_of_stock_message(self, product):
        """ Return the message that the shop shows when there is no stock of the product, as plain text. """
        product = product.sudo()
        return html2plaintext(
            'out_of_stock_message' in product._fields and product.out_of_stock_message or '').strip()

    @api.model
    def _get_stock_text(self, website, product, uom):
        """ Return the same information about the stock as the page of the product, or an empty text. """
        product = product.sudo()
        if 'allow_out_of_stock_order' not in product._fields or not product.is_storable:
            return ''
        available = product.uom_id._compute_quantity(
            website._get_product_available_qty(product), uom.sudo(), round=False)
        if available <= 0:
            return self._get_out_of_stock_message(product)
        if product.show_availability and available <= product.available_threshold:
            return _("%(quantity)s %(unit)s in stock", quantity=math.floor(available), unit=uom.sudo().name)
        return ''

    @api.model
    def _get_product_values(self, website, product):
        return {
            'id': product.id,
            'name': product.with_context(display_default_code=False).display_name,
            'reference': product.default_code or '',
            'image': website.image_url(product, 'image_128'),
            'url': self.env['ir.http']._url_for(product.website_url),
        }

    @api.model
    def _get_public_lines(self, website, entries):
        """ Return the lines as the browser receives them. """
        currency = website.currency_id
        lines = []
        for entry in entries:
            product = entry['product']
            line = {
                'key': entry['key'], 'merged_keys': entry['merged_keys'], 'text': entry['text'],
                'status': entry['status'], 'message': entry['message'] or '', 'notes': entry['notes'],
                'match': entry['match'], 'quantity': entry['quantity'], 'amount': 0, 'product': False,
                'result': entry['message'] or (
                    _("Added to the cart: %s.", entry['quantity']) if entry['status'] == 'added'
                    else _("Ready to add: %s.", entry['quantity'])),
            }
            if product:
                uom = entry['uom']
                units = self._get_units(product).sudo()
                line['product'] = self._get_product_values(website, product)
                line['uom_id'] = uom.id
                line['uoms'] = [{'id': unit.id, 'name': unit.name} for unit in units]
                line['stock'] = '' if entry['status'] == 'unavailable' else self._get_stock_text(website, product, uom)
            elif entry['status'] == 'choose':
                line['choices'] = [
                    {'id': choice['id'], 'name': choice['name'], 'reference': choice['reference']}
                    for choice in (
                        self._get_product_values(website, product) for product in entry['products'][:MAX_CHOICES])]
            if price := entry['price']:
                line.update(
                    amount=price['amount'], amount_text=currency.format(price['amount']),
                    price_text=currency.format(price['unit']),
                    list_price_text=currency.format(price['list']) if price['list'] else '')
            lines.append(line)
        return lines

    @api.model
    def _get_suggestions(self, website, text):
        """ Return the products whose reference, barcode, name or variant contains all the words. """
        text = ' '.join(str(text or '').split())[:MAX_TEXT_LENGTH]
        if len(text) < 2:
            return []
        starts = self._escape_like(text) + '%'
        products = self._search_products(
            website, Domain('default_code', '=ilike', starts) | Domain('barcode', '=ilike', starts),
            limit=MAX_SUGGESTIONS, order='default_code, id')
        if len(products) < MAX_SUGGESTIONS:
            domain = Domain('id', 'not in', products.ids)
            for word in text.split()[:6]:
                word = self._escape_like(word)
                domain &= (
                    Domain('default_code', 'ilike', word) | Domain('name', 'ilike', word)
                    | Domain('product_template_attribute_value_ids.name', 'ilike', word))
            products |= self._search_products(website, domain, limit=MAX_SUGGESTIONS - len(products))
        return [self._get_product_values(website, product) for product in products]

    @api.model
    def _get_examples(self, website):
        """ Return some products with their reference, for the help of the empty page. """
        products = self._search_products(website, [('default_code', '!=', False)], limit=12)
        products = products.filtered(lambda product: not self._needs_configuration(product))[:3]
        return [
            {'reference': product.default_code, 'quantity': quantity}
            for product, quantity in zip(products, (10, 4, 25), strict=False)]

    @api.model
    def _get_usual_products(self, website, cart):
        """ Return the products that the customer has ordered more times, with the last quantity and date. """
        user = self.env.user
        if user._is_public() or not self.env['sale.order.line'].has_access('read'):
            return []
        # The access rights of the customer already limit the search to the orders that the portal shows.
        past_lines = self.env['sale.order.line'].search([
            ('order_id.partner_id', 'child_of', user.partner_id.commercial_partner_id.id),
            ('state', '=', 'sale'), ('company_id', '=', website.sudo().company_id.id),
            ('product_id', '!=', False), ('display_type', '=', False), ('product_uom_qty', '>', 0),
        ], order='id desc', limit=MAX_PAST_LINES).sudo()
        visible = set(self._search_products(website, [('id', 'in', past_lines.product_id.ids)]).ids)
        usual = {}
        for line in past_lines.sorted(lambda line: (line.order_id.date_order, line.id), reverse=True):
            product = line.product_id
            if product.id in visible and not (line.is_delivery or line.is_downpayment or line.combo_item_id):
                values = usual.setdefault(product.id, {
                    'orders': set(), 'date': line.order_id.date_order, 'line': line})
                values['orders'].add(line.order_id.id)
        best = sorted(usual.items(), key=lambda item: (len(item[1]['orders']), item[1]['date']), reverse=True)
        lines = []
        for product_id, values in best[:MAX_USUAL_PRODUCTS]:
            line = values['line']
            uom, quantity = line._myndaris_quick_order_get_unit_quantity(
                self._get_units(self.env['product.product'].browse(product_id)))
            lines.append({
                'key': str(product_id), 'text': '', 'product_id': product_id, 'uom_id': uom.id,
                'quantity': max(math.ceil(quantity), 1)})
        result = []
        for line, entry in zip(lines, self._evaluate_lines(website, cart, lines), strict=True):
            if entry['status'] != 'ok':
                continue
            values = usual[line['product_id']]
            result.append({
                **self._get_product_values(website, entry['product']),
                'uom_id': entry['uom'].id, 'quantity': line['quantity'], 'times': len(values['orders']),
                'last_text': _(
                    "Last time: %(quantity)s %(unit)s on %(date)s", quantity=line['quantity'],
                    unit=entry['uom'].sudo().name,
                    date=format_date(self.env, fields.Datetime.context_timestamp(self, values['date']).date())),
                'price_text': website.currency_id.format(entry['price']['unit']),
            })
        return result

    # === CART === #

    @api.model
    def _add_lines_to_cart(self, website, cart, entries):
        """ Add the lines that can be ordered to the cart and say what happened to each one. """
        ready = [entry for entry in entries if entry['status'] == 'ok']
        added = cart._myndaris_quick_order_add([
            (entry['product'], entry['uom'], entry['quantity']) for entry in ready])
        for entry, quantity in zip(ready, added, strict=True):
            if quantity is None:
                entry.update(status='unavailable', message=_("This product cannot be ordered online. See its page."))
            elif quantity <= 0:
                entry.update(status='unavailable', message=_("There is no stock left right now."))
            else:
                if quantity != entry['quantity']:
                    entry['notes'].append(_(
                        "The shop changed the quantity from %(asked)s to %(quantity)s.", asked=entry['quantity'],
                        quantity=int(quantity)))
                entry.update(status='added', quantity=int(quantity))
        return entries

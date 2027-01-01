from odoo import _, fields, http
from odoo.exceptions import UserError
from odoo.http import request

from ..models.website import QUICK_ORDER_URL
from ..tools import parse_lines
from .limits import is_limit_reached

# 1,000 long lines fit easily.
MAX_IMPORT_LENGTH = 200000
MAX_LISTS = 50
MAX_NAME_LENGTH = 80


class QuickOrderController(http.Controller):

    def _get_website(self):
        return request.website

    def _get_cart(self, create=False):
        """ Return the cart of the visitor as the superuser. It can be empty if it does not have to be created. """
        website = self._get_website()
        cart = website.sale_get_order(force_create=create)
        if cart and cart.state != 'draft':
            website.sale_reset()
            cart = website.sale_get_order(force_create=create)
        return cart.sudo()

    def _get_cart_quantity(self, cart):
        # The header of the next pages takes it from the session.
        request.session['website_sale_cart_quantity'] = cart.cart_quantity
        return cart.cart_quantity

    def _get_problem(self, kind, lines=None, signed_in=False):
        """ Return the answer for a visitor that cannot send this request, or nothing if everything is right. """
        website = self._get_website()
        if website._get_myndaris_quick_order_access() != 'allowed' or (signed_in and request.env.user._is_public()):
            return {'error': _("Your session has ended or you cannot use this page any more. Load the page again.")}
        if is_limit_reached(kind):
            return self._get_limit_answer()
        return self._get_lines_problem(lines)

    def _get_lines_problem(self, lines):
        """ Return the answer for a visitor that has already sent too many lines in the last minute. """
        number = len(lines) if isinstance(lines, list) else 0
        number = min(number, self._get_website().myndaris_quick_order_max_lines)
        return self._get_limit_answer() if number and is_limit_reached('lines', number) else None

    def _get_limit_answer(self):
        return {'error': _("There have been too many requests in a short time. Wait a minute and try again.")}

    def _evaluate(self, lines):
        """ Return the lines as the shop understands them, and a notice if there were too many. """
        website = self._get_website()
        quick_order = request.env['myndaris.quick.order']
        limit = website.myndaris_quick_order_max_lines
        entries = quick_order._evaluate_lines(
            website, self._get_cart(), quick_order._get_clean_lines(lines, limit))
        notice = ''
        if isinstance(lines, list) and len(lines) > limit:
            notice = _("Only the first %s lines are used. Place another order with the rest.", limit)
        return entries, notice

    def _get_public_lines(self, entries):
        return request.env['myndaris.quick.order']._get_public_lines(self._get_website(), entries)

    # === PAGE === #

    @http.route(QUICK_ORDER_URL, type='http', auth='public', website=True, sitemap=False)
    def quick_order_page(self):
        website = self._get_website()
        access = website._get_myndaris_quick_order_access()
        if website.myndaris_quick_order_access == 'nobody':
            raise request.not_found()
        if access == 'sign_in':
            return request.redirect(f'/web/login?redirect={QUICK_ORDER_URL}')
        if access == 'refused':
            return request.render('myndaris_quick_order.quick_order_refused_page')
        return request.render('myndaris_quick_order.quick_order_page', {
            'website': website,
            'examples': request.env['myndaris.quick.order']._get_examples(website),
            'max_lines': website.myndaris_quick_order_max_lines,
            'currency': website.currency_id,
            'is_signed_in': not request.env.user._is_public(),
            'storage_key': self._get_storage_key(request.env.user),
            # What somebody writes before signing in is still there afterwards.
            'visitor_storage_key': self._get_storage_key(website.sudo().user_id),
            'tax_text': self._get_tax_text(website),
            'customer_name': '' if request.env.user._is_public() else request.env.user.partner_id.display_name,
            'print_date': fields.Date.context_today(request.env.user),
        })

    def _get_storage_key(self, user):
        """ Return the name of the order that the browser keeps: each customer of the same computer has their own. """
        return f'myndaris_quick_order_{self._get_website().id}_{user.id}'

    def _get_tax_text(self, website):
        if website.show_line_subtotals_tax_selection == 'tax_excluded':
            return _("Taxes and delivery are added at checkout.")
        return _("Taxes included. Delivery is added at checkout.")

    # === PRODUCTS AND CART === #

    @http.route(f'{QUICK_ORDER_URL}/search', type='json', auth='public', methods=['POST'], website=True)
    def quick_order_search(self, text=''):
        if problem := self._get_problem('search'):
            return problem
        return {'products': request.env['myndaris.quick.order']._get_suggestions(self._get_website(), text)}

    @http.route(f'{QUICK_ORDER_URL}/check', type='json', auth='public', methods=['POST'], website=True)
    def quick_order_check(self, lines=None):
        if problem := self._get_problem('check', lines):
            return problem
        entries, notice = self._evaluate(lines)
        return {'lines': self._get_public_lines(entries), 'notice': notice}

    @http.route(f'{QUICK_ORDER_URL}/import', type='json', auth='public', methods=['POST'], website=True)
    def quick_order_import(self, text=''):
        if problem := self._get_problem('import'):
            return problem
        text = str(text or '')
        if len(text) > MAX_IMPORT_LENGTH:
            return {'error': _("The list is too long. Divide it into several ones.")}
        language = request.env['res.lang']._get_data(code=request.env.lang or 'en_US')
        answer = parse_lines(text, language.decimal_point, language.thousands_sep)
        notices = self._read_title(answer)
        lines = answer['lines']
        if problem := self._get_lines_problem(lines):
            return problem
        entries, notice = self._evaluate(lines)
        if not entries:
            return {'error': _(
                "There are no lines to add. Copy two columns: the reference and the quantity.")}
        if not answer['has_quantities']:
            notices.append(_("No column with quantities has been found, so there is 1 of each product."))
        elif answer['doubtful_column']:
            notices.append(_(
                "Several columns have numbers. The quantities are those of column %s.", answer['doubtful_column']))
        is_doubtful = bool(answer['doubtful_column'] or not answer['has_quantities'] or notice)
        return {
            'lines': self._get_public_lines(entries),
            'level': 'warning' if is_doubtful else 'info',
            'title': _("Lines read: %s", len(lines)),
            'notice': ' '.join(filter(None, [*notices, notice])),
            'without_quantity': answer['left_out'],
            'over_limit': max(len(lines) - self._get_website().myndaris_quick_order_max_lines, 0),
        }

    def _read_title(self, answer):
        """ Decide whether the first line of a list has its titles or a product, and return what to tell about it. """
        title = answer['title']
        if not title:
            return []
        if request.env['myndaris.quick.order']._find_products(self._get_website(), [title['text']]):
            answer['lines'].insert(0, title)
            return []
        return [_("The first line has been read as the titles: %s.", title['text'])]

    @http.route(f'{QUICK_ORDER_URL}/add', type='json', auth='public', methods=['POST'], website=True)
    def quick_order_add(self, lines=None):
        if problem := self._get_problem('cart', lines):
            return problem
        website = self._get_website()
        entries, notice = self._evaluate(lines)
        cart = self._get_cart()
        if any(entry['status'] == 'ok' for entry in entries):
            cart = self._get_cart(create=True)
            try:
                request.env['myndaris.quick.order']._add_lines_to_cart(website, cart, entries)
            except UserError as error:
                return {'error': str(error)}
        added = len([entry for entry in entries if entry['status'] == 'added'])
        return {
            'lines': self._get_public_lines(entries),
            'title': (
                _("Products added to the cart: %s", added) if added
                else _("Nothing has been added to the cart. Review the lines of the form.")),
            'notice': notice,
            'added': added,
            'cart_quantity': self._get_cart_quantity(cart),
        }

    # === SIGNED-IN CUSTOMERS === #

    @http.route(f'{QUICK_ORDER_URL}/customer', type='json', auth='public', methods=['POST'], website=True)
    def quick_order_customer(self):
        """ Return the products that the customer usually buys and their saved lists. """
        if problem := self._get_problem('list', signed_in=True):
            return problem
        website = self._get_website()
        return {
            'products': request.env['myndaris.quick.order']._get_usual_products(website, self._get_cart()),
            **self._get_lists(),
        }

    def _get_lists(self):
        OrderList = request.env['myndaris.quick.order.list']
        lists = OrderList.search(OrderList._get_customer_domain(self._get_website()))
        # sudo: customers cannot read their company or their colleagues.
        partner = request.env.user.partner_id.sudo()
        return {
            'lists': lists._get_shop_values(),
            'can_share': partner.commercial_partner_id != partner or partner.is_company or bool(partner.child_ids),
        }

    def _get_own_list(self, domain):
        """ Return one of the lists that belong to the customer, ready to be changed: they can only read them. """
        return request.env['myndaris.quick.order.list'].search([
            ('partner_id', '=', request.env.user.partner_id.id), ('website_id', '=', self._get_website().id), *domain,
        ], limit=1).sudo()

    def _get_list_name(self, name):
        return ' '.join(str(name or '').split())[:MAX_NAME_LENGTH]

    @http.route(f'{QUICK_ORDER_URL}/list/save', type='json', auth='public', methods=['POST'], website=True)
    def quick_order_list_save(self, name='', lines=None, is_shared=False, replace=False):
        if problem := self._get_problem('list', lines, signed_in=True):
            return problem
        name = self._get_list_name(name)
        if not name:
            return {'error': _("Write a name for the list.")}
        entries, notice = self._evaluate(lines)
        commands = [fields.Command.create({
            'sequence': sequence, 'product_id': entry['product'].id, 'quantity': entry['asked'],
            'name': entry['product'].display_name,
        }) for sequence, entry in enumerate(entries) if entry['status'] in ('ok', 'unavailable')]
        if not commands:
            return {'error': _("There are no products to save yet.")}
        order_list = self._get_own_list([
            ('name', '=ilike', request.env['myndaris.quick.order']._escape_like(name))])
        if order_list and not replace:
            return {'exists': True}
        values = {
            # To replace a shared list does not take it away from the colleagues.
            'name': name, 'is_shared': bool(is_shared) or order_list.is_shared, 'line_ids': commands,
            'last_used_date': fields.Date.context_today(request.env.user)}
        if order_list:
            order_list.line_ids.unlink()
            order_list.write(values)
        else:
            partner = request.env.user.partner_id
            OrderList = request.env['myndaris.quick.order.list'].sudo()
            if OrderList.search_count([('partner_id', '=', partner.id)]) >= MAX_LISTS:
                return {'error': _("You already have %s lists. Delete one of them first.", MAX_LISTS)}
            OrderList.create({**values, 'partner_id': partner.id, 'website_id': self._get_website().id})
        return {**self._get_lists(), 'notice': notice}

    @http.route(f'{QUICK_ORDER_URL}/list/open', type='json', auth='public', methods=['POST'], website=True)
    def quick_order_list_open(self, list_id=None):
        if problem := self._get_problem('list', signed_in=True):
            return problem
        OrderList = request.env['myndaris.quick.order.list']
        order_list = OrderList.search([
            ('id', '=', self._get_id(list_id)), *OrderList._get_customer_domain(self._get_website())]).sudo()
        if not order_list:
            return self._get_missing_list()
        lines = [{
            'text': line.name, 'product_id': line.product_id.id, 'quantity': line.quantity,
        } for line in order_list.line_ids]
        if problem := self._get_lines_problem(lines):
            return problem
        order_list.last_used_date = fields.Date.context_today(request.env.user)
        entries, notice = self._evaluate(lines)
        return {'lines': self._get_public_lines(entries), 'notice': notice}

    @http.route(f'{QUICK_ORDER_URL}/list/change', type='json', auth='public', methods=['POST'], website=True)
    def quick_order_list_change(self, list_id=None, name=None, is_shared=None):
        if problem := self._get_problem('list', signed_in=True):
            return problem
        order_list = self._get_own_list([('id', '=', self._get_id(list_id))])
        if not order_list:
            return self._get_missing_list()
        if name is not None:
            name = self._get_list_name(name)
            if not name:
                return {'error': _("Write a name for the list.")}
            order_list.name = name
        if is_shared is not None:
            order_list.is_shared = bool(is_shared)
        return self._get_lists()

    @http.route(f'{QUICK_ORDER_URL}/list/delete', type='json', auth='public', methods=['POST'], website=True)
    def quick_order_list_delete(self, list_id=None):
        if problem := self._get_problem('list', signed_in=True):
            return problem
        self._get_own_list([('id', '=', self._get_id(list_id))]).unlink()
        return self._get_lists()

    def _get_id(self, value):
        return value if isinstance(value, int) and 0 < value < 2 ** 31 else 0

    def _get_missing_list(self):
        return {'error': _("This list does not exist any more, or it is not shared with you.")}

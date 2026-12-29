import re
import threading
import time

from odoo import _, http
from odoo.exceptions import AccessError, MissingError
from odoo.http import request
from odoo.tools import email_normalize
from odoo.tools.date_utils import all_timezones

from odoo.addons.portal.controllers.portal import CustomerPortal

# The form is public: limit how many statements one visitor (IP address) can confirm per hour.
MAX_PER_VISITOR_HOUR = 20
# Times of the last statements by database and IP address. They are only kept in the memory of the
# server process, during one hour: the addresses are never stored.
_recent_statements = {}
_recent_statements_lock = threading.Lock()

FIELD_MAX_LENGTH = {
    'customer_name': 80,
    'email': 254,
    'order_reference': 64,
    'details': 2000,
}

# A dot followed by a word, as in a web address. The other characters are dots for browsers too.
DOMAIN_DOT_RE = re.compile(r'([.\u3002\uff0e\uff61])(?=[^\W\d_]{2})')
# No name has so many digits: it is a phone number.
MAX_NAME_DIGITS = 6


class WithdrawalPortal(CustomerPortal):

    # === ROUTES === #

    @http.route(
        '/withdrawal', type='http', auth='public', methods=['GET', 'POST'], website=True,
        sitemap=False)
    def withdrawal_form(self, **post):
        """Step 1: the withdrawal statement. The POST only brings back the data to correct it."""
        self._withdrawal_check_enabled()
        if request.httprequest.method == 'POST':
            values = self._withdrawal_clean_values(post)
            order_sudo = self._withdrawal_get_accessible_order(post)
        else:
            values = {}
            order_sudo = request.env['sale.order'].sudo()
        return self._withdrawal_render_form(values, order_sudo, post.get('access_token'))

    @http.route(
        '/my/orders/<int:order_id>/withdraw', type='http', auth='public', methods=['GET'],
        website=True, sitemap=False)
    def withdrawal_order_form(self, order_id, access_token=None, **kwargs):
        """Step 1 from the page of an order: the contract is already identified."""
        self._withdrawal_check_enabled()
        try:
            order_sudo = self._document_check_access('sale.order', order_id, access_token=access_token)
        except (AccessError, MissingError):
            return request.redirect('/withdrawal')
        if not order_sudo._is_withdrawal_available():
            return request.redirect(order_sudo.get_portal_url())
        return self._withdrawal_render_form({}, order_sudo, access_token)

    @http.route(
        '/withdrawal/review', type='http', auth='public', methods=['GET', 'POST'], website=True,
        sitemap=False)
    def withdrawal_review(self, **post):
        """Step 2: the customer checks the statement and confirms it."""
        self._withdrawal_check_enabled()
        if request.httprequest.method != 'POST':
            return request.redirect('/withdrawal')
        values, order_sudo, trusted, errors = self._withdrawal_validate(post)
        if errors:
            return self._withdrawal_render_form(
                values, order_sudo if trusted else order_sudo.browse(), post.get('access_token'), errors)
        return request.render('myndaris_withdrawal_button.withdrawal_review', {
            'values': values,
            # Never tell a visitor whether the number and the email address match an order.
            'withdrawal_order_id': order_sudo.id if trusted else False,
            'access_token': post.get('access_token') if trusted else False,
            # Warn the customer who has access to the order and gives another email address.
            'is_other_email': trusted and not order_sudo._has_withdrawal_email(values['email']),
            'has_order_email': trusted and bool(order_sudo._get_withdrawal_email()),
        })

    @http.route(
        '/withdrawal/submit', type='http', auth='public', methods=['GET', 'POST'], website=True,
        sitemap=False)
    def withdrawal_submit(self, **post):
        """Register the confirmed statement."""
        self._withdrawal_check_enabled()
        if request.httprequest.method != 'POST':
            return request.redirect('/withdrawal')
        # The data comes back from the browser: check all of it again.
        values, order_sudo, trusted, errors = self._withdrawal_validate(post)
        # This limit is the same whether an order was found or not, so it does not tell which.
        if not errors and self._withdrawal_is_limit_reached():
            errors['common'] = _(
                "We have received too many requests from your connection in a short time. "
                "Please try again in an hour, or contact us directly to withdraw from your contract.")
        if errors:
            return self._withdrawal_render_form(
                values, order_sudo if trusted else order_sudo.browse(), post.get('access_token'), errors)
        # sudo: visitors and portal users have no access at all to the withdrawal requests.
        withdrawal_sudo = request.env['myndaris.withdrawal.request'].sudo()._submit_withdrawal({
            **values,
            'order_id': order_sudo.id,
            'website_id': request.env.website.id,
            'company_id': (order_sudo.company_id or request.env.website.company_id).id,
            'lang': request.env.lang,
            'timezone': self._withdrawal_get_timezone(),
        })
        request.session['myndaris_withdrawal_id'] = withdrawal_sudo.id
        return request.redirect('/withdrawal/done')

    @http.route(
        '/withdrawal/done', type='http', auth='public', methods=['GET'], website=True, sitemap=False)
    def withdrawal_done(self, **kwargs):
        """Tell the customer that the withdrawal has been received."""
        withdrawal_id = request.session.get('myndaris_withdrawal_id')
        # sudo: the id comes from the session of the visitor who made the statement.
        withdrawal_sudo = request.env['myndaris.withdrawal.request'].sudo().browse(
            withdrawal_id or []).exists()
        if not withdrawal_sudo:
            return request.redirect('/withdrawal')
        return request.render('myndaris_withdrawal_button.withdrawal_done', {
            'withdrawal': withdrawal_sudo,
        })

    # === HELPERS === #

    def _withdrawal_check_enabled(self):
        if not request.env.website.withdrawal_enabled:
            raise request.not_found()

    def _withdrawal_is_limit_reached(self):
        """Count a statement of the visitor, unless they already sent too many in the last hour."""
        key = (request.env.cr.dbname, request.httprequest.remote_addr)
        now = time.monotonic()
        with _recent_statements_lock:
            for other_key, times in list(_recent_statements.items()):
                if times[-1] <= now - 3600:
                    del _recent_statements[other_key]
            times = [t for t in _recent_statements.get(key, ()) if t > now - 3600]
            if len(times) >= MAX_PER_VISITOR_HOUR:
                return True
            _recent_statements[key] = [*times, now]
        return False

    def _withdrawal_render_form(self, values, order_sudo, access_token=None, errors=None):
        """Render the step 1.

        :param dict values: data already given by the customer
        :param sale.order order_sudo: order the customer has access to, if already identified
        :param str access_token: portal token of that order, if any
        :param dict errors: error messages by field name
        """
        user = request.env.user
        partner_sudo = order_sudo.partner_id
        if not user._is_public():
            partner_sudo = user.partner_id.sudo()
        orders_sudo = order_sudo.browse() if order_sudo else self._withdrawal_get_orders()
        return request.render('myndaris_withdrawal_button.withdrawal_form', {
            'values': {
                'customer_name': partner_sudo.name or '',
                'email': partner_sudo.email or '',
                **values,
            },
            'errors': errors or {},
            'withdrawal_order': order_sudo,
            'withdrawal_orders': orders_sudo,
            'access_token': access_token if order_sudo else False,
        })

    def _withdrawal_get_orders(self):
        """Return the orders the signed-in customer can still withdraw from.

        :return: sudoed orders
        :rtype: sale.order
        """
        SaleOrder = request.env['sale.order']
        if request.env.user._is_public() or not SaleOrder.has_access('read'):
            return SaleOrder.sudo()
        partner = request.env.user.partner_id
        orders = SaleOrder.search([
            ('partner_id', 'child_of', [partner.commercial_partner_id.id]),
            ('website_id', '=', request.env.website.id),
            ('state', 'in', ('sent', 'sale')),
        ], order='date_order desc', limit=50)
        # sudo: the access has been checked by the search; the deliveries are not readable otherwise.
        return orders.sudo().filtered(lambda order: order._is_withdrawal_available())

    def _withdrawal_get_accessible_order(self, post):
        """Return the order chosen in the form, if the customer has access to it.

        :return: sudoed order, empty if there is none or if it is not accessible
        :rtype: sale.order
        """
        no_order = request.env['sale.order'].sudo()
        order_id = post.get('order_id')
        if not isinstance(order_id, str) or not order_id.isdecimal() or len(order_id) > 9:
            return no_order
        try:
            order_sudo = self._document_check_access(
                'sale.order', int(order_id), access_token=post.get('access_token'))
        except (AccessError, MissingError):
            return no_order
        return order_sudo if order_sudo._is_withdrawal_contract() else no_order

    def _withdrawal_clean_values(self, post):
        values = {}
        for field, max_length in FIELD_MAX_LENGTH.items():
            value = post.get(field)
            value = value.replace('\x00', '') if isinstance(value, str) else ''
            if field != 'details':
                value = ' '.join(value.split())
            if field == 'customer_name':
                # The name goes in the acknowledgement: with a space after the dot ("Shop. com") the
                # mail programs do not turn it into a link, and nobody has to change a real name.
                value = DOMAIN_DOT_RE.sub(r'\1 ', value)
            values[field] = value.strip()[:max_length]
        return values

    def _withdrawal_validate(self, post):
        """Check the statement.

        :return: the clean values, the sudoed order found (may be empty), whether the customer has
                 proved the access to that order, and the error messages by field name
        :rtype: tuple(dict, sale.order, bool, dict)
        """
        values = self._withdrawal_clean_values(post)
        errors = {}
        name = values['customer_name'].lower()
        if not name:
            errors['customer_name'] = _("Please write your name.")
        elif (
            any(text in name for text in ('://', 'www.', '@'))
            or sum(char.isdigit() for char in name) > MAX_NAME_DIGITS
        ):
            # Do not let anyone send contact details to other people with the acknowledgement.
            errors['customer_name'] = _(
                "Please write only your name, without web addresses, email addresses or phone numbers.")
        email = email_normalize(values['email'])
        if not email:
            errors['email'] = _("Please write a valid email address.")
        else:
            values['email'] = email

        order_sudo = self._withdrawal_get_accessible_order(post)
        trusted = bool(order_sudo)
        typed_reference = values['order_reference'].lstrip('#').strip()
        if trusted and typed_reference and typed_reference.casefold() != order_sudo.name.casefold():
            # One order chosen in the list and the number of another one: never guess which. Without
            # the order, the form shows the list and the number again.
            errors['order_reference'] = _(
                "This number is not the one of the order chosen in the list (%s). To withdraw from "
                "that order, choose it in the list and leave this field empty. To use this number, "
                "choose \"Another order\" in the list.", order_sudo.name)
            order_sudo = order_sudo.browse()
            trusted = False
        elif trusted:
            values['order_reference'] = order_sudo.name
        elif not values['order_reference']:
            errors['order_reference'] = _("Please choose an order or write its number.")
        elif not order_sudo._is_withdrawal_reference_valid(request.env.website, typed_reference):
            errors['order_reference'] = _(
                "Please write only one order number, as it appears in the order confirmation email.")
        elif not errors:
            user = request.env.user
            # sudo: visitors cannot read orders. The method needs the number and the owner to match.
            order_sudo = order_sudo._find_withdrawal_order(
                request.env.website, values['order_reference'], email,
                partner=None if user._is_public() else user.partner_id.sudo())
        return values, order_sudo, trusted, errors

    def _withdrawal_get_timezone(self):
        """Return the time zone of the browser, or the best guess."""
        for tz in (
            request.cookies.get('tz'),
            request.env.user.tz,
            request.env.website.company_id.sudo().partner_id.tz,
        ):
            if tz in all_timezones:
                return tz
        return 'UTC'

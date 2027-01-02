import re
import time
from urllib.parse import quote

from odoo import http
from odoo.http import request
from odoo.tools import email_normalize
from odoo.tools.date_utils import all_timezones

# All the searches without result take this time, so that the clock does not tell whether the number exists.
SECONDS_WITHOUT_RESULT = 0.6
SESSION_KEY = 'myndaris_tracking_orders'
MAX_ORDERS_IN_SESSION = 10
# Bigger numbers are not valid identifiers in the database.
MAX_ID = 2 ** 31 - 1


class OrderTracking(http.Controller):

    # === Routes === #

    @http.route('/track-order', type='http', auth='public', methods=['GET', 'POST'], website=True, sitemap=False)
    def tracking_form(self, **post):
        """ The form and its answer. """
        website = self._get_tracking_website()
        if request.httprequest.method != 'POST':
            return self._render_tracking_form(website)
        started_at = time.monotonic()
        number = self._clean_tracking_value(post.get('order_number'), 64)
        proof = self._clean_tracking_value(post.get('order_proof'), 254)
        error = self._check_tracking_values(website, number, proof)
        if not error:
            # sudo: visitors cannot read orders. The method needs the number and the proof of the same order.
            order_sudo, limit = request.env['sale.order'].sudo()._find_myndaris_tracked_order(
                website.sudo(), number, proof, request.httprequest.remote_addr)
            if order_sudo:
                return self._open_tracked_order(order_sudo)
            error = limit or 'not_found'
            if error == 'not_found':
                time.sleep(max(0, started_at + SECONDS_WITHOUT_RESULT - time.monotonic()))
        return self._render_tracking_form(website, number, proof, error)

    @http.route(
        '/track-order/<int:order_id>/<string:signature>', type='http', auth='public', methods=['GET'],
        website=True, sitemap=False)
    def tracking_link(self, order_id, signature, **kwargs):
        """ The private link of the emails. It opens the page with another address, so that the signature is not
        left in the statistics of the website or in the pages opened from it. """
        website = self._get_tracking_website()
        order_sudo = request.env['sale.order'].sudo()
        if order_id <= MAX_ID:
            # sudo: the signature proves that the link comes from the shop.
            order_sudo = order_sudo.browse(order_id).exists()
        if (
            not order_sudo or not order_sudo._is_myndaris_tracking_signature(signature)
            or not order_sudo._is_myndaris_tracking_open(website.sudo())
        ):
            return self._render_tracking_form(website, error='old_link')
        return self._open_tracked_order(order_sudo)

    @http.route(
        '/track-order/<int:order_id>', type='http', auth='public', methods=['GET'], website=True, sitemap=False)
    def tracking_page(self, order_id, **kwargs):
        """ The situation of an order that this visitor has already identified. """
        website = self._get_tracking_website()
        opened = request.session.get(SESSION_KEY) or {}
        if str(order_id) not in opened:
            return request.redirect('/track-order')
        # sudo: the visitor proved before that the order is theirs, and it is written in their session.
        order_sudo = request.env['sale.order'].sudo().browse(order_id).exists()
        if (
            not order_sudo or opened[str(order_id)] != order_sudo.myndaris_tracking_link_version
            or not order_sudo._is_myndaris_tracking_open(website.sudo())
        ):
            return request.redirect('/track-order')
        order_sudo = order_sudo.with_context(tz=self._get_tracking_timezone(website))
        tracking = order_sudo._get_myndaris_tracking(website.sudo())
        return self._make_tracking_private(request.render('myndaris_order_tracking.tracking_page', {
            'tracking': tracking,
            'contact': tracking['contact'],
            'mail_subject': quote(tracking['contact']['subject']),
        }))

    # === Helpers === #

    def _get_tracking_website(self):
        website = request.env.website
        if not website.myndaris_tracking_enabled:
            raise request.not_found()
        return website

    def _clean_tracking_value(self, value, max_length):
        value = value.replace('\x00', '') if isinstance(value, str) else ''
        return ' '.join(value.split())[:max_length]

    def _check_tracking_values(self, website, number, proof):
        """ Return the mistake of the visitor, if the data cannot be those of any order. """
        if not number.strip('# ') or not proof:
            return 'missing'
        identify = website.myndaris_tracking_identify
        if '@' in proof:
            return False if identify != 'postcode' and email_normalize(proof) else 'proof'
        return False if identify != 'email' and re.search(r'\w', proof) else 'proof'

    def _render_tracking_form(self, website, number='', proof='', error=False):
        return self._make_tracking_private(request.render('myndaris_order_tracking.tracking_form', {
            'order_number': number,
            'order_proof': proof,
            'identify': website.myndaris_tracking_identify,
            'error': error,
            'contact': website._get_myndaris_tracking_contact(),
            'mail_subject': '',
            'is_signed_in': not request.env.user._is_public(),
        }))

    def _open_tracked_order(self, order_sudo):
        """ Write in the session that the visitor can see the order, and show it. """
        opened = dict(request.session.get(SESSION_KEY) or {})
        opened.pop(str(order_sudo.id), None)
        opened[str(order_sudo.id)] = order_sudo.myndaris_tracking_link_version
        request.session[SESSION_KEY] = dict(list(opened.items())[-MAX_ORDERS_IN_SESSION:])
        return self._make_tracking_private(request.redirect(f'/track-order/{order_sudo.id}'))

    def _make_tracking_private(self, response):
        """ Keep the page out of search engines, shared memories and the pages opened from it. """
        response.headers['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'same-origin'
        return response

    def _get_tracking_timezone(self, website):
        """ Return the time zone of the browser, or the best guess. """
        for timezone in (
            request.cookies.get('tz'), request.env.user.tz, website.sudo().company_id.partner_id.tz,
        ):
            if timezone in all_timezones:
                return timezone
        return 'UTC'

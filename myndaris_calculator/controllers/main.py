import json
import threading
import time
from datetime import timedelta

from odoo import fields, http
from odoo.http import request
from odoo.tools import email_normalize

# The form is public: limit how many requests can be sent per hour.
MAX_PER_VISITOR_HOUR = 10
MAX_PER_WEBSITE_HOUR = 200
# Times of the last requests by database and IP address. They are only kept in the memory of the
# server process, during one hour: the addresses are never stored.
_recent_requests = {}
_recent_requests_lock = threading.Lock()

CONTACT_MAX_LENGTH = {'name': 100, 'email': 254, 'message': 2000}
ANSWERS_MAX_LENGTH = 20000


class CalculatorController(http.Controller):

    @http.route('/calculator/<model("myndaris.calculator"):calculator>', type='http', auth='public', website=True, sitemap=True)
    def calculator_page(self, calculator, **kwargs):
        """ The page of a calculator. """
        if not self._is_on_website(calculator):
            raise request.not_found()
        # sudo: the fields and formulas are only readable by the team, and the access to the calculator is checked.
        calculator_sudo = calculator.sudo()
        return request.render('myndaris_calculator.calculator_page', {
            'calculator': calculator,
            'main_object': calculator,
            'card': calculator_sudo._get_card_values(request.env.website.sudo(), is_page=True),
        })

    @http.route('/myndaris_calculator/block', type='jsonrpc', auth='public', website=True, readonly=True)
    def calculator_block(self, calculator_id=None):
        """ Return the content of the block of the website editor. """
        Calculator = request.env['myndaris.calculator']
        calculator = Calculator
        if isinstance(calculator_id, int):
            # The record rules only let the visitors find the published ones.
            calculator = Calculator.search([('id', '=', calculator_id)])
        if not self._is_on_website(calculator):
            calculator = Calculator
        is_editor = request.env.user.has_group('website.group_website_restricted_editor')
        if not is_editor and not calculator.is_published:
            return ''
        return request.env['ir.qweb'].with_context(inherit_branding=False)._render(
            'myndaris_calculator.calculator_block_content', {
                'calculator': calculator,
                # sudo: as in the page.
                'card': calculator and calculator.sudo()._get_card_values(request.env.website.sudo()),
            })

    @http.route('/myndaris_calculator/send', type='http', auth='public', methods=['POST'], website=True, sitemap=False)
    def calculator_send(self, calculator_id=None, answers=None, **post):
        """ Save the request of a visitor. The results are calculated again here: the ones of the browser are not used. """
        _ = request.env._
        calculator = request.env['myndaris.calculator']
        if isinstance(calculator_id, str) and calculator_id.isdecimal() and len(calculator_id) < 10:
            calculator = calculator.search([('id', '=', int(calculator_id)), ('is_published', '=', True)])
        if not self._is_on_website(calculator) or not calculator.contact_enabled:
            return self._answer(common=_("This calculator is no longer available."))
        if post.get('website'):
            # People do not see this field: only a program fills it in. Do not give it any clue.
            return self._answer()

        contact, errors = self._read_contact(post)
        inputs = self._read_answers(answers)
        # sudo: as in the page.
        calculator_sudo = calculator.sudo()
        field_errors = calculator_sudo._calculate(inputs)['errors']
        if errors or field_errors:
            # The browser has already checked the fields: if they are wrong here, the calculator has changed since
            # the visitor opened the page, and the wrong field may not even be on it.
            common = field_errors and _("This calculator has changed. Please reload the page and try again.")
            return self._answer(common=common, contact=errors, fields=field_errors)
        if self._is_limit_reached():
            return self._answer(common=_("We have received too many requests in a short time. Please try again in an hour."))
        # sudo: visitors have no access at all to the requests.
        request.env['myndaris.calculator.request'].sudo()._submit(
            calculator_sudo, contact, inputs, request.env.website.sudo())
        return self._answer()

    # === HELPERS === #

    def _answer(self, **errors):
        errors = {key: value for key, value in errors.items() if value}
        return request.make_json_response({'errors': errors} if errors else {'sent': True})

    def _is_on_website(self, calculator):
        return calculator.active and calculator.website_id.id in (False, request.env.website.id)

    def _read_contact(self, post):
        """ Return the contact details, and the error messages by name of field. """
        _ = request.env._
        contact = {}
        for name, max_length in CONTACT_MAX_LENGTH.items():
            value = post.get(name)
            value = value.replace('\x00', '').strip() if isinstance(value, str) else ''
            if name != 'message':
                value = ' '.join(value.split())
            contact[name] = value[:max_length]
        errors = {}
        if not contact['name']:
            errors['name'] = _("Please write your name.")
        email = email_normalize(contact['email'])
        if email:
            contact['email'] = email
        else:
            errors['email'] = _("Please write a valid email address.")
        return contact, errors

    def _read_answers(self, answers):
        """ Return what the visitor wrote by name of field. The calculator checks each value. """
        if not isinstance(answers, str) or len(answers) > ANSWERS_MAX_LENGTH:
            return {}
        try:
            inputs = json.loads(answers)
        except (ValueError, RecursionError):
            return {}
        return inputs if isinstance(inputs, dict) else {}

    def _is_limit_reached(self):
        """ Count a request, unless there have been too many in the last hour. """
        # sudo: visitors have no access to the requests.
        recent_count = request.env['myndaris.calculator.request'].sudo().search_count([
            ('website_id', '=', request.env.website.id),
            ('create_date', '>', fields.Datetime.now() - timedelta(hours=1)),
        ])
        if recent_count >= MAX_PER_WEBSITE_HOUR:
            return True
        key = (request.env.cr.dbname, request.httprequest.remote_addr)
        now = time.monotonic()
        with _recent_requests_lock:
            for other_key, times in list(_recent_requests.items()):
                if times[-1] <= now - 3600:
                    del _recent_requests[other_key]
            times = [moment for moment in _recent_requests.get(key, ()) if moment > now - 3600]
            if len(times) >= MAX_PER_VISITOR_HOUR:
                return True
            _recent_requests[key] = [*times, now]
        return False

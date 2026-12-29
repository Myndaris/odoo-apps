import re

from odoo import http
from odoo.http import request

from ..tools import OPTIONAL_CATEGORIES, get_client_key


class CookieConsentController(http.Controller):

    @http.route(
        '/myndaris_cookie_consent/save', type='jsonrpc', auth='public', website=True,
        methods=['POST'], multilang=False, sitemap=False)
    def save(self, action=None, categories=None, consent_id=None, version=None, **kwargs):
        """ Repeat the consent cookie from the server and record the choice, if that is enabled. """
        website = request.env.website
        if (
            not website.cookie_consent_enabled
            or action not in ('accept', 'reject', 'custom')
            or not isinstance(categories, list)
            or not isinstance(consent_id, str)
            or not re.fullmatch(r'[0-9a-f]{32}', consent_id)
            # A page opened before the last change of version: the visitor will be asked again.
            or version != website.cookie_consent_version
        ):
            return False
        enabled = website._cookie_consent_get_categories()
        accepted = [name for name in OPTIONAL_CATEGORIES if name in enabled and name in categories]
        website._cookie_consent_set_cookie(consent_id, accepted)
        if website.cookie_consent_log and not request.env['ir.http'].is_a_bot():
            # sudo: visitors have no access to the records, and only checked values are saved.
            request.env['myndaris.cookie.consent'].sudo()._record_choice(
                website, consent_id, action, accepted, version, request.env.lang,
                client=get_client_key(request.httprequest.remote_addr))
        return True

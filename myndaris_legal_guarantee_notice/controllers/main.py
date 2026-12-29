from odoo import http
from odoo.http import request


class LegalGuarantee(http.Controller):

    def sitemap_legal_guarantee(env, rule, qs):  # noqa: N805
        website = env['website'].get_current_website()
        if website.myndaris_guarantee_enabled and (not qs or qs.lower() in '/legal-guarantee'):
            yield {'loc': '/legal-guarantee'}

    @http.route(
        '/legal-guarantee', type='http', auth='public', website=True, methods=['GET'],
        sitemap=sitemap_legal_guarantee)
    def legal_guarantee(self, notice_lang=None, **kwargs):
        """ Page with the notice, where it can be read in any official language of the EU. """
        website = request.website
        if not website.myndaris_guarantee_enabled:
            raise request.not_found()
        return request.render('myndaris_legal_guarantee_notice.legal_guarantee_page', {
            'notice': website._myndaris_get_notice(notice_lang),
            'notice_languages': website._myndaris_get_notice_languages(),
        })

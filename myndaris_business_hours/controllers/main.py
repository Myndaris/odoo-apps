from odoo import http
from odoo.http import request


class BusinessHoursController(http.Controller):

    @http.route('/myndaris_business_hours/hours', type='jsonrpc', auth='public', website=True, readonly=True)
    def business_hours(self):
        """ Return the content of the opening hours block, and in how many seconds it changes. """
        hours = request.env.website._get_business_hours_values()
        html = request.env['ir.qweb'].with_context(inherit_branding=False)._render(
            'myndaris_business_hours.hours_content', {'hours': hours})
        return {'html': html, 'refresh': hours['refresh'] if hours['configured'] else False}

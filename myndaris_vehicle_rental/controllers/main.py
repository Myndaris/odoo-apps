from odoo import fields, http
from odoo.http import request
from odoo.http.stream import content_disposition


class RentalRegister(http.Controller):

    @http.route(
        '/myndaris_vehicle_rental/register/<model("myndaris.rental.register.export"):export>',
        type='http', auth='user', methods=['GET'])
    def download_register(self, export):
        """Send the CSV. The access rights of the wizard limit it to whoever has created it."""
        export.check_access('read')
        filename = request.env._("Rental register %s.csv", fields.Date.context_today(export))
        return request.make_response(export._get_csv(), headers=[
            ('Content-Type', 'text/csv; charset=utf-8'),
            ('Content-Disposition', content_disposition(filename)),
            ('Cache-Control', 'no-store'),
        ])

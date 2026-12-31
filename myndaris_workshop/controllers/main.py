from odoo import http
from odoo.http import request
from odoo.tools import consteq


class WorkshopReminders(http.Controller):

    @http.route(
        '/workshop/reminders/<int:vehicle_id>/<string:token>', type='http', auth='public',
        methods=['GET', 'POST'], website=True, sitemap=False)
    def workshop_reminders(self, vehicle_id, token, **kwargs):
        """Page of the link in the reminders, to stop receiving them. The change is only made with
        the button, because some mail programs open the links by themselves."""
        # sudo: the visitor has no account. The token of the email is what gives access.
        vehicle_sudo = request.env['myndaris.workshop.vehicle'].sudo().browse(vehicle_id).exists()
        # consteq only accepts ASCII characters.
        if (
            not vehicle_sudo or not token.isascii()
            or not consteq(token, vehicle_sudo._get_reminder_token())
        ):
            raise request.not_found()
        if request.httprequest.method == 'POST' and vehicle_sudo.reminder_consent:
            vehicle_sudo.reminder_consent = False
            vehicle_sudo._message_log(
                body=vehicle_sudo.env._("The owner has stopped the reminders from the link of an email."))
        return request.render('myndaris_workshop.workshop_reminders_page', {
            'vehicle': vehicle_sudo,
            'workshop_company': vehicle_sudo.company_id,
        })

from odoo import models


class ResourceCalendar(models.Model):
    _inherit = 'resource.calendar'

    def unlink(self):
        # Odoo keeps the fields of the websites in a cache that does not notice when the database
        # empties one of them, so the deleted schedule has to be taken out of the websites here.
        # sudo: whoever deletes the schedule may have no access to the websites.
        self.env['website'].sudo().search([
            ('contact_buttons_calendar_id', 'in', self.ids),
        ]).contact_buttons_calendar_id = False
        return super().unlink()

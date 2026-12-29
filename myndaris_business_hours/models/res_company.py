from odoo import models


class ResCompany(models.Model):
    _inherit = 'res.company'

    def cache_invalidation_fields(self):
        # The closing notices kept in the pages of the visitors may use the schedule of the company.
        return super().cache_invalidation_fields() | {'resource_calendar_id'}

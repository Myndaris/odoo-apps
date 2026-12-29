from odoo import models


class PortalEntry(models.Model):
    _inherit = 'portal.entry'

    def _filter_visible_portal_cards(self):
        """Hide the withdrawal card on the websites where the function is disabled."""
        entries = super()._filter_visible_portal_cards()
        if self.env.website.withdrawal_enabled:
            return entries
        return entries.filtered(lambda entry: entry.url != '/withdrawal')

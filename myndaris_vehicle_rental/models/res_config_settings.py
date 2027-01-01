from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_rental_turnaround = fields.Integer(
        related='company_id.myndaris_rental_turnaround', readonly=False)
    myndaris_rental_grace = fields.Integer(
        related='company_id.myndaris_rental_grace', readonly=False)
    myndaris_rental_terms = fields.Html(
        related='company_id.myndaris_rental_terms', readonly=False)
    myndaris_rental_spain = fields.Boolean(
        related='company_id.myndaris_rental_spain', readonly=False)
    myndaris_rental_warning_hours = fields.Integer(
        related='company_id.myndaris_rental_warning_hours', readonly=False)
    myndaris_rental_retention_years = fields.Integer(
        related='company_id.myndaris_rental_retention_years', readonly=False)

    def action_load_myndaris_rental_terms(self):
        """Write the standard conditions in the setting, to change them from there."""
        self.ensure_one()
        self.company_id.myndaris_rental_terms = self.env['myndaris.rental.booking']._render_standard_terms(
            self.company_id)
        return {'type': 'ir.actions.client', 'tag': 'reload'}

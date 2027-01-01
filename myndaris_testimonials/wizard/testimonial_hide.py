from odoo import fields, models


class TestimonialHide(models.TransientModel):
    _name = 'myndaris.testimonial.hide'
    _description = "Hide a Testimonial"

    testimonial_ids = fields.Many2many('myndaris.testimonial', required=True)
    reason = fields.Selection(
        selection='_get_reasons', required=True,
        help="The person sees it when they open their link, and the website says how many testimonials are hidden.")

    def _get_reasons(self):
        reasons = self.env['myndaris.testimonial']._fields['hidden_reason']._description_selection(self.env)
        return [(value, label) for value, label in reasons if value != 'private']

    def action_hide(self):
        self.ensure_one()
        self.testimonial_ids._hide(self.reason)

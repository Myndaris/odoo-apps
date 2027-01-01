from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_testimonial_open_form = fields.Boolean(
        related='website_id.myndaris_testimonial_open_form', readonly=False)
    myndaris_testimonial_hour_limit = fields.Integer(
        related='website_id.myndaris_testimonial_hour_limit', readonly=False)
    myndaris_testimonial_user_id = fields.Many2one(
        related='website_id.myndaris_testimonial_user_id', readonly=False)
    myndaris_testimonial_question = fields.Char(
        related='website_id.myndaris_testimonial_question', readonly=False)
    myndaris_testimonial_message = fields.Text(
        related='website_id.myndaris_testimonial_message', readonly=False)
    myndaris_testimonial_reminder_days = fields.Integer(
        related='website_id.myndaris_testimonial_reminder_days', readonly=False)
    myndaris_testimonial_policy_note = fields.Text(
        related='website_id.myndaris_testimonial_policy_note', readonly=False)
    myndaris_testimonial_privacy_url = fields.Char(
        related='website_id.myndaris_testimonial_privacy_url', readonly=False)
    myndaris_testimonial_retention_months = fields.Integer(
        related='website_id.myndaris_testimonial_retention_months', readonly=False)
    myndaris_testimonial_credit = fields.Boolean(
        related='website_id.myndaris_testimonial_credit', readonly=False)

    @api.onchange('myndaris_testimonial_open_form')
    def _onchange_myndaris_testimonial_open_form(self):
        """ Somebody has to review what the visitors send. """
        if (self.myndaris_testimonial_open_form and not self.myndaris_testimonial_user_id
                and self.env.user.has_group('myndaris_testimonials.group_testimonial_manager')):
            self.myndaris_testimonial_user_id = self.env.user

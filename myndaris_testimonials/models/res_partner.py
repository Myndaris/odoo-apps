from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    myndaris_testimonial_optout = fields.Boolean(
        string="Do Not Ask for Testimonials",
        help="It is ticked by itself when the person says in the email that they do not want to be asked.")
    myndaris_testimonial_count = fields.Integer(
        string="Testimonials", compute='_compute_myndaris_testimonial_count',
        groups='myndaris_testimonials.group_testimonial_user')

    def _compute_myndaris_testimonial_count(self):
        counts = dict(self.env['myndaris.testimonial']._read_group(
            [('partner_id', 'in', self.ids)], ['partner_id'], ['__count']))
        for partner in self:
            partner.myndaris_testimonial_count = counts.get(partner._origin, 0)

    def action_view_myndaris_testimonials(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_testimonials.testimonial_action')
        return {**action, 'domain': [('partner_id', '=', self.id)], 'context': {'create': False}}

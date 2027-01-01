from odoo import api, fields, models


class ClubFamily(models.Model):
    _name = 'myndaris.club.family'
    _description = "Family or Group of Members"
    _order = 'name, id'
    _check_company_auto = True

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        comodel_name='res.company', required=True, index=True, default=lambda self: self.env.company)
    payer_id = fields.Many2one(
        comodel_name='res.partner', string="Fees Invoiced to", check_company=True, index='btree_not_null',
        help="This contact receives the invoices and the reminders of the whole family. If it is empty, each "
             "member has their own.")
    member_ids = fields.One2many(comodel_name='myndaris.club.member', inverse_name='family_id', string="Members")
    member_count = fields.Integer(string="Number of Members", compute='_compute_member_count')

    @api.depends('member_ids')
    def _compute_member_count(self):
        counts = dict(self.env['myndaris.club.member']._read_group(
            [('family_id', 'in', self.ids)], ['family_id'], ['__count']))
        for family in self:
            family.member_count = counts.get(family, 0)

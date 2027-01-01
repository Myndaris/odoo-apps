from odoo import api, fields, models
from odoo.exceptions import ValidationError


class Website(models.Model):
    _inherit = 'website'

    myndaris_club_join = fields.Boolean(string="Online Join Form")
    myndaris_club_intro = fields.Text(string="Introduction of the Join Form", translate=True)
    myndaris_club_terms = fields.Text(string="Rules and Privacy of the Join Form", translate=True)
    myndaris_club_ask_address = fields.Boolean(string="Ask for the Address in the Join Form")
    myndaris_club_user_id = fields.Many2one(
        comodel_name='res.users', string="Responsible for the Membership Applications",
        domain=[('share', '=', False)], ondelete='set null')
    myndaris_club_credit = fields.Boolean(string="Show a small 'Powered by Myndaris' link on the join page")

    @api.constrains('myndaris_club_user_id')
    def _check_myndaris_club_user_id(self):
        for website in self:
            # sudo: only to check the permissions of the user, who may not be the current one
            user = website.myndaris_club_user_id.sudo()
            if user and not (
                user.has_group('myndaris_club_members.group_club_user')
                and website.company_id in user.company_ids
            ):
                raise ValidationError(self.env._(
                    "%(user)s cannot take care of the applications: they need access to Club Members and to "
                    "the company %(company)s.", user=user.name, company=website.company_id.name))

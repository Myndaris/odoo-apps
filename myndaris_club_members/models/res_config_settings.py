from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_club_welcome_mail = fields.Boolean(
        related='company_id.myndaris_club_welcome_mail', readonly=False)
    myndaris_club_approval_fee = fields.Selection(
        related='company_id.myndaris_club_approval_fee', readonly=False)
    myndaris_club_reminders = fields.Boolean(related='company_id.myndaris_club_reminders', readonly=False)
    myndaris_club_reminder_days = fields.Integer(
        related='company_id.myndaris_club_reminder_days', readonly=False)
    myndaris_club_application_days = fields.Integer(
        related='company_id.myndaris_club_application_days', readonly=False)
    myndaris_club_retention_months = fields.Integer(
        related='company_id.myndaris_club_retention_months', readonly=False)
    myndaris_club_join = fields.Boolean(related='website_id.myndaris_club_join', readonly=False)
    myndaris_club_intro = fields.Text(related='website_id.myndaris_club_intro', readonly=False)
    myndaris_club_terms = fields.Text(related='website_id.myndaris_club_terms', readonly=False)
    myndaris_club_ask_address = fields.Boolean(
        related='website_id.myndaris_club_ask_address', readonly=False)
    myndaris_club_user_id = fields.Many2one(related='website_id.myndaris_club_user_id', readonly=False)
    myndaris_club_credit = fields.Boolean(related='website_id.myndaris_club_credit', readonly=False)

    @api.onchange('myndaris_club_join')
    def _onchange_myndaris_club_join(self):
        """Without anybody in charge, nobody would know that there are new applications."""
        if (self.myndaris_club_join and not self.myndaris_club_user_id
                and self.website_id.company_id in self.env.user.company_ids
                and self.env.user.has_group('myndaris_club_members.group_club_user')):
            self.myndaris_club_user_id = self.env.user

    def action_open_myndaris_club_join(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f"{self.website_id.get_base_url()}/club-membership",
            'target': 'new',
        }

    def action_add_myndaris_club_menu(self):
        """Add the join page to the main menu of the website, only once."""
        self.ensure_one()
        website = self.website_id
        Menu = self.env['website.menu']
        if not Menu.search_count([('website_id', '=', website.id), ('url', '=', '/club-membership')], limit=1):
            Menu.create({
                'name': self.env._("Join the club"),
                'url': '/club-membership',
                'parent_id': website.menu_id.id,
                'website_id': website.id,
            })
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'message': self.env._("The join page is in the menu of %s.", website.name), 'type': 'success'},
        }

    def _open_myndaris_club_template(self, xmlid):
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.template',
            'view_mode': 'form',
            'res_id': self.env['ir.model.data']._xmlid_to_res_id(xmlid),
        }

    def action_open_myndaris_club_card_mail(self):
        return self._open_myndaris_club_template('myndaris_club_members.mail_template_card')

    def action_open_myndaris_club_fee_mail(self):
        return self._open_myndaris_club_template('myndaris_club_members.mail_template_fee')

    def action_open_myndaris_club_reminder_mail(self):
        return self._open_myndaris_club_template('myndaris_club_members.mail_template_fee_reminder')

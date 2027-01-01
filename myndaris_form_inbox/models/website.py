from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class Website(models.Model):
    _inherit = 'website'

    form_inbox_auto_reply = fields.Boolean(string="Automatic Reply to Form Messages")
    form_inbox_reply_id = fields.Many2one(
        comodel_name='myndaris.form.inbox.reply',
        string="General Automatic Reply",
        default=lambda self: self.env.ref('myndaris_form_inbox.reply_general', raise_if_not_found=False),
        ondelete='set null',
    )
    form_inbox_hour_limit = fields.Integer(string="Automatic Replies per Hour", default=60)
    form_inbox_notify_user_ids = fields.Many2many(
        comodel_name='res.users',
        relation='myndaris_form_inbox_website_users_rel',
        string="Notify of New Form Messages",
        domain=lambda self: self.env['myndaris.form.inbox.form']._get_users_domain(),
    )
    form_inbox_keep_days = fields.Integer(string="Days to Keep Form Messages", default=365)

    @api.constrains('form_inbox_hour_limit', 'form_inbox_keep_days')
    def _check_form_inbox_numbers(self):
        for website in self:
            if website.form_inbox_hour_limit < 1:
                raise ValidationError(_("The limit of automatic replies per hour must be at least 1."))
            if website.form_inbox_keep_days < 0:
                raise ValidationError(_("The days to keep the form messages cannot be negative."))

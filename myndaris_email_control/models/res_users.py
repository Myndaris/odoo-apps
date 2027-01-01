from odoo import models

from .origin import replace, unmark


class ResUsers(models.Model):
    _inherit = 'res.users'

    def _notify_security_setting_update(self, subject, content, mail_values=None, **kwargs):
        users = replace(self, 'security_alert')
        return unmark(super(ResUsers, users)._notify_security_setting_update(
            subject, content, mail_values=mail_values, **kwargs), self.env)

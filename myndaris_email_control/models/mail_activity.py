from odoo import models

from .origin import replace


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    def action_notify(self):
        return super(MailActivity, replace(self, 'activity_assigned')).action_notify()

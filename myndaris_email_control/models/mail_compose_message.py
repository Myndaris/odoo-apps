from odoo import models

from .origin import PERSON, mark, unmark


class MailComposeMessage(models.TransientModel):
    _inherit = 'mail.compose.message'

    def _action_send_mail(self, auto_commit=False):
        """What goes through the composer was written by a person, unless a program opened it."""
        composer = mark(self, PERSON)
        return unmark(super(MailComposeMessage, composer)._action_send_mail(auto_commit=auto_commit), self.env)

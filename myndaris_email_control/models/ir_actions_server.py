from odoo import models

from .origin import replace, unmark


class IrActionsServer(models.Model):
    _inherit = 'ir.actions.server'

    def _run_action_mail_post_multi(self, eval_context=None):
        action = replace(self, 'automation')
        return unmark(super(IrActionsServer, action)._run_action_mail_post_multi(eval_context=eval_context), self.env)

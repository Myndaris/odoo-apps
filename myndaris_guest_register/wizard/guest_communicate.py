from datetime import timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError


class GuestCommunicate(models.TransientModel):
    _name = 'myndaris.guest.communicate'
    _description = "Mark as Communicated"

    communication_ids = fields.Many2many(
        comodel_name='myndaris.guest.communication', string="Communications", required=True)
    done_at = fields.Datetime(string="Communicated On", required=True, default=fields.Datetime.now)
    reference = fields.Char(
        string="Reference",
        help="Number that the authority's platform gave to the communication, to be able to prove it.")

    def action_confirm(self):
        self.ensure_one()
        lines = self.communication_ids.filtered(lambda line: not line.done_at)
        if not lines:
            raise UserError(_("Choose at least one communication that is still pending."))
        if self.done_at > fields.Datetime.now() + timedelta(minutes=5):
            raise UserError(_("The date of the communication cannot be in the future."))
        lines._mark_done(self.done_at, (self.reference or '').strip())
        return {'type': 'ir.actions.act_window_close'}

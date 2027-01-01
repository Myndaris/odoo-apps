from odoo import api, fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    myndaris_email_pause_until = fields.Datetime(
        string="Customer Emails Paused Until", groups='base.group_system', copy=False)

    def write(self, vals):
        if 'myndaris_email_pause_until' in vals:
            self.env.transaction.invalidate_ormcache()
        return super().write(vals)

    @api.model
    @api.ormcache()
    def _myndaris_email_pauses(self):
        """End of the pause of each company, as plain values that are kept in memory."""
        companies = self.sudo().with_context(active_test=False).search([('myndaris_email_pause_until', '!=', False)])
        return {company.id: company.myndaris_email_pause_until for company in companies}

    @api.model
    def _myndaris_email_any_pause(self):
        now = fields.Datetime.now()
        return any(until > now for until in self._myndaris_email_pauses().values())

    def _myndaris_email_paused_until(self):
        """Return the end of the pause, or False if the company is not paused."""
        self.ensure_one()
        until = self._myndaris_email_pauses().get(self.id)
        return until if until and until > fields.Datetime.now() else False

    @api.model
    def action_myndaris_email_resume(self):
        """Finish the pause of the current company."""
        self.env.company.check_access('write')
        self.env.company.myndaris_email_pause_until = False
        return {'type': 'ir.actions.client', 'tag': 'reload'}

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..tools.parameters import get_parameter, set_parameter

PAPER = 'paperformat_id'  # the only change that is not a system parameter


class PdfChange(models.Model):
    _name = 'myndaris.pdf.change'
    _description = "Change Made by the PDF Checkup"
    _order = 'id desc'

    name = fields.Char(string="Change", required=True, readonly=True)
    key = fields.Char(string="Setting", required=True, readonly=True)
    old_value = fields.Char(readonly=True)
    new_value = fields.Char(readonly=True)
    old_text = fields.Char(string="Before", compute='_compute_texts')
    new_text = fields.Char(string="After", compute='_compute_texts')
    company_id = fields.Many2one('res.company', string="Company", readonly=True, ondelete='cascade')
    state = fields.Selection([
        ('done', "Done"),
        ('undone', "Undone"),
    ], string="Status", required=True, default='done', readonly=True)

    @api.depends('key', 'old_value', 'new_value')
    def _compute_texts(self):
        for change in self:
            change.old_text = change._get_text(change.key, change.old_value)
            change.new_text = change._get_text(change.key, change.new_value)

    @api.model
    def _get_text(self, key, value):
        """How a value is shown to people."""
        if key == 'web.base.url.freeze':
            return self.env._("Fixed") if value else self.env._("It can change")
        if not value:
            return self.env._("The usual address of Odoo") if key == 'report.url' else self.env._("Usual value")
        if key == PAPER:
            return self.env['report.paperformat'].browse(int(value)).exists().name or self.env._("Deleted")
        return value

    @api.model
    def _get_value(self, key, company):
        return str(company.paperformat_id.id or '') if key == PAPER else get_parameter(self.env, key)

    @api.model
    def _set_value(self, key, value, company):
        if key == PAPER:
            company.paperformat_id = self.env['report.paperformat'].browse(int(value or 0)).exists()
        else:
            set_parameter(self.env, key, value)

    @api.model
    def _make(self, name, key, value, company):
        """Change a setting and keep the old value to be able to go back."""
        old_value = self._get_value(key, company)
        if old_value == value:
            return self.browse()
        self._set_value(key, value, company)
        return self.create({
            'name': name,
            'key': key,
            'old_value': old_value,
            'new_value': value,
            'company_id': company.id if key == PAPER else False,
        })

    def action_undo(self):
        for change in self.filtered(lambda change: change.state == 'done'):
            if change._get_value(change.key, change.company_id) != (change.new_value or ''):
                raise UserError(self.env._(
                    "\"%s\" has been changed again since then, so it is left as it is. Undo the newer change first.", change.name))
            change._set_value(change.key, change.old_value or '', change.company_id)
            change.state = 'undone'
        return True

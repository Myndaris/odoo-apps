from odoo import api, fields, models

from ..models.pdf_change import PAPER


class PdfFix(models.TransientModel):
    _name = 'myndaris.pdf.fix'
    _description = "Confirm a Solution of the PDF Checkup"

    line_id = fields.Many2one('myndaris.pdf.checkup.line', required=True, readonly=True, ondelete='cascade')
    fix_code = fields.Selection(related='line_id.fix_code', string="Type of Solution")
    name = fields.Char(string="Solution", compute='_compute_explanation')
    explanation = fields.Text(compute='_compute_explanation')
    undo_text = fields.Text(compute='_compute_explanation')
    old_text = fields.Char(string="Now", compute='_compute_explanation')
    new_text = fields.Char(string="After", compute='_compute_explanation')

    def _get_change(self):
        """Return the setting to change and its new value, or nothing if the solution does not change settings."""
        self.ensure_one()
        return {
            'report_url': ('report.url', self.line_id.fix_value),
            'freeze': ('web.base.url.freeze', 'True'),
            'print_delay': ('report.print_delay', ''),
            'paper': (PAPER, self.line_id.fix_value),
        }.get(self.fix_code)

    @api.depends('line_id')
    def _compute_explanation(self):
        Change = self.env['myndaris.pdf.change']
        labels = dict(self.env['myndaris.pdf.checkup.line']._fields['fix_code']._description_selection(self.env))
        explanations = {
            'report_url': self.env._(
                "Odoo will download the styles and images of the PDF files from an address of the server itself. The address "
                "of your website, the links in your emails and the way your team signs in do not change.",
            ),
            'freeze': self.env._(
                "Odoo will keep its address as it is now, whoever signs in and wherever they do it. If one day you change the "
                "domain of Odoo, undo this change and sign in with the new address.",
            ),
            'print_delay': self.env._("Odoo will wait one second before it creates the pages, as it does by default."),
            'paper': self.env._(
                "The documents of your company will be printed in this format. Labels, tickets and other documents with their "
                "own format do not change.",
            ),
            'assets': self.env._(
                "The prepared style files will be deleted, and Odoo will create them again the next time they are needed. The "
                "first page that each person opens can take a few seconds more.",
            ),
        }
        for fix in self:
            change = fix._get_change()
            fix.name = labels.get(fix.fix_code)
            fix.explanation = explanations.get(fix.fix_code)
            if change:
                key, value = change
                fix.old_text = Change._get_text(key, Change._get_value(key, fix.line_id.checkup_id.company_id))
                fix.new_text = Change._get_text(key, value)
                fix.undo_text = self.env._("You can go back at any time with the Undo button of \"Changes Made\", on this same page.")
            else:
                fix.old_text = fix.new_text = False
                fix.undo_text = self.env._("There is nothing to undo: no setting, document or image of yours is touched.")

    def action_apply(self):
        self.ensure_one()
        checkup = self.line_id.checkup_id
        change = self._get_change()
        if change:
            self.env['myndaris.pdf.change']._make(self.name, *change, checkup.company_id)
        elif self.fix_code == 'assets':
            self.env['ir.attachment'].sudo().regenerate_assets_bundles()
        # The new checkup goes in another request: the PDF engine only sees what is already saved.
        action = self.env['ir.actions.actions']._for_xml_id('myndaris_pdf_checkup.action_run_checkup')
        return {**action, 'context': {'active_model': checkup._name, 'active_id': checkup.id, 'active_ids': checkup.ids}}

import base64
import io

import xlsxwriter

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_datetime


class FormInboxExport(models.TransientModel):
    _name = 'myndaris.form.inbox.export'
    _description = "Export of Form Messages"

    file = fields.Binary(readonly=True, attachment=False)
    file_name = fields.Char(readonly=True)

    @api.model
    def _export(self, messages):
        """Download the messages as a spreadsheet, with a column for each question of the forms."""
        if not messages:
            raise UserError(_("There are no messages to export."))
        export = self.create({
            'file': base64.b64encode(self._make_spreadsheet(messages)),
            'file_name': _("Form messages %s", fields.Date.context_today(self)) + '.xlsx',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{self._name}/{export.id}/file/{export.file_name}?download=true',
            'target': 'self',
        }

    @api.model
    def _make_spreadsheet(self, messages):
        columns = [
            (_("Number"), lambda message: message.reference),
            (_("Received"), lambda message: format_datetime(self.env, message.create_date)),
            (_("Form"), lambda message: message.form_id.name),
            (_("Page"), lambda message: message.page_url),
            (_("Status"), lambda message: states[message.state]),
            (_("Person in Charge"), lambda message: message.user_id.name),
            (_("From"), lambda message: message.name),
            (_("E-mail"), lambda message: message.email),
        ]
        states = dict(messages._fields['state']._description_selection(self.env))
        questions = list(dict.fromkeys(
            answer['label'] for message in messages for answer in message.answers or []))

        stream = io.BytesIO()
        with xlsxwriter.Workbook(stream, {'in_memory': True}) as workbook:
            title = workbook.add_format({'bold': True, 'bg_color': '#E3EBE8', 'border': 1, 'border_color': '#C9D8D3'})
            cell = workbook.add_format({'text_wrap': True, 'valign': 'top'})
            sheet = workbook.add_worksheet(_("Messages")[:31])
            sheet.freeze_panes(1, 0)
            sheet.set_column(0, len(columns) + len(questions) - 1, 24)
            for column, label in enumerate([label for label, _value in columns] + questions):
                sheet.write_string(0, column, label, title)
            for row, message in enumerate(messages, start=1):
                values = [value(message) for _label, value in columns]
                for question in questions:
                    values.append('\n'.join(
                        answer['value'] for answer in message.answers or [] if answer['label'] == question))
                for column, value in enumerate(values):
                    # Always as text: an answer that starts with "=" must not become a formula.
                    sheet.write_string(row, column, (value or '')[:32000], cell)
        return stream.getvalue()

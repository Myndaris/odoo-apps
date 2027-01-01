import base64

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

# Millimetres of each label and number of columns and rows of each page.
SIZES = {
    'small': {'width': 70, 'height': 37, 'columns': 3, 'rows': 8},
    'large': {'width': 105, 'height': 74, 'columns': 2, 'rows': 4},
    'poster': {'width': 210, 'height': 296, 'columns': 1, 'rows': 1},
    'sticker': {'width': 50, 'height': 50, 'columns': 1, 'rows': 1},
}
MAX_LABELS = 1000
# What fits on every label.
MAX_TITLE = 45
MAX_TEXT = 70


class MyndarisQrLabelWizard(models.TransientModel):
    _name = 'myndaris.qr.label.wizard'
    _description = "Print QR Labels"

    point_ids = fields.Many2many(comodel_name='myndaris.qr.point', string="Places", required=True)
    size = fields.Selection(
        selection=[
            ('small', "Sheet of 24 labels (70 x 37 mm)"),
            ('large', "Sheet of 8 labels (105 x 74 mm)"),
            ('poster', "A4 poster"),
            ('sticker', "Label printer (50 x 50 mm)"),
        ],
        string="Size", required=True, default='large')
    copies = fields.Integer(string="Copies of Each Label", required=True, default=1)
    used_labels = fields.Integer(
        string="Labels Already Used", help="Number of labels missing from the first sheet, to use up the rest.")
    title = fields.Char(string="Title")
    text = fields.Char(string="Short Text")
    show_logo = fields.Boolean(string="Show the Company Logo", default=True)
    cut_lines = fields.Boolean(
        string="Show Cutting Lines", help="Useful with normal paper. Leave it off with sheets of precut labels.")
    label_count = fields.Integer(string="Labels", compute='_compute_label_count')
    is_local = fields.Boolean(compute='_compute_is_local')
    address = fields.Char(compute='_compute_is_local')

    @api.depends('point_ids', 'copies')
    def _compute_label_count(self):
        for wizard in self:
            wizard.label_count = len(wizard.point_ids) * max(wizard.copies, 0)

    @api.depends('point_ids')
    def _compute_is_local(self):
        for wizard in self:
            local = wizard.point_ids.filtered('is_local')[:1]
            wizard.is_local = bool(local)
            wizard.address = (local or wizard.point_ids[:1])._get_address() if wizard.point_ids else False

    @api.constrains('copies', 'used_labels', 'size')
    def _check_numbers(self):
        for wizard in self:
            size = wizard._get_label_size()
            if wizard.copies < 1:
                raise ValidationError(self.env._("Print at least one copy of each label."))
            if wizard._is_sheet() and not 0 <= wizard.used_labels < size['columns'] * size['rows']:
                raise ValidationError(self.env._(
                    "The labels already used must be between 0 and %s.", size['columns'] * size['rows'] - 1))

    @api.constrains('title', 'text', 'size')
    def _check_texts(self):
        for wizard in self:
            if len(wizard.title or '') > MAX_TITLE:
                raise ValidationError(self.env._(
                    "Write a title of at most %s characters, so that it fits on the label.", MAX_TITLE))
            if wizard.size != 'sticker' and len(wizard.text or '') > MAX_TEXT:
                raise ValidationError(self.env._(
                    "Write a short text of at most %s characters, so that it fits on the label.", MAX_TEXT))

    def _is_sheet(self):
        return self.size in ('small', 'large')

    def action_print(self):
        self.ensure_one()
        if self.label_count > MAX_LABELS:
            raise UserError(self.env._("Print at most %s labels at a time.", MAX_LABELS))
        for point in self.point_ids:
            point.write({'printed_on': fields.Date.context_today(self), 'printed_url': point.url})
        report = 'action_report_sticker' if self.size == 'sticker' else 'action_report_labels'
        action = self.env.ref(f'myndaris_qr_report.{report}').report_action(self, config=False)
        return {**action, 'close_on_report_download': True}

    def _get_label_size(self):
        self.ensure_one()
        return SIZES[self.size]

    def _get_pages(self):
        """Return the pages to print: lists of labels with their position in millimetres."""
        self.ensure_one()
        size = self._get_label_size()
        per_page = size['columns'] * size['rows']
        labels = [label for point in self.point_ids for label in [self._prepare_label(point)] * self.copies]
        labels = [None] * (self.used_labels if self._is_sheet() else 0) + labels
        pages = []
        for start in range(0, len(labels), per_page):
            pages.append([{
                'left': position % size['columns'] * size['width'],
                'top': position // size['columns'] * size['height'],
                **label,
            } for position, label in enumerate(labels[start:start + per_page]) if label])
        return pages

    def _prepare_label(self, point):
        """Texts of the label, in the language of the place."""
        company = point.company_id
        point = point.with_context(lang=point.lang or company.partner_id.lang or self.env.lang)
        return {
            'name': point.name,
            'title': self.title or point.env._("Something wrong?"),
            'text': self.text or point.env._("Scan to tell us. No app, no account."),
            'emergency': point._get_emergency_text(),
            'color': company._get_myndaris_qr_color(),
            'qr': base64.b64encode(point._get_qr_png()).decode(),
            'company': company,
            'has_logo': self.show_logo and not company.uses_default_logo,
        }

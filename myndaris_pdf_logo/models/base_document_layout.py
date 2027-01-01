from odoo import api, fields, models

from .document_logo import (
    get_background_height, get_extra_space, get_layout, get_logo_css, get_pixel_size, measure_logo,
)

GOOD_QUALITY = 1.1  # about 125 dots per inch on paper


class BaseDocumentLayout(models.TransientModel):
    _inherit = 'base.document.layout'

    myndaris_logo_size = fields.Selection(related='company_id.myndaris_logo_size', readonly=False, required=True)
    myndaris_logo_height = fields.Integer(related='company_id.myndaris_logo_height', readonly=False)
    myndaris_logo_width = fields.Integer(related='company_id.myndaris_logo_width', readonly=False)
    myndaris_logo_side = fields.Selection(related='company_id.myndaris_logo_side', readonly=False, required=True)
    myndaris_logo_has_sides = fields.Boolean(compute='_compute_myndaris_logo_info')
    myndaris_logo_info = fields.Text(compute='_compute_myndaris_logo_info')

    @api.depends(
        'logo', 'external_report_layout_id', 'report_layout_id', 'report_header', 'paperformat_id',
        'myndaris_logo_size', 'myndaris_logo_height', 'myndaris_logo_width', 'myndaris_logo_side',
    )
    def _compute_myndaris_logo_info(self):
        for wizard in self:
            layout = get_layout(wizard)
            wizard.myndaris_logo_has_sides = bool(layout and layout.has_sides)
            wizard.myndaris_logo_info = '\n'.join(wizard._get_myndaris_logo_messages())

    def _get_myndaris_logo_messages(self):
        """Explain the result in words: the preview is not at the scale of the paper."""
        self.ensure_one()
        if not self.logo:
            return []
        logo = measure_logo(self)
        if not logo:
            return [self.env._("This layout has its own logo size, which is not changed here.")]
        messages = []
        if logo.is_exact:
            pixel = get_pixel_size(self.paperformat_id)
            messages.append(self.env._(
                "On paper: %(width)s × %(height)s mm.",
                width=round(logo.width * pixel), height=round(logo.height * pixel)))
        if logo.is_widest:
            messages.append(self.env._("It is the widest logo that fits in this layout."))
        if extra := get_extra_space(self, self.paperformat_id):
            messages.append(self.env._(
                "The text of the documents starts %s mm lower, so that the logo does not cover it.", extra))
        if 0 < logo.quality < GOOD_QUALITY:
            messages.append(self.env._(
                "The image is small for this size and may look blurry. Upload a bigger one if you can."))
        return messages

    @api.depends('myndaris_logo_size', 'myndaris_logo_height', 'myndaris_logo_width', 'myndaris_logo_side')
    def _compute_preview(self):
        # EXTENDS 'web' to refresh the preview with the settings of the logo
        super()._compute_preview()

    def _get_render_information(self, styles):
        info = super()._get_render_information(styles)
        info['preview_css'] += get_logo_css(self)
        return info

    def _myndaris_get_background_height(self, height):
        return get_background_height(self, height)

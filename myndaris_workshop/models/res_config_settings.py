from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_workshop_odometer_unit = fields.Selection(
        related='company_id.myndaris_workshop_odometer_unit', readonly=False, required=True)
    myndaris_workshop_validity_days = fields.Integer(
        related='company_id.myndaris_workshop_validity_days', readonly=False)
    myndaris_workshop_signature = fields.Image(
        related='company_id.myndaris_workshop_signature', readonly=False)
    myndaris_workshop_terms = fields.Html(
        related='company_id.myndaris_workshop_terms', readonly=False)
    myndaris_workshop_warranty_months = fields.Integer(
        related='company_id.myndaris_workshop_warranty_months', readonly=False)
    myndaris_workshop_warranty_distance = fields.Integer(
        related='company_id.myndaris_workshop_warranty_distance', readonly=False)
    myndaris_workshop_warranty_industrial_days = fields.Integer(
        related='company_id.myndaris_workshop_warranty_industrial_days', readonly=False)
    myndaris_workshop_ready_mail = fields.Boolean(
        related='company_id.myndaris_workshop_ready_mail', readonly=False)
    myndaris_workshop_reminders = fields.Boolean(
        related='company_id.myndaris_workshop_reminders', readonly=False)
    myndaris_workshop_reminder_days = fields.Integer(
        related='company_id.myndaris_workshop_reminder_days', readonly=False)
    myndaris_workshop_photo_months = fields.Integer(
        related='company_id.myndaris_workshop_photo_months', readonly=False)
    myndaris_workshop_labour_price = fields.Float(
        string="Labour Price per Hour", digits='Product Price')

    @api.model
    def get_values(self):
        values = super().get_values()
        labour = self.env.ref('myndaris_workshop.product_labour', raise_if_not_found=False)
        values['myndaris_workshop_labour_price'] = labour.list_price if labour else 0.0
        return values

    def set_values(self):
        super().set_values()
        labour = self.env.ref('myndaris_workshop.product_labour', raise_if_not_found=False)
        if labour and labour.list_price != self.myndaris_workshop_labour_price:
            labour.list_price = self.myndaris_workshop_labour_price

    def _open_myndaris_workshop_template(self, xmlid):
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.template',
            'view_mode': 'form',
            'res_id': self.env['ir.model.data']._xmlid_to_res_id(xmlid),
        }

    def action_open_myndaris_ready_template(self):
        return self._open_myndaris_workshop_template(
            'myndaris_workshop.mail_template_workshop_ready')

    def action_open_myndaris_inspection_template(self):
        return self._open_myndaris_workshop_template(
            'myndaris_workshop.mail_template_inspection_reminder')

    def action_open_myndaris_service_template(self):
        return self._open_myndaris_workshop_template(
            'myndaris_workshop.mail_template_service_reminder')

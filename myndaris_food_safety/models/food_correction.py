from odoo import fields, models


class FoodCorrection(models.Model):
    """Previous values of the corrected records. Only the module creates them and nobody can change them."""
    _name = 'myndaris.food.correction'
    _description = "Food Safety Correction"
    _order = 'create_date desc, id desc'
    _rec_name = 'record_name'

    res_model = fields.Selection([
        ('myndaris.food.reading', "Temperature"),
        ('myndaris.food.cleaning', "Cleaning"),
        ('myndaris.food.reception', "Goods reception"),
        ('myndaris.food.incident', "Incident"),
    ], "Type", required=True, readonly=True)
    res_id = fields.Many2oneReference("Record ID", model_field='res_model', required=True, index=True, readonly=True)
    record_name = fields.Char("Record", readonly=True)
    record_date = fields.Datetime("Date of the record", readonly=True)
    site_id = fields.Many2one(
        'myndaris.food.site', "Premises", required=True, index=True, ondelete='restrict', readonly=True)
    company_id = fields.Many2one(related='site_id.company_id', store=True, index=True)
    field_label = fields.Char("Data", readonly=True)
    old_value = fields.Text("Before", readonly=True)
    new_value = fields.Text("After", readonly=True)
    reason = fields.Char("Reason", readonly=True)
    user_id = fields.Many2one('res.users', "Corrected by", ondelete='restrict', readonly=True)
    create_date = fields.Datetime("Corrected on", readonly=True)

    def action_open_record(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'view_mode': 'form',
        }

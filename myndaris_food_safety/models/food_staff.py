from odoo import fields, models


class FoodStaff(models.Model):
    _name = 'myndaris.food.staff'
    _description = "Food Safety Staff Member"
    _order = 'name'

    name = fields.Char("Name", required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', "Company", required=True, index=True, default=lambda self: self.env.company)
    site_ids = fields.Many2many(
        'myndaris.food.site', 'myndaris_food_staff_site_rel', 'staff_id', 'site_id', "Premises",
        domain="[('company_id', '=', company_id)]",
        help="Where this person works. Leave it empty for all the premises.")
    user_id = fields.Many2one(
        'res.users', "Odoo user", domain=[('share', '=', False)],
        help="If this person has their own user, they are chosen automatically on the Today screen.")

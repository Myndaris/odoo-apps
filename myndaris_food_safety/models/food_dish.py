from odoo import api, fields, models
from odoo.exceptions import ValidationError


class FoodDishCategory(models.Model):
    _name = 'myndaris.food.dish.category'
    _description = "Dish Category"
    _order = 'sequence, id'

    name = fields.Char("Name", required=True, translate=True)
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one('res.company', "Company", index=True)


class FoodDish(models.Model):
    _name = 'myndaris.food.dish'
    _description = "Dish"
    _inherit = ['mail.thread']
    _order = 'category_id, sequence, name, id'

    name = fields.Char("Dish", required=True, translate=True, tracking=True)
    description = fields.Char("Description", translate=True, help="Shown to the customers under the name.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', "Company", required=True, index=True, default=lambda self: self.env.company)
    category_id = fields.Many2one('myndaris.food.dish.category', "Category", ondelete='restrict', index=True)
    site_ids = fields.Many2many(
        'myndaris.food.site', 'myndaris_food_dish_site_rel', 'dish_id', 'site_id', "Premises",
        domain="[('company_id', '=', company_id)]", help="Leave it empty if you serve it in all your premises.")
    product_tmpl_id = fields.Many2one(
        'product.template', "Odoo product", ondelete='set null', index='btree_not_null',
        help="Optional. Only to remember which product of the shop or the point of sale it is.")
    allergen_ids = fields.Many2many(
        'myndaris.food.allergen', 'myndaris_food_dish_allergen_rel', 'dish_id', 'allergen_id', "Contains",
        tracking=True)
    trace_ids = fields.Many2many(
        'myndaris.food.allergen', 'myndaris_food_dish_trace_rel', 'dish_id', 'allergen_id', "May contain traces of",
        tracking=True)
    is_checked = fields.Boolean(
        "Allergens checked", copy=False, tracking=True,
        help="Turn it on when somebody has checked the recipe and the labels of the ingredients. Only the "
             "checked dishes are shown to the customers.")
    checked_date = fields.Date("Checked on", readonly=True, copy=False)
    checked_by_id = fields.Many2one('res.users', "Checked by", readonly=True, copy=False, ondelete='set null')
    is_public = fields.Boolean("Show on the allergen page", default=True)

    @api.constrains('allergen_ids', 'trace_ids')
    def _check_traces(self):
        for dish in self:
            both = dish.allergen_ids & dish.trace_ids
            if both:
                raise ValidationError(self.env._(
                    "%(dish)s: choose either \"Contains\" or \"May contain traces of\" for %(allergens)s, not both.",
                    dish=dish.name, allergens=", ".join(both.mapped('name'))))

    @api.onchange('product_tmpl_id')
    def _onchange_product_tmpl_id(self):
        if self.product_tmpl_id and not self.name:
            self.name = self.product_tmpl_id.name

    @api.model_create_multi
    def create(self, vals_list):
        dishes = super().create(vals_list)
        dishes.filtered('is_checked')._food_stamp_check()
        return dishes

    def write(self, vals):
        changed = 'allergen_ids' in vals or 'trace_ids' in vals
        before = {dish: (dish.allergen_ids, dish.trace_ids) for dish in self} if changed else {}
        result = super().write(vals)
        if vals.get('is_checked'):
            self._food_stamp_check()
        elif changed and 'is_checked' not in vals:
            # Whoever changes the allergens of a checked dish is checking it again
            self.filtered(
                lambda dish: dish.is_checked and before[dish] != (dish.allergen_ids, dish.trace_ids))._food_stamp_check()
        return result

    def _food_stamp_check(self):
        if self:
            super().write({'checked_date': fields.Date.context_today(self), 'checked_by_id': self.env.uid})

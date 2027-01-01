from odoo import fields, models


class RecipeStep(models.Model):
    _name = 'myndaris.recipe.step'
    _description = "Recipe Step"
    _inherit = ['image.mixin']
    _order = 'sequence, id'

    recipe_id = fields.Many2one('myndaris.recipe', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Title", translate=True, copy=True)
    description = fields.Text(string="Instructions", required=True, translate=True)
    timer = fields.Integer(
        string="Timer (min)", help="If the step needs a wait, the cooking mode offers a timer with these minutes.")

    _sql_constraints = [
        ('timer_not_negative', 'CHECK(timer >= 0)', "The minutes of the timer cannot be negative."),
    ]

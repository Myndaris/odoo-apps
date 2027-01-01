from odoo import fields, models


class RecipeDiet(models.Model):
    _name = 'myndaris.recipe.diet'
    _description = "Recipe Diet"
    _order = 'sequence, name, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    # Values of https://schema.org/RestrictedDiet
    schema_type = fields.Selection([
        ('DiabeticDiet', "Diabetic"),
        ('GlutenFreeDiet', "Gluten-free"),
        ('HalalDiet', "Halal"),
        ('HinduDiet', "Hindu"),
        ('KosherDiet', "Kosher"),
        ('LowCalorieDiet', "Low in calories"),
        ('LowFatDiet', "Low in fat"),
        ('LowLactoseDiet', "Low in lactose"),
        ('LowSaltDiet', "Low in salt"),
        ('VeganDiet', "Vegan"),
        ('VegetarianDiet', "Vegetarian"),
    ], string="Type for Search Engines", help="Leave it empty if none of them is exactly this diet.")
    recipe_ids = fields.Many2many(
        'myndaris.recipe', 'myndaris_recipe_diet_rel', 'diet_id', 'recipe_id', string="Recipes")

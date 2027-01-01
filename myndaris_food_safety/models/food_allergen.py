from odoo import fields, models

# The 14 groups of Annex II of Regulation (EU) No 1169/2011 (https://eur-lex.europa.eu/eli/reg/2011/1169/oj)
ICONS = (
    'gluten', 'crustaceans', 'eggs', 'fish', 'peanuts', 'soybeans', 'milk', 'nuts', 'celery', 'mustard',
    'sesame', 'sulphites', 'lupin', 'molluscs')


class FoodAllergen(models.Model):
    _name = 'myndaris.food.allergen'
    _description = "Allergen"
    _order = 'sequence, id'

    name = fields.Char("Name", required=True, translate=True)
    code = fields.Selection([(code, code.capitalize()) for code in ICONS], "Icon")
    description = fields.Char("Details", translate=True)
    sequence = fields.Integer(default=100)

    def _get_icon_url(self):
        self.ensure_one()
        return f"/myndaris_food_safety/static/img/allergens/{self.code or 'other'}.svg"

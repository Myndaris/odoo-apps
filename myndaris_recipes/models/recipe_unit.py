from odoo import api, fields, models


class RecipeUnit(models.Model):
    _name = 'myndaris.recipe.unit'
    _description = "Recipe Unit"
    _order = 'sequence, name, id'

    name = fields.Char(required=True, translate=True, help="As it is written after 1, for example: slice.")
    name_plural = fields.Char(
        string="Plural", translate=True,
        help="As it is written after 2, for example: slices. Leave it empty if it does not change.")
    other_names = fields.Char(
        translate=True,
        help='Other ways to write it, separated by commas, for example: gr, grams. "Paste a recipe" recognises them.')
    use_fractions = fields.Boolean(
        string="Fractions", default=True,
        help="Write ½ instead of 0.5. It is natural for spoons or cups, but not for grams.")
    sequence = fields.Integer(default=10)

    @api.model
    def _get_link_word(self):
        """ Return the word between a unit and an ingredient in the languages that need one: "2 dientes de ajo". """
        return self.env._("%(unit)s %(name)s", unit='', name='').strip()

    @api.model
    def _get_unit_by_text(self):
        """ Return the units by all their names in lower case and without a final dot, in all the active languages. """
        units = {}
        for code, _name in self.env['res.lang'].get_installed():
            for unit in self.with_context(lang=code).search([]):
                for name in (unit.name, unit.name_plural, *(unit.other_names or '').split(',')):
                    if name and name.strip():
                        units.setdefault(name.strip().rstrip('.').lower(), unit.with_env(self.env))
        return units

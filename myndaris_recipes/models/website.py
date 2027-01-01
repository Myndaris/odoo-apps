from odoo import fields, models


class Website(models.Model):
    _inherit = 'website'

    myndaris_recipes_credit = fields.Boolean(string="Show a small 'Powered by Myndaris' link under the recipes")

    def _get_myndaris_recipes_domain(self):
        """ Return the domain of the recipes that the visitors of this website can see. """
        self.ensure_one()
        return [('is_published', '=', True), ('website_id', 'in', (False, self.id))]

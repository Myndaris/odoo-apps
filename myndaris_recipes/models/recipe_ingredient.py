from babel.numbers import format_decimal

from odoo import api, fields, models
from odoo.tools.misc import babel_locale_parse, get_lang

FRACTIONS = [
    (1 / 8, '⅛', '1/8'),
    (1 / 4, '¼', '1/4'),
    (1 / 3, '⅓', '1/3'),
    (1 / 2, '½', '1/2'),
    (2 / 3, '⅔', '2/3'),
    (3 / 4, '¾', '3/4'),
]


def format_number(env, value, decimals, lang=None):
    """ Return the number without useless zeros, with the decimal separator of the language. """
    locale = babel_locale_parse(lang or get_lang(env).code)
    return format_decimal(value, format='0.' + '#' * decimals, locale=locale)


class ProductReference(fields.Reference):
    """ Reference to a product that is empty, instead of failing, if the products are uninstalled. """

    def convert_to_record(self, value, record):
        if value and value.split(',')[0] not in record.env:
            return None
        return super().convert_to_record(value, record)


class RecipeIngredient(models.Model):
    _name = 'myndaris.recipe.ingredient'
    _description = "Recipe Ingredient"
    _order = 'sequence, id'

    recipe_id = fields.Many2one('myndaris.recipe', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    display_type = fields.Selection([('section', "Group title")])
    quantity = fields.Float(help="For half, write 0.5. Leave it at 0 if there is no quantity, for example: salt.")
    unit_id = fields.Many2one(
        'myndaris.recipe.unit', string="Unit", ondelete='restrict', index='btree_not_null',
        help="Leave it empty for what is counted, for example: 2 eggs.")
    name = fields.Char(string="Ingredient", required=True, translate=True, copy=True)
    note = fields.Char(translate=True)
    product_ref = ProductReference(
        selection='_selection_product_ref', string="Shop Product",
        help="Product of your online shop. Visitors see it at the end of the recipe if it is published.")

    _sql_constraints = [
        ('quantity_not_negative', 'CHECK(quantity >= 0)', "The quantities cannot be negative."),
    ]

    @api.model
    def _selection_product_ref(self):
        return [('product.template', "Product")] if 'product.template' in self.env else []

    def _format_quantity(self, plain=False):
        """ Return the quantity as cooks write it: "1½" for spoons or eggs, "0.25" for kilos.

        :param bool plain: write "1 1/2" instead of "1½", for the programs that read the page.
        """
        self.ensure_one()
        if not self.quantity:
            return ''
        if not self.unit_id or self.unit_id.use_fractions:
            whole = int(self.quantity)
            for number, sign, plain_sign in FRACTIONS:
                if abs(self.quantity - whole - number) < 0.01:
                    if not whole:
                        return plain_sign if plain else sign
                    return f'{whole} {plain_sign}' if plain else f'{whole}{sign}'
        return format_number(self.env, self.quantity, 2, lang='en_US' if plain else None)

    def _get_unit_name(self):
        self.ensure_one()
        if self.quantity > 1 and self.unit_id.name_plural:
            return self.unit_id.name_plural
        return self.unit_id.name or ''

    def _get_link_word(self):
        """ Return the word that joins the unit and the name, or an empty text for names such as "(400 g) de tomate". """
        self.ensure_one()
        return self.unit_id._get_link_word() if self.unit_id and not self.name.startswith('(') else ''

    def _get_text(self):
        """ Return the whole ingredient in one line, for example "200 g flour, sifted". """
        self.ensure_one()
        amount = [self._format_quantity(plain=True), self._get_unit_name(), self._get_link_word()] if self.quantity else []
        text = ' '.join(filter(None, [*amount, self.name]))
        return f'{text}, {self.note}' if self.note else text

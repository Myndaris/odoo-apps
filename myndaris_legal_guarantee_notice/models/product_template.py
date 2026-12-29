import base64

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare, formatLang
from odoo.tools.misc import limited_field_access_token

from . import garan_label


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    myndaris_garan_years = fields.Float(
        string="Guarantee of Durability (Years)", digits=(4, 1), copy=False,
        help="Only when the producer offers a commercial guarantee of durability at no additional "
             "cost, covering the entire good and for more than two years. Half years are allowed.")
    myndaris_garan_brand = fields.Char(
        string="Brand/Trademark", copy=False,
        help="Name of the producer that offers the guarantee, as it is written on the label.")
    myndaris_garan_model = fields.Char(
        string="Model Identifier", copy=False,
        help="Model for which the producer offers the guarantee, as it is written on the label.")
    myndaris_garan_label = fields.Binary(
        string="GARAN Label", compute='_compute_myndaris_garan_label', store=True)
    myndaris_garan_nested_label = fields.Binary(
        string="Compact GARAN Label", compute='_compute_myndaris_garan_label', store=True)

    @api.depends('myndaris_garan_years', 'myndaris_garan_brand', 'myndaris_garan_model')
    def _compute_myndaris_garan_label(self):
        for product in self:
            years = product.myndaris_garan_years
            brand = product.myndaris_garan_brand
            model = product.myndaris_garan_model
            if not years or product._myndaris_get_garan_error():
                # Also while the form is being filled in.
                product.myndaris_garan_label = False
                product.myndaris_garan_nested_label = False
                continue
            product.myndaris_garan_label = base64.b64encode(
                garan_label.draw_label(years, brand.strip(), model.strip()))
            product.myndaris_garan_nested_label = base64.b64encode(
                garan_label.draw_nested_label(years))

    @api.constrains('myndaris_garan_years', 'myndaris_garan_brand', 'myndaris_garan_model')
    def _check_myndaris_garan(self):
        for product in self:
            error = product.myndaris_garan_years and product._myndaris_get_garan_error()
            if error:
                raise ValidationError(error)

    def _myndaris_get_garan_error(self):
        """ Return why the label cannot be shown, or False if everything is right. """
        self.ensure_one()
        years = self.myndaris_garan_years
        if float_compare(years, 2, precision_digits=1) <= 0:
            return self.env._(
                "The GARAN label is only for guarantees of durability of more than two years. "
                "Leave the years at 0 if the producer does not offer one.")
        if float_compare(years, 99.5, precision_digits=1) > 0:
            return self.env._("The guarantee of durability cannot be longer than 99.5 years.")
        if float_compare(years * 2, round(years * 2), precision_digits=1):
            return self.env._(
                "The GARAN label only allows whole or half years, for example 3 or 2.5.")
        brand = (self.myndaris_garan_brand or '').strip()
        model = (self.myndaris_garan_model or '').strip()
        if not brand or not model:
            return self.env._(
                "The GARAN label needs the brand of the producer and the model identifier.")
        missing_characters = garan_label.get_missing_characters(brand + model)
        if missing_characters:
            return self.env._(
                "The GARAN label cannot show these characters: %s. "
                "Write the brand and the model identifier with Latin, Greek or Cyrillic letters.",
                ' '.join(missing_characters))
        if not garan_label.do_texts_fit(brand, model):
            return self.env._(
                "The brand and the model identifier are too long for the GARAN label, "
                "where the size of the letters cannot be changed.")
        return False

    def _myndaris_is_goods(self):
        """ Tell whether the notice applies: it is about goods, not about services. """
        self.ensure_one()
        if self.type == 'combo':
            # sudo: visitors cannot read the choices of a combo; only their type is used.
            choices = self.sudo().combo_ids.combo_item_ids.product_id
            return any(product.type != 'service' for product in choices)
        return self.type != 'service'

    def _myndaris_get_garan_values(self):
        """ Return the values of the GARAN label of the product, or False if it has none. """
        self.ensure_one()
        # sudo: a cart can hold products that the visitor cannot read, such as the unpublished
        # choices of a combo. Only what is written on the label is shown.
        product = self.sudo()
        # The values stay in the product, without being shown, if it becomes a service or a combo.
        if not product.myndaris_garan_years or product.type != 'consu':
            return False
        years = formatLang(
            self.env, product.myndaris_garan_years,
            digits=0 if product.myndaris_garan_years.is_integer() else 1)
        return {
            'name': product.name,
            'label_url': product._myndaris_get_garan_url('myndaris_garan_label'),
            'nested_label_url': product._myndaris_get_garan_url('myndaris_garan_nested_label'),
            'summary': self.env._("GARAN label: %s-year producer guarantee of durability", years),
            'description': self.env._(
                "Commercial guarantee of durability of %(years)s years, offered by the producer at "
                "no additional cost and covering the entire good. Brand: %(brand)s. "
                "Model: %(model)s.",
                years=years, brand=product.myndaris_garan_brand,
                model=product.myndaris_garan_model),
        }

    def _myndaris_get_garan_url(self, field_name):
        self.ensure_one()
        # The scope is the one that the /web/image route checks.
        token = limited_field_access_token(self, field_name, scope='binary')
        return f"{self.env['website'].image_url(self, field_name)}&access_token={token}"

from odoo import models
from odoo.http import request


class WebsiteSnippetFilter(models.Model):
    _inherit = 'website.snippet.filter'

    def _filter_records_to_values(self, records, **options):
        """Add the lowest price before the reduction to the products shown without their variants.

        `website_sale` computes their price from the product template, which has no history: use the
        lowest price of all the variants, as in the shop page.
        """
        res = super()._filter_records_to_values(records, **options)
        if (
            options.get('is_sample')
            or (self.model_name or options.get('res_model')) != 'product.product'
        ):
            return res

        template_values = {
            values['_record'].id: values for values in res
            if values['_record']._name == 'product.template' and (
                values.get('has_discounted_price')
                or (values.get('compare_list_price') or 0) > values['price']
            )
        }
        website = self.env.website
        if (
            template_values
            and website.myndaris_lowest_price_enabled
            and website.myndaris_lowest_price_in_shop
        ):
            templates = self.env['product.template'].browse(template_values)
            texts = templates._myndaris_get_lowest_price_texts(
                request.pricelist, request.fiscal_position, website)
            for template_id, text in texts.items():
                template_values[template_id]['myndaris_lowest_price'] = text
        return res

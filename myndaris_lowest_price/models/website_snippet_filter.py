from odoo import models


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
            if values.get('has_discounted_price') and values['_record']._name == 'product.template'
        }
        website = self.env['website'].get_current_website()
        if (
            template_values
            and website.myndaris_lowest_price_enabled
            and website.myndaris_lowest_price_in_shop
        ):
            templates = self.env['product.template'].browse(template_values)
            for template_id, text in templates._myndaris_get_lowest_price_texts(website).items():
                template_values[template_id]['myndaris_lowest_price'] = text
        return res

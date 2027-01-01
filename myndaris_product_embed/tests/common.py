from odoo.fields import Command


class ProductEmbedCase:
    """ A shop with a published product, another one that is not, and an embed of the first one. """

    @classmethod
    def _create_shop(cls):
        cls.website = cls.env['website'].search([], limit=1)
        cls.website.sequence = -1
        cls.public_user = cls.website.user_id
        cls.lamp, cls.vase, cls.draft = cls.env['product.template'].create([
            {'name': "Reed Lamp", 'list_price': 40.0, 'is_published': True, 'taxes_id': [Command.clear()]},
            {'name': "Clay Vase", 'list_price': 25.0, 'is_published': True, 'taxes_id': [Command.clear()]},
            {'name': "Secret Chair", 'list_price': 90.0, 'is_published': False, 'taxes_id': [Command.clear()]},
        ])
        cls.embed = cls.env['myndaris.product.embed'].create({
            'website_id': cls.website.id,
            'product_ids': [Command.set(cls.lamp.ids)],
        })
        # Without price lists the prices are those of the products.
        cls._set_feature('product.group_product_pricelist', False)
        cls._set_feature('website_sale.group_product_price_comparison', False)

    @classmethod
    def _set_feature(cls, xmlid, is_enabled):
        group = cls.env.ref(xmlid)
        users = cls.env.ref('base.group_user') + cls.env.ref('base.group_portal') + cls.env.ref('base.group_public')
        if is_enabled:
            users._apply_group(group)
        else:
            users._remove_group(group)

    @classmethod
    def _create_pricelist(cls, name, discount, **values):
        return cls.env['product.pricelist'].create({
            'name': name,
            'currency_id': cls.website.company_id.currency_id.id,
            'item_ids': [Command.create({
                'applied_on': '3_global', 'compute_price': 'percentage', 'percent_price': discount})],
            **values,
        })

    def _hide_zero_prices(self):
        self.website.prevent_zero_price_sale = True

    def _get_cards(self, embed=None):
        return (embed or self.embed)._as_visitor()._get_cards()

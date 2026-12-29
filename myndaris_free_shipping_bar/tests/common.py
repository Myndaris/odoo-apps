from odoo.fields import Command

from odoo.addons.website_sale.tests.common import WebsiteSaleCommon


class FreeShippingBarCommon(WebsiteSaleCommon):
    # The tests change websites, delivery methods and taxes, not only what a salesman can change.
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Taxes need a country.
        if not cls.env.company.country_id:
            cls.env.company.country_id = cls.country_us
        cls.website.write({
            'myndaris_fsb_enabled': True,
            'myndaris_fsb_without_address': True,
            'myndaris_fsb_text_missing': False,
            'myndaris_fsb_text_reached': False,
        })
        cls.country_es = cls.env.ref('base.es')
        cls.country_fr = cls.env.ref('base.fr')
        cls.partner.country_id = cls.country_es
        cls.product.write({'list_price': 20.0, 'taxes_id': [Command.clear()]})
        # The only published method: 5 $, and free from 100 $.
        cls.carrier.write({'name': "Standard", 'free_over': True, 'amount': 100.0})
        cls.carrier.fixed_price = 5.0
        cls.carrier.product_id.taxes_id = [Command.clear()]
        cls.order = cls._create_order()

    @classmethod
    def _create_order(cls, quantity=1, **values):
        return cls.env['sale.order'].create({
            'partner_id': cls.partner.id,
            'website_id': cls.website.id,
            'order_line': [Command.create({
                'product_id': cls.product.id,
                'product_uom_qty': quantity,
            })],
            **values,
        })

    @classmethod
    def _create_carrier(cls, **values):
        return cls._prepare_carrier(
            cls._prepare_carrier_product(), **{'fixed_price': 5.0, **values})

    def _get_bar(self, order=None):
        return (order or self.order)._myndaris_get_free_shipping_bar()

    def _get_text(self, order=None):
        """Return the text of the bar with normal spaces, to compare amounts."""
        return self._get_bar(order)['text'].replace('\N{NO-BREAK SPACE}', ' ')

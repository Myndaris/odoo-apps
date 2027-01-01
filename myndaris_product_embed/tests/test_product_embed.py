from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.myndaris_product_embed.models.product_embed import _get_ink, _get_luminance
from odoo.addons.myndaris_product_embed.tests.common import ProductEmbedCase


@tagged('-at_install', 'post_install')
class TestProductEmbed(ProductEmbedCase, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._create_shop()

    def test_defaults(self):
        self.assertEqual(self.embed.name, "Reed Lamp")
        self.assertEqual(self.embed.layout, 'card')
        self.assertFalse(self.embed.show_credit)
        self.assertEqual(len(self.embed.key), 12)
        several = self.embed.create({'product_ids': [Command.set((self.lamp + self.vase).ids)]})
        self.assertIn("1", several.name)
        self.assertNotEqual(several.key, self.embed.key)

    def test_code(self):
        base_url = self.website.get_base_url()
        iframe, script = self.embed.code.split('\n')
        self.assertIn(f'src="{base_url}/product-embed/{self.embed.key}"', iframe)
        self.assertIn('title="Reed Lamp – ', iframe)
        self.assertIn(f'src="{base_url}/myndaris_product_embed/static/src/embed/resize.js"', script)
        self.embed.adjust_height = False
        self.assertNotIn('<script', self.embed.code)
        self.lamp.name = 'Lamp "><script>alert(1)</script>'
        self.embed.invalidate_recordset(['code'])
        self.assertNotIn('<script', self.embed.code)

    def test_only_published_products(self):
        self.embed.product_ids += self.vase + self.draft
        self.assertEqual({card['name'] for card in self._get_cards()}, {"Reed Lamp", "Clay Vase"})
        self.assertIn("Secret Chair", self.embed.notice)
        self.draft.is_published = True
        self.embed.invalidate_recordset(['notice'])
        self.assertFalse(self.embed.notice)
        self.lamp.sale_ok = False
        self.assertNotIn("Reed Lamp", [card['name'] for card in self._get_cards()])
        self.vase.active = False
        self.assertNotIn("Clay Vase", [card['name'] for card in self._get_cards()])

    def test_products_of_other_website(self):
        self.lamp.website_id = self.env['website'].create({'name': "Other"})
        self.assertFalse(self._get_cards())
        self.assertIn("Reed Lamp", self.embed.notice)

    def test_private_shop(self):
        self.website.ecommerce_access = 'logged_in'
        self.assertFalse(self._get_cards())
        self.assertTrue(self.embed.notice)

    def test_category(self):
        parent = self.env['product.public.category'].create({'name': "Home"})
        child = self.env['product.public.category'].create({'name': "Lights", 'parent_id': parent.id})
        embed = self.embed.create({'source': 'category', 'category_id': parent.id, 'max_products': 1})
        self.assertEqual(embed.name, "Home")
        self.assertTrue(embed.notice, "There are no products yet")
        self.lamp.public_categ_ids = child
        (self.vase + self.draft).public_categ_ids = parent
        self.lamp.website_sequence, self.vase.website_sequence = 1, 2
        self.website.shop_default_sort = 'website_sequence asc'
        self.assertEqual([card['name'] for card in self._get_cards(embed)], ["Reed Lamp"])
        embed.max_products = 5
        self.assertEqual([card['name'] for card in self._get_cards(embed)], ["Reed Lamp", "Clay Vase"])

    def test_plain_price(self):
        card, = self._get_cards()
        self.assertIn("40.00", card['price'])
        self.assertFalse(card['old_price'])
        self.embed.show_price = False
        self.assertNotIn('price', self._get_cards()[0])

    def test_reduced_price(self):
        self._set_feature('product.group_product_pricelist', True)
        self._create_pricelist("Spring", 25.0, sequence=-10, selectable=True, website_id=self.website.id)
        card, = self._get_cards()
        self.assertIn("30.00", card['price'])
        self.assertIn("40.00", card['old_price'])
        self.embed.show_old_price = False
        self.assertFalse(self._get_cards()[0]['old_price'])

    def test_price_of_visitor(self):
        """ The price list of the user who looks at the cards is not used. """
        self._set_feature('product.group_product_pricelist', True)
        self._create_pricelist("Public", 0.0, sequence=-10, selectable=True, website_id=self.website.id)
        user = new_test_user(self.env, 'embed_reseller', groups='base.group_portal')
        user.partner_id.property_product_pricelist = self._create_pricelist("Resellers", 50.0, selectable=False)
        self.assertIn("40.00", self.embed.with_user(user).sudo()._as_visitor()._get_cards()[0]['price'])

    def test_internal_price_list(self):
        """ Neither the prices of an internal list nor those of a single country are published as the public ones. """
        self._set_feature('product.group_product_pricelist', True)
        self.env['product.pricelist'].search([]).active = False
        self._create_pricelist("Resellers", 30.0, sequence=-30, selectable=False, website_id=False)
        self.assertIn("40.00", self._get_cards()[0]['price'])
        self._create_pricelist(
            "United States", 10.0, sequence=-20, selectable=True, website_id=self.website.id,
            country_group_ids=[Command.create({
                'name': "United States", 'country_ids': [Command.set(self.env.ref('base.us').ids)]})])
        self._create_pricelist("Public", 5.0, sequence=-10, selectable=True, website_id=self.website.id)
        self.env.invalidate_all()
        self.assertIn("38.00", self._get_cards()[0]['price'])

    def test_compared_price(self):
        self.lamp.compare_list_price = 55.0
        self.assertFalse(self._get_cards()[0]['old_price'])
        self._set_feature('website_sale.group_product_price_comparison', True)
        self.assertIn("55.00", self._get_cards()[0]['old_price'])
        self.lamp.compare_list_price = 35.0
        self.assertFalse(self._get_cards()[0]['old_price'], "It is not a reduction")

    def test_taxes(self):
        tax = self.env['account.tax'].create({
            'name': "Embed 10%", 'amount': 10.0, 'type_tax_use': 'sale', 'price_include_override': 'tax_excluded',
            'company_id': self.website.company_id.id,
        })
        self.lamp.taxes_id = tax
        self.website.show_line_subtotals_tax_selection = 'tax_included'
        self.assertIn("44.00", self._get_cards()[0]['price'])
        self.website.show_line_subtotals_tax_selection = 'tax_excluded'
        self.assertIn("40.00", self._get_cards()[0]['price'])

    def test_hidden_zero_price(self):
        self.lamp.list_price = 0.0
        self.assertIn("0.00", self._get_cards()[0]['price'])
        self._hide_zero_prices()
        card, = self._get_cards()
        self.assertNotIn('price', card)
        self.assertEqual(card['price_note'], self.website.prevent_zero_price_sale_text)

    def test_availability(self):
        if 'allow_out_of_stock_order' not in self.lamp._fields:
            self.assertNotIn('stock_state', self._get_cards()[0], "Without the stock of the shop nothing is said")
            return
        self.lamp.write({
            'is_storable': True, 'allow_out_of_stock_order': False, 'show_availability': True,
            'available_threshold': 5.0})
        self.assertEqual(self._get_cards()[0]['stock_state'], 'out')
        self._set_stock(self.lamp.product_variant_id, 3)
        self.assertEqual(self._get_cards()[0]['stock_state'], 'low')
        self.assertIn("3", self._get_cards()[0]['stock_text'])
        self._set_stock(self.lamp.product_variant_id, 20)
        self.assertEqual(self._get_cards()[0]['stock_state'], 'in')
        self.embed.show_availability = False
        self.assertNotIn('stock_state', self._get_cards()[0])

    def _set_stock(self, product, quantity):
        self.env['stock.quant'].with_context(inventory_mode=True).create({
            'product_id': product.id,
            'location_id': self.env['stock.warehouse'].search([
                ('company_id', '=', self.website.company_id.id)], limit=1).lot_stock_id.id,
            'inventory_quantity': quantity,
        }).action_apply_inventory()
        self.env.invalidate_all()

    def test_allowed_websites(self):
        self.assertEqual(self.embed._get_frame_ancestors(), '*')
        self.embed.allowed_domains = "https://www.garden-blog.com/spring/\npress.example.com, localhost:8080"
        self.assertEqual(
            self.embed._get_allowed_hosts(), ['garden-blog.com', 'press.example.com', 'localhost:8080'])
        sources = self.embed._get_frame_ancestors().split()
        self.assertIn("'self'", sources)
        self.assertIn('http://garden-blog.com', sources)
        self.assertIn('http://*.garden-blog.com', sources)
        self.assertNotIn('*', sources)
        self.embed.allowed_domains = "peña.es"
        self.assertEqual(self.embed._get_allowed_hosts(), ['xn--pea-8ma.es'])
        too_many = ' '.join(f'blog{number}.com' for number in range(31))
        for wrong in (
            "blog", "'none'", "example.com;script-src", "https://", "exa_mple.com/ *", "a.com:99999", too_many,
        ):
            with self.subTest(wrong=wrong), self.assertRaises(ValidationError):
                self.embed.allowed_domains = wrong

    def test_constraints(self):
        for values in (
            {'product_ids': [Command.clear()]},
            {'color_button': 'red;}'},
            {'color_background': '#12345'},
            {'reference': 'garden blog'},
            {'reference': 'a&utm_source=b'},
            {'source': 'category', 'max_products': 0},
            {'source': 'category', 'max_products': 50},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.embed.write(values)

    def test_texts_are_readable(self):
        for color in ('#FFFFFF', '#000000', '#0E7C6F', '#767676', '#FFD84D', '#7F7F7F', '#C93F52', '#808000'):
            luminances = sorted((_get_luminance(color), _get_luminance(_get_ink(color))))
            self.assertGreaterEqual((luminances[1] + 0.05) / (luminances[0] + 0.05), 4.5, color)

    def test_product_link(self):
        visitor = self.embed._as_visitor()
        self.assertTrue(visitor._get_product_link(self.lamp).endswith(self.lamp.website_url))
        self.embed.reference = 'garden-blog'
        self.assertTrue(visitor._get_product_link(self.lamp).endswith('?ref=garden-blog'))
        self.embed.is_sales_source = True
        self.assertIn('utm_source=garden-blog', visitor._get_product_link(self.lamp))
        spanish = self.env['res.lang']._activate_lang('es_ES')
        self.website.language_ids += spanish
        self.embed.lang_id = spanish
        self.assertIn(f'/{spanish.url_code}/shop/', visitor._get_product_link(self.lamp))
        self.website.language_ids -= spanish
        visitor = self.embed._as_visitor()
        self.assertNotIn(f'/{spanish.url_code}/shop/', visitor._get_product_link(self.lamp), "It would be an error page")
        self.assertEqual(visitor.env.lang, self.website.default_lang_id.code)

    def test_open_from_product(self):
        action = self.vase.action_myndaris_product_embed()
        embed = self.env['myndaris.product.embed'].browse(action['res_id'])
        self.assertEqual(embed.product_ids, self.vase)
        self.assertEqual(self.vase.myndaris_embed_count, 1)
        self.assertEqual(self.vase.action_myndaris_product_embed()['res_id'], embed.id, "The same one is opened")
        embed.copy()
        self.assertFalse(self.vase.action_myndaris_product_embed()['res_id'], "Both are listed")
        self.vase.invalidate_recordset(['myndaris_embed_count'])
        self.assertEqual(self.vase.myndaris_embed_count, 2)
        together = (self.lamp + self.vase).action_myndaris_product_embed()
        embed = self.env['myndaris.product.embed'].browse(together['res_id'])
        self.assertEqual((embed.product_ids, embed.layout), (self.lamp + self.vase, 'grid'))

    def test_open_from_product_of_a_group(self):
        """ The button of a product gives its own code, although the product is also in a group. """
        together = (self.lamp + self.vase).action_myndaris_product_embed()
        self.assertEqual(self.vase.myndaris_embed_count, 0)
        action = self.vase.action_myndaris_product_embed()
        self.assertNotEqual(action['res_id'], together['res_id'])
        self.assertEqual(self.env['myndaris.product.embed'].browse(action['res_id']).product_ids, self.vase)
        self.assertEqual(action['context']['default_product_ids'], self.vase.ids)

    def test_open_from_category(self):
        category = self.env['product.public.category'].create({'name': "Lights"})
        embed = self.env['myndaris.product.embed'].browse(category.action_myndaris_product_embed()['res_id'])
        self.assertEqual((embed.source, embed.category_id), ('category', category))
        self.assertEqual(category.myndaris_embed_count, 1)

    def test_copy(self):
        self.embed.reference = 'garden-blog'
        copy = self.embed.copy()
        self.assertEqual(copy.product_ids, self.lamp)
        self.assertNotEqual(copy.key, self.embed.key)
        self.assertFalse(copy.reference)

    def test_access_rights(self):
        employee = new_test_user(self.env, 'embed_employee', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.embed.with_user(employee).read(['name'])
        for name, group, menu in (
            ('sales', 'sales_team.group_sale_manager', 'product_embed_menu'),
            ('web', 'website.group_website_designer', 'product_embed_content_menu'),
        ):
            user = new_test_user(self.env, f'embed_{name}', groups=f'base.group_user,{group}')
            embed = self.embed.with_user(user).create({'product_ids': [Command.set(self.lamp.ids)]})
            self.assertTrue(embed.code)
            self.assertFalse(embed.notice)
            self.assertEqual(embed.visit_count, 0)
            self.assertIn(
                self.env.ref(f'myndaris_product_embed.{menu}').id,
                self.env['ir.ui.menu'].with_user(user)._visible_menu_ids())
            with self.assertRaises(AccessError):
                self.env['myndaris.product.embed.stat'].with_user(user).create({
                    'embed_id': embed.id, 'product_tmpl_id': self.lamp.id, 'date': '2026-01-01', 'total': 5})

    def test_other_company(self):
        company = self.env['res.company'].create({'name': "Other Company"})
        website = self.env['website'].create({'name': "Other", 'company_id': company.id})
        embed = self.embed.create({'website_id': website.id, 'product_ids': [Command.set(self.lamp.ids)]})
        user = new_test_user(self.env, 'embed_manager', groups='base.group_user,sales_team.group_sale_manager')
        self.assertNotIn(embed, self.env['myndaris.product.embed'].with_user(user).search([]))

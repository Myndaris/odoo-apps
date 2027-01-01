from lxml import html

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

CREDIT = '<a href="https://myndaris.com/" target="_blank" rel="nofollow noopener">Powered by Myndaris</a>'


@tagged('post_install', '-at_install')
class TestAllergenPage(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['myndaris.food.site'].search([]).allergen_page = False
        cls.site = cls.env['myndaris.food.site'].create({
            'name': "Harbour Bistro", 'allergen_page': True, 'responsible_id': cls.env.ref('base.user_admin').id})
        ref = cls.env.ref
        cls.milk = ref('myndaris_food_safety.allergen_milk')
        cls.eggs = ref('myndaris_food_safety.allergen_eggs')
        Dish = cls.env['myndaris.food.dish']
        cls.cake = Dish.create({
            'name': "Lemon cake", 'allergen_ids': [(4, cls.eggs.id)], 'trace_ids': [(4, cls.milk.id)], 'is_checked': True})
        cls.salad = Dish.create({'name': "Green salad", 'is_checked': True})
        cls.unchecked = Dish.create({'name': "Secret stew"})
        cls.hidden = Dish.create({'name': "Staff meal", 'is_checked': True, 'is_public': False})

    def _open(self, query=''):
        return self.url_open(self.site._get_allergen_path() + query, timeout=60)

    def _get_shown(self, query=''):
        """Names of the dishes that the visitor sees."""
        page = html.fromstring(self._open(query).text)
        return page.xpath("//div[contains(@class, 'o_mfs_item') and not(contains(@class, 'd-none'))]//h3/text()")

    def test_page_shows_only_checked_dishes(self):
        response = self._open()
        self.assertEqual(response.status_code, 200)
        self.assertIn("Lemon cake", response.text)
        self.assertIn("Green salad", response.text)
        self.assertNotIn("Secret stew", response.text)
        self.assertNotIn("Staff meal", response.text)
        self.assertIn("May contain traces of", response.text)

    def test_filter_also_hides_traces(self):
        self.assertEqual(sorted(self._get_shown()), ["Green salad", "Lemon cake"])
        for allergen in (self.milk, self.eggs):
            self.assertEqual(self._get_shown(f'?without={allergen.id}'), ["Green salad"])
        for wrong in ('?without=abc', '?without=-1', '?without=' + '9' * 5000, '?without=999999&without=%00'):
            self.assertIn("Lemon cake", self._get_shown(wrong), wrong[:30])

    def test_page_off_by_default(self):
        site = self.env['myndaris.food.site'].create({
            'name': "Private kitchen", 'responsible_id': self.env.ref('base.user_admin').id})
        self.assertFalse(site.allergen_page)
        self.assertEqual(self.url_open(site._get_allergen_path(), timeout=60).status_code, 404)
        self.assertEqual(self.url_open('/food-allergens/nothing', timeout=60).status_code, 404)
        self.site.allergen_page = False
        self.assertEqual(self._open().status_code, 404)
        self.assertEqual(self.url_open('/food-allergens', timeout=60).status_code, 404)

    def test_index(self):
        self.assertIn("Lemon cake", self.url_open('/food-allergens', timeout=60).text, "Only one: go straight to it")
        self.site.copy({'name': "Second Bistro", 'allergen_page': True})
        text = self.url_open('/food-allergens', timeout=60).text
        self.assertIn("Harbour Bistro", text)
        self.assertIn("Second Bistro", text)
        self.assertIn(self.site._get_allergen_path(), self.url_open('/sitemap.xml', timeout=60).text)

    def test_other_website_and_other_premises(self):
        website = self.env['website'].create({'name': "Another website"})
        self.site.website_id = website
        self.assertEqual(self._open().status_code, 404)
        self.site.website_id = False
        self.salad.site_ids = self.site.copy()
        self.assertNotIn("Green salad", self._open().text)

    def test_other_company(self):
        """Premises without a website are only shown on the websites of their company."""
        company = self.env['res.company'].create({'name': "Another company"})
        self.site.company_id = company
        self.assertEqual(self._open().status_code, 404)
        self.assertFalse(self.site.allergen_page_url, "There is no website for them yet")
        self.site.website_id = self.env['website'].search([], limit=1, order='sequence, id')
        self.assertTrue(self.site.allergen_page_url)
        self.assertEqual(self._open().status_code, 200)

    def test_standard_text_is_translated(self):
        self.assertIn("If you have an allergy or an intolerance", self._open().text)
        spanish = self.env['res.lang']._activate_lang('es_ES')
        self.env['ir.module.module']._load_module_terms(['myndaris_food_safety'], ['es_ES'])
        self.env['website'].search([]).language_ids = [(4, spanish.id)]
        response = self.url_open(f'/{spanish.url_code}{self.site._get_allergen_path()}', timeout=60)
        self.assertIn("Si tienes alguna alergia o intolerancia", response.text)
        self.site.allergen_note = "Ask for Marta"
        text = self._open().text
        self.assertIn("Ask for Marta", text)
        self.assertNotIn("If you have an allergy or an intolerance", text)

    def test_credit_is_optional(self):
        self.assertFalse(self.site.allergen_credit)
        self.assertNotIn("myndaris.com", self._open().text.lower())
        self.assertNotIn("Powered by Myndaris", self._open().text)
        self.site.allergen_credit = True
        self.assertEqual(self._open().text.count(CREDIT), 1)

    def test_text_is_escaped(self):
        self.salad.name = "<script>alert(1)</script>"
        self.assertNotIn("<script>alert(1)", self._open().text)

    def test_dish_rules(self):
        with self.assertRaises(ValidationError):
            self.cake.trace_ids = [(4, self.eggs.id)]
        cook = new_test_user(self.env, 'dish_cook', groups='myndaris_food_safety.group_food_user')
        self.assertEqual(self.cake.with_user(cook).name, "Lemon cake")
        with self.assertRaises(AccessError):
            self.cake.with_user(cook).write({'allergen_ids': [(5,)]})
        with self.assertRaises(AccessError):
            self.env['myndaris.food.dish'].with_user(self.env.ref('base.public_user')).search([])

    def test_dishes_from_products(self):
        products = self.env['product.template'].create([{'name': "Paella"}, {'name': "Gazpacho"}])
        products[0].action_myndaris_food_create_dishes()
        products.action_myndaris_food_create_dishes()
        dishes = self.env['myndaris.food.dish'].search([('product_tmpl_id', 'in', products.ids)])
        self.assertEqual(sorted(dishes.mapped('name')), ["Gazpacho", "Paella"])
        self.assertFalse(any(dishes.mapped('is_checked')), "Somebody has to check them first")

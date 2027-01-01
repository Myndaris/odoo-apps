import json
from io import BytesIO

from lxml import html
from PIL import Image

from odoo.tests import HttpCase, tagged
from odoo.tools import BinaryBytes

from .common import RecipeMixin


@tagged('post_install', '-at_install')
class TestRecipePages(RecipeMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.websites = cls.env['website'].search([])
        cls.env['myndaris.recipe'].search([]).unlink()
        cls.recipe = cls._create_recipe()
        cls.soup, cls.hidden = cls.env['myndaris.recipe'].create([{
            'name': "Soup </script><script>alert(1)</script>",
            'is_published': True,
            'date': '2020-01-01',
            'prep_time': 10,
            'servings': 2,
            'category_ids': [(6, 0, cls.env.ref('myndaris_recipes.recipe_category_soups_and_salads').ids)],
            'ingredient_ids': [(0, 0, {'name': "Pumpkin <b>big</b>", 'quantity': 1})],
        }, {
            'name': "Secret Stew",
        }])

    def _get(self, url, status=200):
        response = self.url_open(url)
        self.assertEqual(response.status_code, status, url)
        return html.fromstring(response.content)

    def _find(self, page, class_name):
        return page.xpath('//*[contains(concat(" ", normalize-space(@class), " "), " %s ")]' % class_name)

    def _get_names(self, url):
        return [card.xpath('.//h2')[0].text_content().strip() for card in self._find(self._get(url), 'o_myndaris_recipe_card')]

    def _get_data(self, page):
        """ Return the data for search engines of this module, by type. """
        data = [json.loads(script.text) for script in page.xpath('//script[@type="application/ld+json"]')]
        return {item['@type']: item for block in data for item in block.get('@graph', [block])}

    def test_list(self):
        page = self._get('/recipes')
        self.assertEqual(self._get_names('/recipes'), [self.recipe.name, self.soup.name])
        categories = self._find(page, 'o_myndaris_recipes_categories')[0].xpath('./a')
        self.assertEqual([link.text for link in categories], ["All", "Desserts", "Soups and Salads"])
        items = self._get_data(page)['ItemList']['itemListElement']
        self.assertEqual([item['position'] for item in items], [1, 2])
        self.assertTrue(items[0]['url'].startswith('http') and items[0]['url'].endswith(self.recipe.website_url))

    def test_filters(self):
        lemon, soup = self.recipe.name, self.soup.name
        vegetarian = self.recipe.diet_ids.id
        category_url = '/recipes/category/%s' % self.env['ir.http']._slug(self.recipe.category_ids)
        for url, names in {
            '/recipes?search=lemon': [lemon],
            '/recipes?search=PUMPKIN': [soup],
            '/recipes?search=cake+flour': [lemon],
            '/recipes?search=cake+pumpkin': [],
            '/recipes?difficulty=easy': [lemon],
            '/recipes?difficulty=hard': [],
            '/recipes?time=15': [soup],
            '/recipes?time=120': [lemon, soup],
            f'/recipes?diet={vegetarian}': [lemon],
            category_url: [lemon],
            f'{category_url}?time=15': [],
            # Anything that is not an option is ignored.
            '/recipes?difficulty=x&time=-1&diet=abc&page=2': [lemon, soup],
        }.items():
            with self.subTest(url=url):
                self.assertEqual(self._get_names(url), names)
        self.assertTrue(self._find(self._get('/recipes?difficulty=hard'), 'o_myndaris_recipes_none'))

    def test_pages(self):
        self.env['myndaris.recipe'].create([
            {'name': f"Recipe {number}", 'is_published': True, 'difficulty': 'hard'} for number in range(13)])
        self.assertEqual(len(self._get_names('/recipes?difficulty=hard')), 12)
        self.assertEqual(len(self._get_names('/recipes/page/2?difficulty=hard')), 1)
        links = self._find(self._get('/recipes?difficulty=hard'), 'pagination')[0].xpath('.//a/@href')
        self.assertTrue(any('/recipes/page/2?difficulty=hard' in link for link in links))

    def test_empty(self):
        self.env['myndaris.recipe'].search([]).unlink()
        page = self._get('/recipes')
        self.assertTrue(self._find(page, 'o_myndaris_recipes_empty'))
        self.assertNotIn("Create your first recipe", page.text_content())
        self.authenticate('admin', 'admin')
        self.assertIn("Create your first recipe", self._get('/recipes').text_content())

    def test_recipe_page(self):
        page = self._get(self.recipe.website_url)
        self.assertEqual(page.findtext('.//h1'), "Lemon Cake")
        quantities = self._find(page, 'o_myndaris_recipe_quantity')
        self.assertEqual([item.text_content() for item in quantities], ["200 g", "1½ teaspoons", "½", "2 cloves"])
        self.assertEqual([item.get('data-fractions') for item in quantities], [None, '1', '1', '1'])
        self.assertEqual(self._find(page, 'o_myndaris_recipe_print')[0].get('disabled'), 'disabled', "Until the script is loaded")
        self.assertEqual(len(self._find(page, 'o_myndaris_recipe_step')), 2)
        self.assertEqual(len(page.xpath('//input[@type="checkbox"][starts-with(@id, "ingredient-")]')), 5)
        self.assertEqual(page.xpath('//meta[@name="description"]/@content'), ["Soft and easy."])
        data = self._get_data(page)
        self.assertTrue(data['Recipe']['mainEntityOfPage'].endswith(self.recipe.website_url))
        self.assertEqual([item['name'] for item in data['BreadcrumbList']['itemListElement']],
                         ["Recipes", "Desserts", "Lemon Cake"])
        self.assertFalse(self._find(page, 'o_myndaris_recipe_products'))
        self.assertFalse(self._find(page, 'o_myndaris_recipe_nutrition'))
        self.assertEqual([card.xpath('.//h3')[0].text_content().strip() for card in self._find(page, 'o_myndaris_recipe_card')],
                         [self.soup.name])

    def test_images(self):
        stream = BytesIO()
        Image.new('RGB', (1600, 1600), '#336699').save(stream, 'JPEG')
        self.recipe.image_1920 = self.recipe.step_ids[0].image_1920 = BinaryBytes(stream.getvalue())
        data = self._get_data(self._get(self.recipe.website_url))['Recipe']
        sizes = []
        for url in data['image']:
            path = '/web/' + url.split('/web/')[1]
            sizes.append(Image.open(BytesIO(self.url_open(path).content)).size)
        self.assertEqual(sizes, [(1200, 1200), (1200, 900), (1200, 675)])
        step_path = '/web/' + data['recipeInstructions'][0]['image'].split('/web/')[1]
        self.assertEqual(Image.open(BytesIO(self.url_open(step_path).content)).size, (1024, 1024))
        self.recipe.is_published = False
        response = self.url_open(step_path + '1')
        self.assertNotEqual(Image.open(BytesIO(response.content)).size, (1024, 1024), "Draft: only the placeholder")

    def test_texts_are_escaped(self):
        for url in ('/recipes', self.soup.website_url):
            text = self.url_open(url).text
            self.assertNotIn("<script>alert(1)", text)
            self.assertNotIn("<b>big</b>", text)

    def test_unpublished(self):
        self.assertIn(self.url_open(self.hidden.website_url).status_code, (403, 404))
        self.assertNotIn(self.hidden.name, self._get_names('/recipes'))
        self.authenticate('admin', 'admin')
        self.assertIn("Unpublished", self._get(self.hidden.website_url).text_content())
        self.assertIn(self.hidden.name, self._get_names('/recipes'))

    def test_archived(self):
        url = self.recipe.website_url
        self.recipe.active = False
        self.assertFalse(self.recipe.is_published)
        self.assertIn(self.url_open(url).status_code, (403, 404))
        self.assertEqual(self._get_names('/recipes'), [self.soup.name])

    def test_recipe_of_another_website(self):
        self.soup.website_id = self.env['website'].create({'name': "Other Website"})
        self.assertEqual(self._get_names('/recipes'), [self.recipe.name])
        self.assertIn(self.url_open(self.soup.website_url).status_code, (403, 404))

    def test_sitemap(self):
        self.env['ir.attachment'].search([('url', '=like', '/sitemap%')]).unlink()
        sitemap = self.url_open('/sitemap.xml').text
        self.assertIn('/recipes</loc>', sitemap)
        self.assertIn(self.recipe.website_url, sitemap)
        self.assertIn('/recipes/category/desserts-', sitemap)
        self.assertNotIn('/recipes/category/drinks-', sitemap)
        self.assertNotIn(self.hidden.website_url, sitemap)

    def test_credit_line(self):
        for url in ('/recipes', self.recipe.website_url):
            self.assertNotIn("Myndaris", self._get(url).text_content())
        self.websites.myndaris_recipes_credit = True
        for url in ('/recipes', self.recipe.website_url):
            links = self._get(url).xpath('//a[@href="https://myndaris.com/"]')
            self.assertEqual([link.text for link in links], ["Powered by Myndaris"])
            self.assertEqual(links[0].get('rel'), 'nofollow noopener')

    def test_menu(self):
        self.assertTrue(self._get('/').xpath('//header//a[@href="/recipes"]'))

    def test_shop_products(self):
        if not self.env['myndaris.recipe']._has_shop():
            self.skipTest("The online shop is not installed")
        lemon, hidden = self.env['product.template'].create([
            {'name': "Organic Lemons", 'list_price': 3.5, 'is_published': True, 'taxes_id': [(5,)]},
            {'name': "Hidden Flour", 'list_price': 2, 'taxes_id': [(5,)]},
        ])
        lines = self.recipe.ingredient_ids
        lines[3].product_ref = lines[5].product_ref = lemon
        lines[0].product_ref = hidden
        page = self._get(self.recipe.website_url)
        section, = self._find(page, 'o_myndaris_recipe_products')
        self.assertEqual([link.text for link in section.xpath('.//a')], ["Organic Lemons"])
        self.assertIn("3.50", section.text_content())
        self.websites.ecommerce_access = 'logged_in'
        self.assertFalse(self._find(self._get(self.recipe.website_url), 'o_myndaris_recipe_products'))
        lemon.unlink()
        self._get(self.recipe.website_url)

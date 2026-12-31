import json

from lxml import html

from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestStorePages(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.websites = cls.env['website'].search([])
        cls.website = cls.websites[0]
        cls.env['myndaris.store'].search([]).unlink()
        cls.parking, cls.repairs = cls.env['myndaris.store.service'].create([
            {'name': "Parking"}, {'name': "Not used"}])
        cls.store, cls.other, cls.hidden = cls.env['myndaris.store'].create([{
            'name': "Central Store",
            'street': "Calle Mayor 1",
            'zip': "46001",
            'city': "Valencia",
            'country_id': cls.env.ref('base.es').id,
            'latitude': 39.469907,
            'longitude': -0.376288,
            'phone': "+34 600 000 000",
            'service_ids': [(6, 0, cls.parking.ids)],
            'opening_ids': [(0, 0, {'hour_from': 9, 'hour_to': 20})],
            'opening_notes': "Closed on <b>holidays</b>",
        }, {
            'name': "Harbour </script><script>alert(1)</script>",
            'city': "Alicante",
            'country_id': cls.env.ref('base.es').id,
        }, {
            'name': "Hidden Store",
            'is_published': False,
        }])

    def _get(self, url, status=200):
        response = self.url_open(url)
        self.assertEqual(response.status_code, status)
        return html.fromstring(response.content)

    def _find(self, page, class_name):
        return page.xpath('//*[contains(concat(" ", normalize-space(@class), " "), " %s ")]' % class_name)

    def test_list(self):
        page = self._get('/stores')
        stores = self._find(page, 'o_myndaris_store')
        self.assertEqual([store.get('data-name') for store in stores], [self.store.name, self.other.name])
        self.assertEqual(stores[0].get('data-position'), '39.469907,-0.376288')
        self.assertIn("46001", stores[0].get('data-search'))
        self.assertIsNone(stores[1].get('data-position'))
        self.assertEqual([button.text for button in self._find(page, 'o_myndaris_stores_service')], ["Parking"])
        self.assertNotIn("Spain", stores[0].text_content(), "The country is only useful with several countries")
        self.assertFalse(page.xpath('//li//b'))

    def test_nothing_external_before_the_answer(self):
        response = self.url_open('/stores')
        page = html.fromstring(response.content)
        for node in page.iter('img', 'script', 'link', 'iframe'):
            self.assertNotIn('openstreetmap', node.get('src') or node.get('href') or '')
        box, = self._find(page, 'o_myndaris_stores_map_box')
        self.assertEqual(box.get('data-mode'), 'ask')
        self.assertIn('tile.openstreetmap.org', box.text_content())
        self.assertEqual(json.loads(box.get('data-credits'))[0][0], "© OpenStreetMap contributors")

    def test_buttons_wait_for_the_script(self):
        page = self._get('/stores')
        for class_name in ('o_myndaris_stores_near', 'o_myndaris_stores_service', 'o_myndaris_stores_accept'):
            with self.subTest(button=class_name):
                button, = self._find(page, class_name)
                self.assertIsNotNone(button.get('disabled'))

    def test_map_at_once(self):
        self.websites.myndaris_stores_map = 'auto'
        for url in ('/stores', self.store.website_url):
            card, = self._find(self._get(url), 'o_myndaris_stores_consent')
            self.assertIn('d-none', card.get('class').split())
            self.assertNotIn("Do you want to see the map?", card.text_content())

    def test_without_map(self):
        self.websites.myndaris_stores_map = 'off'
        for url in ('/stores', self.store.website_url):
            page = self._get(url)
            self.assertFalse(self._find(page, 'o_myndaris_stores_map_box'))
            self.assertTrue(self._find(page, 'o_myndaris_store'))

    def test_empty(self):
        self.env['myndaris.store'].search([]).unlink()
        page = self._get('/stores')
        self.assertFalse(self._find(page, 'o_myndaris_store'))
        self.assertTrue(self._find(page, 'o_myndaris_stores_empty'))
        self.assertNotIn("Create your first store", page.text_content())
        self.authenticate('admin', 'admin')
        self.assertIn("Create your first store", self._get('/stores').text_content())

    def test_store_page(self):
        page = self._get(self.store.website_url)
        self.assertEqual(page.findtext('.//h1'), "Central Store")
        self.assertEqual(self._find(page, 'o_myndaris_store')[0].xpath('.//a[starts-with(@href, "tel:")]/@href'), ['tel:+34600000000'])
        data = [json.loads(script.text) for script in page.xpath('//script[@type="application/ld+json"]')]
        stores = [item for block in data for item in block.get('@graph', [block]) if item.get('@type') == 'Store']
        self.assertEqual(len(stores), 1)
        self.assertEqual(stores[0]['name'], "Central Store")
        self.assertTrue(stores[0]['url'].endswith(self.store.website_url))
        self.assertIn("46001 Valencia", page.xpath('//meta[@name="description"]/@content')[0])

    def test_phone_without_link(self):
        self.store.phone = "Ask in the shop"
        for url in ('/stores', self.store.website_url):
            store = self._find(self._get(url), 'o_myndaris_store')[0]
            self.assertIn("Ask in the shop", store.text_content())
            self.assertFalse(store.xpath('.//a[starts-with(@href, "tel:")]'))

    def test_texts_are_escaped(self):
        for url in ('/stores', self.other.website_url):
            self.assertNotIn("<script>alert(1)", self.url_open(url).text)

    def test_unpublished_store(self):
        self.assertIn(self.url_open(self.hidden.website_url).status_code, (403, 404))
        self.authenticate('admin', 'admin')
        self.assertIn("Unpublished", self._get(self.hidden.website_url).text_content())
        self.assertEqual(len(self._find(self._get('/stores'), 'o_myndaris_store')), 3)

    def test_archived_store(self):
        self.store.active = False
        self.assertEqual(len(self._find(self._get('/stores'), 'o_myndaris_store')), 1)
        self.assertIn(self.url_open(self.store.website_url).status_code, (403, 404))
        self.authenticate('admin', 'admin')
        self.assertIn("Unpublished", self._get(self.store.website_url).text_content())

    def test_store_of_another_website(self):
        website = self.env['website'].create({'name': "Other Website"})
        self.other.website_id = website
        self.assertEqual(len(self._find(self._get('/stores'), 'o_myndaris_store')), 1)
        self.assertIn(self.url_open(self.other.website_url).status_code, (403, 404))

    def test_sitemap(self):
        self.env['ir.attachment'].search([('url', '=like', '/sitemap%')]).unlink()
        sitemap = self.url_open('/sitemap.xml').text
        self.assertIn('/stores</loc>', sitemap)
        self.assertIn(self.store.website_url, sitemap)
        self.assertNotIn(self.hidden.website_url, sitemap)

    def test_credit_line(self):
        for url in ('/stores', self.store.website_url):
            self.assertNotIn("Powered by Myndaris", self.url_open(url).text)
        self.websites.myndaris_stores_credit = True
        for url in ('/stores', self.store.website_url):
            links = self._get(url).xpath('//a[@href="https://myndaris.com/"]')
            self.assertEqual([link.text for link in links], ["Powered by Myndaris"])
            self.assertEqual(links[0].get('rel'), 'nofollow noopener')

    def test_menu(self):
        links = self._get('/').xpath('//header//a[@href="/stores"]')
        self.assertTrue(links)

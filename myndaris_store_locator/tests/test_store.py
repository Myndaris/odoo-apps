from odoo.exceptions import AccessError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestStore(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.spain = cls.env.ref('base.es')
        cls.Store = cls.env['myndaris.store'].with_context(lang='en_US')
        cls.store = cls.Store.create({
            'name': "Central Store",
            'street': "Calle Mayor 1",
            'zip': "46001",
            'city': "Valencia",
            'country_id': cls.spain.id,
            'latitude': 39.469907,
            'longitude': -0.376288,
            'phone': "+34 600 000 000",
        })

    def test_position_formats(self):
        for text, expected in (
            ("40.416775, -3.703790", (40.416775, -3.70379)),
            ("40,416775; -3,703790", (40.416775, -3.70379)),
            ("40,416775, -3,703790", (40.416775, -3.70379)),
            ("(40.5 -3.5)", (40.5, -3.5)),
            ("40,-3", (40, -3)),
            ("", (0, 0)),
            (False, (0, 0)),
        ):
            with self.subTest(text=text):
                self.store.position = text
                self.assertAlmostEqual(self.store.latitude, expected[0], 6)
                self.assertAlmostEqual(self.store.longitude, expected[1], 6)

    def test_wrong_positions(self):
        for text in ("Valencia", "40.4", "40.4, -3.7, 5", "95, 10", "10, 190"):
            with self.subTest(text=text), self.assertRaises(ValidationError):
                self.store.position = text

    def test_position_in_the_form(self):
        form = Form(self.Store)
        form.name = "New Store"
        self.assertFalse(form.position)
        form.position = "40.416775, -3.703790"
        store = form.save()
        self.assertAlmostEqual(store.latitude, 40.416775, 6)
        self.assertEqual(store.position, "40.416775, -3.703790")
        self.assertTrue(store.is_published)

    def test_state_and_country(self):
        state = self.env.ref('base.state_us_5')
        with Form(self.store) as form:
            form.country_id = state.country_id
            form.state_id = state
            form.country_id = self.spain
            self.assertFalse(form.state_id)

    def test_address(self):
        self.assertEqual(self.store._get_address_lines(), ["Calle Mayor 1", "46001 Valencia", "Spain"])
        self.assertEqual(self.store._get_address_lines(with_country=False), ["Calle Mayor 1", "46001 Valencia"])
        store = self.Store.create({'name': "Without address", 'country_id': False})
        self.assertEqual(store._get_address_lines(), [])
        self.assertFalse(store._get_directions_url('osm'))

    def test_phone_link(self):
        for phone, expected in (
            ("+34 600 000 000", 'tel:+34600000000'),
            ("+44 (0)20 7946 0958", 'tel:+442079460958'),
            ("+39 (0)6 0000 0000", 'tel:+390600000000'),
            ("600-000-000", 'tel:600000000'),
            ("(+34) 600 000 000", 'tel:+34600000000'),
            ("Tel. +34 600 000 000", 'tel:+34600000000'),
            ("960 000 000 / 600 000 000", 'tel:960000000'),
            ("960 000 000 - 600 000 000", 'tel:960000000'),
            ("+34 600 000 000 ext. 12", 'tel:+34600000000'),
            ("02/290 00 00", 'tel:022900000'),
            ("+49 30/1234567", 'tel:+49301234567'),
            # It is not clear which number has to be called.
            ("555-1234 / 555-5678", ''),
            ("960 000 000 600 000 000", ''),
            ("1-800-FLOWERS", ''),
            ("Ask in the shop", ''),
            (False, ''),
        ):
            with self.subTest(phone=phone):
                self.store.phone = phone
                self.assertEqual(self.store._get_phone_href(), expected)

    def test_directions(self):
        self.assertEqual(
            self.store._get_directions_url('osm'),
            'https://www.openstreetmap.org/directions?to=39.469907%2C-0.376288')
        self.assertEqual(
            self.store._get_directions_url('google'),
            'https://www.google.com/maps/dir/?api=1&destination=39.469907%2C-0.376288')
        self.store.position = False
        self.assertIn('destination=Calle%20Mayor%201%2C%2046001%20Valencia', self.store._get_directions_url('google'))

    def test_contact_data(self):
        self.store.website_link = "www.example.com/valencia"
        self.assertEqual(self.store.website_link, "https://www.example.com/valencia")
        for vals in (
            {'website_link': "javascript://alert"}, {'website_link': "https://[example"}, {'email': "valencia"},
        ):
            with self.subTest(vals=vals), self.assertRaises(ValidationError):
                self.store.write(vals)

    def test_opening_hours(self):
        self.store.opening_ids = [
            (0, 0, {'day_from': '5', 'day_to': '5', 'hour_from': 10, 'hour_to': 14}),
            (0, 0, {'day_from': '0', 'day_to': '4', 'hour_from': 17, 'hour_to': 20.5}),
            (0, 0, {'day_from': '0', 'day_to': '4', 'hour_from': 9.5, 'hour_to': 14}),
        ]
        self.store.invalidate_recordset()
        self.env['res.lang']._lang_get('en_US').time_format = '%H:%M:%S'
        groups = self.store._get_opening_groups()
        self.assertEqual([days for days, _hours in groups], ["Monday – Friday", "Saturday"])
        self.assertEqual(len(groups[0][1]), 2)

    def test_structured_opening_hours(self):
        Opening = self.env['myndaris.store.opening']
        weekend = Opening.new({'day_from': '5', 'day_to': '0', 'hour_from': 20, 'hour_to': 2.5})
        self.assertEqual(weekend._get_structured_data(), {
            '@type': 'OpeningHoursSpecification',
            'dayOfWeek': ['Saturday', 'Sunday', 'Monday'],
            'opens': '20:00',
            'closes': '02:30',
        })
        always = Opening.new({'day_from': '0', 'day_to': '6', 'hour_from': 0, 'hour_to': 24})
        data = always._get_structured_data()
        self.assertEqual((len(data['dayOfWeek']), data['opens'], data['closes']), (7, '00:00', '23:59'))
        self.assertEqual(always._get_hours_label(), "Open 24 hours")

    def test_wrong_opening_hours(self):
        for hour_from, hour_to in ((10, 10), (-1, 5), (10, 25), (24, 5)):
            with self.subTest(hours=(hour_from, hour_to)), self.assertRaises(ValidationError):
                self.store.opening_ids = [(0, 0, {'hour_from': hour_from, 'hour_to': hour_to})]

    def test_structured_data(self):
        self.store.write({
            'business_type': 'GardenStore',
            'street2': "Local 2",
            'email': "valencia@example.com",
            'opening_ids': [(0, 0, {'day_from': '0', 'day_to': '5', 'hour_from': 9, 'hour_to': 20})],
        })
        data = self.store._get_structured_data('https://www.example.com/stores/central-1', 'https://www.example.com')
        self.assertEqual(data['@type'], 'GardenStore')
        self.assertEqual(data['address'], {
            '@type': 'PostalAddress',
            'streetAddress': "Calle Mayor 1, Local 2",
            'postalCode': "46001",
            'addressLocality': "Valencia",
            'addressCountry': 'ES',
        })
        self.assertEqual(data['geo'], {'@type': 'GeoCoordinates', 'latitude': 39.469907, 'longitude': -0.376288})
        self.assertEqual(len(data['openingHoursSpecification']), 1)
        self.assertNotIn('image', data)

    def test_copy_is_not_published(self):
        copy = self.store.copy()
        self.assertFalse(copy.is_published)
        self.assertFalse(copy.position)
        self.assertTrue(self.store.is_published)

    def test_access_rights(self):
        hidden, closed = self.Store.create([
            {'name': "Hidden", 'is_published': False}, {'name': "Closed", 'active': False}])
        portal = new_test_user(self.env, 'stores_portal', 'base.group_portal')
        user = new_test_user(self.env, 'stores_user', 'base.group_user')
        editor = new_test_user(self.env, 'stores_editor', 'base.group_user,website.group_website_restricted_editor')
        designer = new_test_user(self.env, 'stores_designer', 'base.group_user,website.group_website_designer')
        self.assertEqual(self.store.with_user(portal).name, "Central Store")
        for store in (hidden, closed):
            with self.subTest(store=store.name), self.assertRaises(AccessError):
                store.with_user(portal).read(['name'])
        for person in (portal, user, editor):
            with self.subTest(user=person.login), self.assertRaises(AccessError):
                self.store.with_user(person).name = "Changed"
        self.store.with_user(designer).write({
            'name': "Changed",
            'opening_ids': [(0, 0, {'hour_from': 9, 'hour_to': 20})],
            'service_ids': [(0, 0, {'name': "Parking"})],
        })
        self.assertEqual(self.store.name, "Changed")

    def test_visitors_cannot_read_the_contact(self):
        self.store.partner_id = self.env['res.partner'].create({'name': "Private Name"})
        portal = new_test_user(self.env, 'stores_portal', 'base.group_portal')
        with self.assertRaises(AccessError):
            self.store.with_user(portal).read(['partner_id'])

    def test_other_company(self):
        company = self.env['res.company'].create({'name': "Other Company"})
        website = self.env['website'].create({'name': "Other Website", 'company_id': company.id})
        other = self.Store.create({'name': "Other", 'website_id': website.id})
        designer = new_test_user(self.env, 'stores_designer', 'base.group_user,website.group_website_designer')
        stores = self.env['myndaris.store'].with_user(designer).search([])
        self.assertIn(self.store, stores)
        self.assertNotIn(other, stores)

    def test_customer_of_another_company(self):
        """ Customers see the same stores as any other visitor, whatever the company of their account. """
        self.store.website_id = self.env['website'].search([], limit=1)
        company = self.env['res.company'].create({'name': "Other Company"})
        portal = new_test_user(
            self.env, 'stores_portal', 'base.group_portal', company_id=company.id, company_ids=[(6, 0, company.ids)])
        self.assertIn(self.store, self.env['myndaris.store'].with_user(portal).search([]))

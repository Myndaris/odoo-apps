from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestStoreImport(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partners = cls.env['res.partner'].create([{
            'name': "Dealer North",
            'is_company': True,
            'street': "Calle Norte 1",
            'zip': "48001",
            'city': "Bilbao",
            'country_id': cls.env.ref('base.es').id,
            'phone': "+34 600 000 000",
            'email': "Dealer <north@example.com>",
            'website': "https://www.example.com",
            'partner_latitude': 43.263012,
            'partner_longitude': -2.934985,
        }, {
            'name': "Dealer South",
            'is_company': True,
            'city': "Sevilla",
        }])

    def _create_wizard(self, **vals):
        return self.env['myndaris.store.import'].with_context(
            active_model='res.partner', active_ids=self.partners.ids).create(vals)

    def test_import(self):
        service = self.env['myndaris.store.service'].create({'name': "Repairs"})
        wizard = self._create_wizard(service_ids=[(6, 0, service.ids)])
        self.assertEqual(wizard.partner_ids, self.partners)
        self.assertEqual((wizard.known_count, wizard.without_position_count), (0, 1))
        action = wizard.action_import()
        self.assertEqual(action['display_name'], "New Stores")
        stores = self.env['myndaris.store'].search(action['domain'])
        north, south = stores.sorted('name')
        self.assertEqual(north.partner_id, self.partners[0])
        self.assertEqual((north.name, north.city, north.phone), ("Dealer North", "Bilbao", "+34 600 000 000"))
        self.assertEqual(north.email, "north@example.com")
        self.assertEqual(north.position, "43.263012, -2.934985")
        self.assertEqual(north.service_ids, service)
        self.assertFalse(south.position)
        self.assertFalse(any(stores.mapped('is_published')), "Contacts are not published without asking")

    def test_contact_with_only_a_mobile(self):
        self.partners.mobile = "+34 600 000 002"
        stores = self.env['myndaris.store'].search(self._create_wizard().action_import()['domain'])
        self.assertEqual(stores.sorted('name').mapped('phone'), ["+34 600 000 000", "+34 600 000 002"])

    def test_no_duplicates(self):
        self._create_wizard().action_import()
        store = self.env['myndaris.store'].search([('partner_id', '=', self.partners[0].id)])
        store.active = False
        wizard = self._create_wizard(publish=True)
        self.assertEqual(wizard.known_count, 2)
        with self.assertRaises(UserError):
            wizard.action_import()

    def test_update_from_contact(self):
        self._create_wizard().action_import()
        store = self.env['myndaris.store'].search([('partner_id', '=', self.partners[1].id)])
        store.write({'phone': "+34 600 000 001", 'position': "37.389092, -5.984459"})
        self.partners[1].write({'name': "Dealer Seville", 'city': False})
        self.assertFalse(store.action_update_from_partner())
        self.assertEqual((store.name, store.city), ("Dealer Seville", "Sevilla"))
        self.assertEqual((store.phone, store.position), ("+34 600 000 001", "37.389092, -5.984459"))

    def test_update_address_from_contact(self):
        self._create_wizard().action_import()
        partner = self.partners[0]
        store = self.env['myndaris.store'].search([('partner_id', '=', partner.id)])
        store.street2 = "Local 3"
        partner.write({'street': "Calle Nueva 5", 'partner_latitude': 0, 'partner_longitude': 0})
        action = store.action_update_from_partner()
        self.assertEqual(action['tag'], 'display_notification')
        self.assertEqual((store.street, store.street2, store.city), ("Calle Nueva 5", False, "Bilbao"))
        self.assertFalse(store.position, "The old position does not stay with the new address")
        partner.write({'partner_latitude': 43.25, 'partner_longitude': -2.92})
        self.assertFalse(store.action_update_from_partner())
        self.assertEqual(store.position, "43.250000, -2.920000")

    def test_wrong_data_in_a_contact(self):
        """ The mistakes of one contact do not stop the import of the others. """
        self.partners[0].write({'website': "htttp://www.example.com", 'partner_latitude': 143.263012})
        wizard = self._create_wizard()
        self.assertEqual(wizard.without_position_count, 2)
        stores = self.env['myndaris.store'].search(wizard.action_import()['domain'])
        self.assertEqual(len(stores), 2)
        self.assertFalse(any(store.website_link or store.position for store in stores))

    def test_only_designers(self):
        editor = new_test_user(self.env, 'stores_editor', 'base.group_user,website.group_website_restricted_editor')
        with self.assertRaises(AccessError):
            self.env['myndaris.store.import'].with_user(editor).create({'partner_ids': [(6, 0, self.partners.ids)]})
        designer = new_test_user(self.env, 'stores_designer', 'base.group_user,website.group_website_designer')
        wizard = self.env['myndaris.store.import'].with_user(designer).create({
            'partner_ids': [(6, 0, self.partners.ids)], 'publish': True})
        wizard.action_import()
        self.assertEqual(self.env['myndaris.store'].search_count([
            ('partner_id', 'in', self.partners.ids), ('is_published', '=', True)]), 2)

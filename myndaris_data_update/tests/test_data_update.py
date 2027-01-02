from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged

from .common import DataUpdateCommon


@tagged('post_install', '-at_install')
class TestDataUpdate(DataUpdateCommon):

    # === ASKING === #

    def test_email_goes_only_to_the_stored_address(self):
        update = self._ask()
        mail = update.mail_id
        self.assertIn('hello@northwind.example.com', mail.email_to)
        self.assertFalse(mail.recipient_ids)
        self.assertFalse(mail.email_cc)
        self.assertIn(f'/data-update/{update.access_token}', mail.body_html)
        self.assertIn("never ask for bank accounts", mail.body_html)
        self.assertIn('hannah@harbour.example.com', mail.email_from)
        self.assertGreater(len(update.access_token), 40)
        # The users can read the message, but not the link.
        self.assertNotIn(update.access_token, str(mail.mail_message_id.body))
        with self.assertRaises(AccessError):
            update.with_user(self.user).read(['access_token'])
        self._send(update)
        self.assertEqual(update.state, 'sent')
        self.assertTrue(update.date_sent)

    def test_link_is_only_in_the_email_of_the_module(self):
        update = self._ask()
        token = update.access_token
        template = self.env.ref('myndaris_data_update.mail_template_ask')
        for other in (
            template.with_user(self.user), template,
            template.with_context(myndaris_data_link=True),
        ):
            body = other._render_field('body_html', update.ids)[update.id]
            self.assertIn("Check my details", body)
            self.assertNotIn(token, body)
        composer = self.env['mail.compose.message'].with_user(self.user).create({
            'model': update._name, 'res_ids': str(update.ids), 'template_id': template.id})
        self.assertIn("Check my details", composer.body)
        self.assertNotIn(token, composer.body)

    def test_mail_server_that_fails(self):
        DataUpdate = self.env['myndaris.data.update']
        other = self.env['res.partner'].create({'name': "Other", 'email': 'other@example.com'})
        wizard = self._open_wizard(self.customer | other)
        campaign = self.env['myndaris.data.update.campaign'].browse(wizard.action_send()['res_id'])
        updates = campaign.update_ids
        self._fail(updates)
        self.assertEqual(set(updates.mapped('state')), {'queued'})
        for update in updates:
            self.assertIn("Connection refused", update.mail_error)
        campaign.invalidate_recordset()
        self.assertEqual((campaign.failed_count, campaign.unanswered_count), (2, 0))
        # The scheduled action tries again, but not immediately.
        DataUpdate._cron_run()
        self.assertEqual(set(updates.mail_id.mapped('state')), {'exception'})
        updates.date_last_mail = fields.Datetime.now() - timedelta(hours=4)
        DataUpdate._cron_run()
        self.assertEqual(set(updates.mail_id.mapped('state')), {'outgoing'})
        self._fail(updates)
        self.assertEqual(set(updates.mapped('mail_attempts')), {2})
        # The address of one of them changes before the user tries again.
        other.email = 'another@example.com'
        campaign.with_user(self.user).action_send_again()
        update = updates.filtered(lambda update: update.partner_id == self.customer)
        self.assertEqual((updates - update).state, 'cancelled')
        self.assertEqual((updates - update).mail_id.state, 'cancel')
        self._send(update)
        self.assertEqual((update.state, update.mail_error), ('sent', False))

    def test_email_that_never_went_out_is_not_an_unanswered_one(self):
        update = self._ask()
        self._fail(update)
        update.date_expiry = fields.Date.today() - timedelta(days=1)
        self.env['myndaris.data.update']._cron_run()
        self.assertEqual(update.state, 'failed')
        self.assertEqual(update.mail_id.state, 'cancel')

    def test_cancelled_email_does_not_go_out(self):
        update = self._ask()
        update.with_user(self.user).action_cancel()
        self.assertEqual(update.mail_id.state, 'cancel')

    def test_recipient_who_is_archived(self):
        update = self._ask(self.invoice_contact)
        self._send(update)
        self.assertEqual(update.recipient_id, self.invoice_contact)
        update.date_last_mail -= timedelta(days=8)
        self.invoice_contact.active = False
        self.assertFalse(self.env['myndaris.data.update']._find_by_token(update.access_token))
        update.with_user(self.user).action_remind()
        self.assertEqual(update.reminder_count, 0)

    def test_link_is_not_sent_if_the_address_has_changed(self):
        update = self._ask()
        update.mail_id.unlink()
        update.date_last_mail = False
        self.customer.email = 'other@northwind.example.com'
        self.env['myndaris.data.update']._cron_run()
        self.assertEqual(update.state, 'cancelled')
        self.assertFalse(update.mail_id)

    def test_wizard_explains_who_is_left_out(self):
        Partner = self.env['res.partner']
        no_email = Partner.create({'name': "No email"})
        wrong = Partner.create({'name': "Wrong email", 'email': 'not an address'})
        repeated = Partner.create({'name': "Repeated", 'email': 'HELLO@northwind.example.com'})
        recent = Partner.create({
            'name': "Recent", 'email': 'recent@example.com',
            'myndaris_data_checked_on': fields.Date.today()})
        own = self.company.partner_id
        wizard = self._open_wizard(
            self.customer | self.invoice_contact | no_email | wrong | repeated | recent | own)
        lines = {line.partner_id: line for line in wizard.line_ids}
        self.assertEqual(len(wizard.line_ids), 6, "One email for each company")
        self.assertEqual(lines[self.customer].recipient_id, self.invoice_contact,
                         "The chosen person goes before the company")
        for partner in (no_email, wrong, own):
            with self.subTest(partner=partner.name):
                self.assertTrue(lines[partner].is_blocked)
                self.assertTrue(lines[partner].note)
                self.assertFalse(lines[partner].selected)
        for partner in (repeated, recent):
            with self.subTest(partner=partner.name):
                self.assertFalse(lines[partner].is_blocked)
        self.assertTrue(lines[recent].note)
        # A blocked line is never sent, although somebody marks it.
        lines[no_email].selected = lines[own].selected = True
        wizard.action_send()
        updates = self.env['myndaris.data.update'].search([])
        self.assertIn(self.customer, updates.partner_id)
        self.assertNotIn(no_email, updates.partner_id)
        self.assertNotIn(own, updates.partner_id)

    def test_repeated_emails_are_noticed(self):
        other = self.env['res.partner'].create(
            {'name': "Repeated", 'email': 'HELLO@northwind.example.com'})
        wizard = self._open_wizard(self.customer | other)
        self.assertEqual(wizard.selected_count, 1)
        self.assertEqual(wizard.left_count, 1)
        # If the first one is left out for another reason, the second one receives the email.
        self.customer.myndaris_data_checked_on = fields.Date.today()
        wizard = self._open_wizard(self.customer | other)
        self.assertEqual(wizard.line_ids.filtered('selected').partner_id, other)

    def test_responsible_has_to_be_able_to_review(self):
        wizard = self._open_wizard(self.customer)
        wizard.user_id = new_test_user(self.env, login='data_stranger', groups='base.group_user')
        with self.assertRaises(UserError):
            wizard.action_send()

    def test_asking_again_cancels_the_previous_link(self):
        first = self._ask()
        token = first.access_token
        second = self._ask() - first
        self.assertEqual(first.state, 'cancelled')
        DataUpdate = self.env['myndaris.data.update']
        self.assertFalse(DataUpdate._find_by_token(token))
        self.assertEqual(DataUpdate._find_by_token(second.access_token), second)

    def test_campaign(self):
        others = self.env['res.partner'].create([
            {'name': f"Customer {number}", 'email': f'customer{number}@example.com'}
            for number in range(3)])
        wizard = self._open_wizard(self.customer | others)
        campaign = self.env['myndaris.data.update.campaign'].browse(wizard.action_send()['res_id'])
        self.assertEqual(campaign.total_count, 4)
        updates = campaign.update_ids
        self._send(updates)
        by_partner = {update.partner_id: update for update in updates}
        self._answer(by_partner[self.customer], phone='+34 600 000 009')
        by_partner[others[0]]._register_answer("Somebody", [])
        by_partner[others[1]]._message_receive_bounce('customer1@example.com', others[1])
        campaign.invalidate_recordset()
        self.assertEqual(campaign.sent_count, 4)
        self.assertEqual(campaign.opened_count, 2)
        self.assertEqual(campaign.confirmed_count, 1)
        self.assertEqual(campaign.changed_count, 1)
        self.assertEqual(campaign.review_count, 1)
        self.assertEqual(campaign.bounced_count, 1)
        self.assertEqual(campaign.unanswered_count, 1)
        self.assertEqual(campaign.answer_rate, 50)
        action = campaign.with_context(myndaris_count='bounced_count').action_open_updates()
        self.assertEqual(
            self.env['myndaris.data.update'].search(action['domain']), by_partner[others[1]])
        campaign.with_user(self.user).action_cancel()
        self.assertEqual(by_partner[others[2]].state, 'cancelled')
        # Asking again closes the old link, but the campaign still counts the wrong address.
        self._ask(others[1])
        self.assertFalse(by_partner[others[1]].access_token)
        self.assertEqual(by_partner[others[1]].state, 'bounced')

    # === ANSWERS === #

    def test_everything_is_correct(self):
        update = self._ask()
        self.assertEqual(self.customer.myndaris_data_status, "Waiting")
        update._register_answer("Olivia Bennett", [])
        self.assertEqual(update.state, 'confirmed')
        self.assertFalse(update.access_token)
        self.assertEqual(self.customer.myndaris_data_checked_on, fields.Date.today())
        self.assertIn("Olivia Bennett", str(self.customer.message_ids[0].body))

    def test_nothing_changes_without_review(self):
        update = self._ask()
        changes = self._answer(update, phone='+34 600 000 009', email='New@Northwind.example.com')
        self.assertEqual(update.state, 'review')
        self.assertEqual(update.activity_ids.user_id, self.user)
        self.assertEqual(self.customer.phone, '+34 600 000 001')
        self.assertEqual(self.customer.myndaris_data_status, "To review")
        phone = changes.filtered(lambda change: change.field_name == 'phone')
        email = changes - phone
        self.assertEqual(
            (phone.old_text, phone.new_text), ('+34 600 000 001', '+34 600 000 009'))
        self.assertEqual(email.new_text, 'new@northwind.example.com')
        phone.action_accept()
        self.assertEqual(self.customer.phone, '+34 600 000 009')
        self.assertEqual(update.state, 'review')
        message = str(self.customer.message_ids[0].body)
        for text in ("Olivia Bennett", "hello@northwind.example.com", "Hannah Cole", "+34 600 000 009"):
            self.assertIn(text, message)
        email.action_reject()
        self.assertEqual(self.customer.email, 'hello@northwind.example.com')
        self.assertEqual(update.state, 'done')
        self.assertFalse(update.activity_ids)
        self.assertEqual(phone.decided_by_id, self.user)
        self.assertEqual(self.customer.myndaris_data_checked_on, fields.Date.today())

    def test_accept_all_leaves_out_the_delicate_changes(self):
        update = self._ask()
        changes = self._answer(
            update, name="Northwind Bakery and Sons", email='new@northwind.example.com')
        update.with_user(self.user).action_accept_all()
        self.assertEqual(self.customer.name, "Northwind Bakery and Sons")
        self.assertEqual(self.customer.email, 'hello@northwind.example.com')
        self.assertEqual(update.state, 'review')
        self.assertEqual(changes.filtered('needs_care').field_name, 'email')

    def test_invoice_address_without_a_person(self):
        self.invoice_contact.write({'name': False, 'email': False, 'phone': False})
        update = self._ask()
        changes = self._answer(update, phone='+34 600 000 009')
        self.assertEqual(changes.field_name, 'phone', "Nobody has touched the empty block")
        update.with_user(self.user).action_accept_all()
        self.assertTrue(self.invoice_contact.active)

    def test_accept_all_does_not_archive_anything(self):
        update = self._ask()
        changes = self._answer(
            update, invoice_name='', invoice_email='', invoice_phone='', phone='+34 600 000 009',
            **{f'delivery{self.delivery.id}_remove': '1'})
        removed = changes.filtered(lambda change: change.operation == 'remove')
        self.assertEqual(len(removed), 2)
        self.assertIn("12 Mill Street", removed.filtered(
            lambda change: change.kind == 'invoice').old_text)
        update.with_user(self.user).action_accept_all()
        self.assertEqual(self.customer.phone, '+34 600 000 009')
        self.assertTrue(self.invoice_contact.active and self.delivery.active)
        removed.action_accept()
        self.assertFalse(self.invoice_contact.active or self.delivery.active)

    def test_address_of_a_customer_with_documents(self):
        update = self._ask()
        change = self._answer(update, address_street="27 Marine Parade")
        self.assertFalse(change.needs_care)
        change.invalidate_recordset()
        Partner = self.env.registry['res.partner']
        with patch.object(Partner, '_myndaris_has_documents', lambda partner: True):
            self.assertTrue(change.needs_care)
            self.assertIn("documents with the old address", change.notes)

    def test_repeated_tax_number(self):
        other = self.env['res.partner'].create({'name': "Other", 'country_id': self.spain.id})
        for stored, answer in (
            ('ESB12345674', 'ESB12345674'), ('ESB12345674', 'B12345674'),
            ('B12345674', 'ESB12345674'),
        ):
            with self.subTest(stored=stored, answer=answer):
                other.vat = stored
                self.assertTrue(self.customer._myndaris_is_vat_repeated(answer))
        self.assertFalse(self.customer._myndaris_is_vat_repeated('ESA12345674'), "It is its own")
        self.assertFalse(self.customer._myndaris_is_vat_repeated('/'))

    def test_answer_is_compared_with_what_the_customer_saw(self):
        self.company.myndaris_accept_phone = True
        update = self._ask()
        seen = update._get_form_values()
        self.customer.write({'phone': '+34 600 000 111', 'street': "55 Correct Street"})
        changes = self._send_answer(
            update, {**seen, 'phone': '+34 600 000 222', 'website': 'northwind.example.org'}, seen)
        phone = changes.filtered(lambda change: change.field_name == 'phone')
        self.assertEqual(
            (changes - phone).field_name, 'website', "The customer has not touched the address")
        self.assertEqual(phone.state, 'pending', "Both have changed the phone: a person decides")
        self.assertTrue(phone.needs_care)
        self.assertEqual(phone.old_text, '+34 600 000 111')

    def test_contact_without_language(self):
        self.env['res.lang']._activate_lang('es_ES')
        self.customer.lang = False
        update = self._ask()
        self.assertEqual(update._get_form_values()['lang'], '')
        self.assertFalse(self._answer(update))

    def test_notes_about_changes_made_in_odoo_meanwhile(self):
        change = self._answer(self._ask(), phone='+34 600 000 009')
        self.assertFalse(change.needs_care)
        self.customer.phone = '+34 600 000 777'
        change.invalidate_recordset()
        self.assertTrue(change.needs_care)

    def test_automatic_acceptance_is_only_for_simple_fields(self):
        self.company.write({'myndaris_accept_phone': True, 'myndaris_accept_website': True})
        update = self._ask()
        self._answer(
            update, phone='+34 600 000 009', website='northwind.example.org',
            email='new@northwind.example.com', invoice_phone='+34 600 000 008')
        self.assertEqual(self.customer.phone, '+34 600 000 009')
        self.assertEqual(self.customer.website, 'https://northwind.example.org')
        self.assertEqual(self.customer.email, 'hello@northwind.example.com')
        self.assertFalse(self.invoice_contact.phone)
        self.assertEqual(update.pending_count, 2)
        self.assertEqual(update.state, 'review')

    def test_address_is_accepted_as_a_whole(self):
        france = self.env.ref('base.fr')
        changes = self._answer(
            self._ask(), address_street="8 Rue du Port", address_zip='33000',
            address_city="Bordeaux", address_country_id=str(france.id),
            address_state_id=str(self.env.ref('base.state_es_m').id), vat='FR23334175221')
        address = changes.filtered(lambda change: change.kind == 'address')
        self.assertIn("8 Rue du Port", address.new_text)
        self.assertTrue(address.needs_care, "The country changes")
        changes.action_accept()
        self.assertEqual(self.customer.country_id, france)
        self.assertFalse(self.customer.state_id, "The state belongs to another country")
        self.assertEqual(self.customer.vat, 'FR23334175221')
        self.assertEqual(self.invoice_contact.street, "8 Rue du Port",
                         "It had the same address as the company")
        self.assertEqual(self.delivery.street, "3 Dock Road")

    def test_delivery_addresses(self):
        prefix = f'delivery{self.delivery.id}'
        changes = self._answer(
            self._ask(), **{f'{prefix}_phone': '+34 600 000 003'})
        self.assertEqual(changes.old_text, "North warehouse\n+34 600 000 002", "Only what changes")
        changes.action_accept()
        self.assertEqual(self.delivery.phone, '+34 600 000 003')
        self.assertTrue(self.delivery.active)

        changes = self._answer(self._ask(), **{
            f'{prefix}_street': "7 Lighthouse Avenue",
            'new1_name': "Second shop", 'new1_street': "1 Market Square", 'new1_city': "Toledo",
            'new1_country_id': str(self.spain.id),
            'new2_country_id': str(self.spain.id),
        })
        self.assertEqual(len(changes), 2, "A country without an address is not a new address")
        changes.action_accept()
        self.assertFalse(self.delivery.active, "The documents of the past keep the old address")
        self.assertEqual(self.delivery.street, "3 Dock Road")
        addresses = self.customer.child_ids.filtered(lambda child: child.type == 'delivery')
        self.assertEqual(set(addresses.mapped('street')), {"7 Lighthouse Avenue", "1 Market Square"})
        self.assertEqual(set(addresses.mapped('name')), {"North warehouse", "Second shop"})

        removed = addresses[0]
        changes = self._answer(self._ask(), **{f'delivery{removed.id}_remove': '1'})
        self.assertEqual(changes.operation, 'remove')
        changes.action_accept()
        self.assertFalse(removed.active)

    def test_people_by_role(self):
        self.company.myndaris_ask_order = 'ask'
        self.invoice_contact.active = False
        changes = self._answer(
            self._ask(), invoice_name="Liam Foster", invoice_email='liam@northwind.example.com',
            order_name="Emma Hughes", order_phone='+34 600 000 004')
        self.assertEqual(set(changes.mapped('operation')), {'create'})
        changes.action_accept()
        invoice = self.env['res.partner'].browse(self.customer.address_get(['invoice'])['invoice'])
        self.assertEqual(invoice.name, "Liam Foster")
        self.assertEqual(invoice.street, "12 Mill Street", "Odoo prints it on the invoices")
        order = self.customer.child_ids.filtered('myndaris_order_contact')
        self.assertEqual((order.name, order.type), ("Emma Hughes", 'contact'))
        contacts = self._ask()._get_page()['contacts']
        self.assertEqual([block['partner'] for block in contacts], [invoice, order])

    def test_person_of_the_orders_is_not_archived(self):
        self.company.myndaris_ask_order = 'ask'
        order = self.env['res.partner'].create({
            'parent_id': self.customer.id, 'name': "Anna Reed", 'function': "Warehouse manager",
            'email': 'anna@northwind.example.com', 'myndaris_order_contact': True})
        self._answer(self._ask(), order_name="Zoe Marsh").action_accept()
        self.assertTrue(order.active)
        new = self.customer.child_ids.filtered('myndaris_order_contact')
        self.assertEqual((new.name, new.email), ("Zoe Marsh", 'anna@northwind.example.com'))
        self.assertNotEqual(new.function, "Warehouse manager")
        self._answer(self._ask(), order_name='', order_email='').action_accept()
        self.assertTrue(new.active)
        self.assertFalse(new.myndaris_order_contact)

    def test_delivery_address_with_portal_access(self):
        new_test_user(
            self.env, login='data_portal', groups='base.group_portal', partner_id=self.delivery.id)
        name = self.delivery.name
        change = self._answer(self._ask(), **{f'delivery{self.delivery.id}_remove': '1'})
        self.assertIn("portal", change.notes)
        change.action_accept()
        self.assertTrue(self.delivery.active)
        self.assertEqual((self.delivery.name, self.delivery.street), (name, "3 Dock Road"))
        self.assertFalse(self._ask()._get_deliveries(), "It is not offered again")

    def test_contacts_of_other_companies_are_not_shown(self):
        other = self.env['res.company'].create({'name': "Other company"})
        (self.delivery | self.invoice_contact).company_id = other
        page = self._ask()._get_page()
        self.assertFalse(page['deliveries']['addresses'])
        self.assertFalse(page['contacts'][0]['partner'])

    def test_only_what_the_company_asks_for(self):
        self.company.write({
            'myndaris_ask_vat': 'show', 'myndaris_ask_phone': 'hide', 'myndaris_ask_address': 'hide',
            'myndaris_ask_delivery': 'hide', 'myndaris_ask_invoice': 'show'})
        update = self._ask()
        page = update._get_page()
        self.assertNotIn('phone', [row['name'] for row in page['fields']])
        self.assertFalse(page['address'] or page['deliveries'])
        changes, errors, _values = update._read_answer({
            'name': "Northwind", 'vat': 'ESB12345674', 'phone': '+34 600 000 009',
            'address_street': "Somewhere else", 'invoice_name': "Mallory", 'new1_name': "Mallory",
            'user_id': '1', 'comment': "x", 'credit_limit': '9'})
        self.assertFalse(errors)
        self.assertEqual([change['field_name'] for change in changes], ['name'])
        for name in ('vat', 'name'):
            self.company[f'myndaris_ask_{name}'] = 'show'
        for name in ('email', 'website', 'lang'):
            self.company[f'myndaris_ask_{name}'] = 'hide'
        self.assertFalse(update._get_page()['can_correct'])

    def test_values_are_checked(self):
        self.env['res.lang']._activate_lang('es_ES')
        update = self._ask()
        for name, value, is_valid in (
            ('email', 'new@northwind.example.com', True),
            ('email', 'a@example.com, b@example.com', False),
            ('email', '', False),
            ('name', '', False),
            ('phone', '(+34) 600-000-009 ext. 12', True),
            ('phone', 'call 600000009 or 600000008', False),
            ('phone', '600 000 009 / 600 000 008', False),
            ('phone', '', True),
            ('website', 'www.example.org/shop', True),
            ('website', 'javascript:alert(1)', False),
            ('website', 'https://user:pass@example.org', False),
            ('vat', 'ESB12345674', True),
            ('vat', 'ESB12345675', False),
            ('lang', 'xx_XX', False),
            ('address_street', '', False),
            ('address_country_id', '999999999', False),
            ('invoice_email', 'nonsense', False),
        ):
            with self.subTest(name=name, value=value):
                _changes, errors, values = update._read_answer(self._get_post(update, **{name: value}))
                self.assertEqual(not errors, is_valid)
                self.assertEqual(values.get(name), value)

    # === REVIEW AND RIGHTS === #

    def test_access_rights(self):
        update = self._ask()
        change = self._answer(update, phone='+34 600 000 009')
        stranger = new_test_user(self.env, login='data_stranger', groups='base.group_user')
        for record in (update, change):
            with self.subTest(model=record._name), self.assertRaises(AccessError):
                record.with_user(stranger).check_access('read')
        with self.assertRaises(AccessError):
            change.with_user(stranger).action_accept()
        with self.assertRaises(AccessError):
            self.customer.with_user(stranger).action_myndaris_ask_data()
        with self.assertRaises(AccessError):
            change.write({'new_values': {'phone': '+34 600 000 666'}})
        with self.assertRaises(AccessError):
            self.env['myndaris.data.update'].with_user(self.user).create({
                'partner_id': self.customer.id, 'email': 'mallory@example.com',
                'company_id': self.company.id})
        self.assertEqual(self.customer.phone, '+34 600 000 001')

    def test_nobody_can_write_the_answer_of_a_customer(self):
        update = self._ask().with_user(self.user)
        for values in (
            {'answered_by': "Somebody"}, {'state': 'confirmed'}, {'email': 'other@example.com'},
            {'user_id': self.user.id, 'date_answered': fields.Datetime.now()},
        ):
            with self.subTest(values=values), self.assertRaises(AccessError):
                update.write(values)
        update.user_id = self.env.ref('base.user_admin')
        update.message_post(body="We have called them")

    def test_other_companies_are_not_visible(self):
        update = self._ask()
        change = self._answer(update, phone='+34 600 000 009')
        other = self.env['res.company'].create({'name': "Other company"})
        other_user = new_test_user(
            self.env, login='data_other', groups='base.group_user,base.group_partner_manager',
            company_id=other.id, company_ids=[(6, 0, other.ids)])
        for record in (update, change):
            self.assertFalse(record.with_user(other_user).search([('id', '=', record.id)]))
        self.assertEqual(
            self.customer.with_user(other_user).with_company(other).myndaris_data_status, "Never")

    def test_answers_to_review_are_not_deleted(self):
        update = self._ask()
        self._answer(update, phone='+34 600 000 009')
        with self.assertRaises(UserError):
            update.unlink()
        update.action_reject_all()
        update.unlink()

    def test_comment_has_to_be_read(self):
        self.company.myndaris_accept_phone = True
        update = self._ask()
        changes, _errors, _values = update._read_answer(
            self._get_post(update, phone='+34 600 000 009'))
        update._register_answer("Olivia Bennett", changes, "We close in August")
        self.assertEqual(self.customer.phone, '+34 600 000 009')
        self.assertEqual(update.state, 'review')
        update.with_user(self.user).action_mark_reviewed()
        self.assertEqual(update.state, 'done')

    # === SCHEDULED ACTION AND SETTINGS === #

    def test_reminders_have_a_limit(self):
        DataUpdate = self.env['myndaris.data.update']
        update = self._ask()
        self._send(update)
        DataUpdate._cron_run()
        self.assertEqual(update.reminder_count, 0, "Too soon")
        update.date_last_mail -= timedelta(days=8)
        DataUpdate._cron_run()
        self.assertEqual(update.reminder_count, 1)
        self.assertIn(update.access_token, update.mail_id.body_html)
        update.date_last_mail -= timedelta(days=8)
        DataUpdate._cron_run()
        self.assertEqual(update.reminder_count, 1, "Only one reminder by default")
        update.with_user(self.user).action_remind()
        self.assertEqual(update.reminder_count, 2)
        update.date_last_mail -= timedelta(days=8)
        update.with_user(self.user).action_remind()
        self.assertEqual(update.reminder_count, 2, "Never more than two")

    def test_expired_and_old_data_checks(self):
        update = self._ask()
        self._send(update)
        update.date_expiry = fields.Date.today() - timedelta(days=1)
        self.assertFalse(update._is_open())
        self.env['myndaris.data.update']._cron_run()
        self.assertEqual(update.state, 'expired')
        self.assertFalse(update.access_token)
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE myndaris_data_update SET create_date = create_date - INTERVAL '25 months' "
            "WHERE id = %s", [update.id])
        update.invalidate_recordset()
        self.company.myndaris_data_keep_months = 0
        self.env['myndaris.data.update']._cron_run()
        self.assertTrue(update.exists())
        self.company.myndaris_data_keep_months = 24
        self.env['myndaris.data.update']._cron_run()
        self.assertFalse(update.exists())

    def test_email_that_comes_back(self):
        update = self._ask()
        self._send(update)
        update._message_receive_bounce('somebody@else.example.com', self.env['res.partner'])
        self.assertEqual(update.state, 'sent')
        update._message_receive_bounce('hello@northwind.example.com', self.customer)
        self.assertEqual(update.state, 'bounced')

    def test_checked_by_hand(self):
        self.invoice_contact.with_user(self.user).action_myndaris_mark_checked()
        self.assertEqual(self.customer.myndaris_data_checked_on, fields.Date.today())
        self.assertFalse(self.invoice_contact.myndaris_data_checked_on)
        self.assertEqual(
            self.invoice_contact.myndaris_data_status, self.customer.myndaris_data_status)

    def test_settings_are_reasonable(self):
        for values in (
            {'myndaris_link_days': 365}, {'myndaris_reminder_days': 1},
            {'myndaris_data_keep_months': -1},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.company.write(values)

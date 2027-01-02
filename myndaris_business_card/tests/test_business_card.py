import base64
import io
from datetime import timedelta

from PIL import Image
from psycopg2 import IntegrityError

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged
from odoo.tools import BinaryBytes, mute_logger

from odoo.addons.myndaris_business_card.tests.common import BusinessCardCommon, make_image
from odoo.addons.myndaris_business_card.tools.colors import get_contrast


@tagged('-at_install', 'post_install')
class TestBusinessCard(BusinessCardCommon):

    def _get_vcard_lines(self, card):
        content = card._get_vcard().decode()
        self.assertTrue(content.endswith('\r\n'))
        return content.replace('\r\n ', '').split('\r\n')

    def test_defaults(self):
        self.assertEqual((self.card.first_name, self.card.last_name), ("Ana", "García López"))
        self.assertEqual(self.card.slug, 'ana-garcia-lopez')
        self.assertTrue(self.card.url.endswith('/card/ana-garcia-lopez'))
        self.assertEqual(self.card.user_id, self.employee)
        self.assertEqual(self.card.company_name, self.company.name)
        self.assertEqual(self.card.address_id, self.company.partner_id, "Never the private address of the person")
        self.assertEqual(self.card.website_id, self.website)
        self.assertFalse(self.card.is_indexed)

    def test_slugs_are_unique(self):
        others = self.Card.create([{'name': "Ana García López"}, {'name': "ana garcia lopez"}, {'name': "李雷"}])
        self.assertEqual(others.mapped('slug'), ['ana-garcia-lopez-2', 'ana-garcia-lopez-3', 'card'])
        self.card.name = "Ana García Ruiz"
        self.assertEqual(self.card.slug, 'ana-garcia-lopez', "It may be printed")
        for slug in ("Ana", "ana garcia", "ana_garcia", "-ana", "a" * 61, "ana/garcia"):
            with self.subTest(slug=slug), self.assertRaises(ValidationError):
                self.card.slug = slug
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.cr.savepoint():
            others[0].slug = self.card.slug
            others.flush_recordset()

    def test_slugs_of_other_letters(self):
        for name, expected in (
            ("Jørgen Østergård", 'jorgen-ostergard'), ("Łukasz Żółć", 'lukasz-zolc'), ("Jürgen Groß", 'jurgen-gross'),
            ("Đorđe Æther", 'dorde-aether'), ("Þóra Sigurðardóttir", 'thora-sigurdardottir'), ("Γιώργος", 'card'), ("", ''),
        ):
            with self.subTest(name=name):
                self.assertEqual(self.Card._slugify(name), expected)

    def test_address_to_print(self):
        self.website.domain = "https://www.example.com"
        self.assertTrue(self.card.is_url_public)
        self.website.domain = "http://localhost:8069"
        self.assertFalse(self.card.is_url_public)

    def test_company_with_a_wrong_web_page(self):
        self.company.partner_id.website = "www.example.com - shop"
        self.assertFalse(self.Card.create({'name': "Luis Pérez"}).website_url)

    def test_names_corrected_by_hand(self):
        self.card.write({'first_name': "Ana García", 'last_name': "López"})
        self.card.name = "Ana García  López"
        self.assertEqual(self.card.last_name, "López")
        self.card.name = "Ana García Ruiz"
        self.assertEqual((self.card.first_name, self.card.last_name), ("Ana", "García Ruiz"))

    def test_phones_and_email_are_checked(self):
        for values in (
            {'mobile': "call me"}, {'phone': "+34 600 000 000 / 601"}, {'email': "ana"},
            {'email': "Ana García <ana@example.com>"}, {'website_url': "javascript:alert(1)"},
            {'mobile': "600 000 000", 'show_whatsapp': True}, {'color': "red"}, {'color_accent': "#12345"},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.card.write(values)
        self.card.email = "Ana@Example.com"
        self.card.show_whatsapp = True
        self.assertEqual(self.card._get_whatsapp_url(), 'https://wa.me/34600000000')
        self.card.mobile = "+34 600 000 000 ext. 12"
        self.assertEqual(self.card._get_whatsapp_url(), 'https://wa.me/34600000000')
        self.assertIn('TEL;TYPE=CELL,VOICE:+34600000000,12', self._get_vcard_lines(self.card))

    def test_links(self):
        self.card.link_ids = [
            Command.create({'url': "https://www.instagram.com/example"}),
            Command.create({'url': "@ana.garcia", 'network': 'linkedin'}),
            Command.create({'url': "www.example.com/meet", 'network': 'calendar'}),
            Command.create({'url': "www.example.com/catalog", 'name': "Our catalog"}),
        ]
        self.assertEqual(
            [(link.network, link.href, link.display_name) for link in self.card.link_ids], [
                ('instagram', 'https://www.instagram.com/example', "Instagram"),
                ('linkedin', 'https://www.linkedin.com/in/ana.garcia', "LinkedIn"),
                ('calendar', 'https://www.example.com/meet', "Book a meeting"),
                ('link', 'https://www.example.com/catalog', "Our catalog"),
            ])
        for values in (
            {'url': "javascript:alert(1)"}, {'url': "two words"}, {'url': "https://www.example.com/no-text"},
            {'url': "ana", 'network': 'calendar'},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.card.link_ids = [Command.create(values)]

    def test_type_of_a_changed_link(self):
        self.card.link_ids = [Command.create({'url': "https://www.linkedin.com/in/example"})]
        link = self.card.link_ids
        link.url = "@ana.garcia"
        self.assertEqual((link.network, link.href), ('linkedin', 'https://www.linkedin.com/in/ana.garcia'))
        link.write({'url': "https://www.example.com/catalog", 'name': "Our catalog"})
        self.assertEqual((link.network, link.href), ('link', 'https://www.example.com/catalog'))
        link.url = "https://x.com/example"
        self.assertEqual(link.network, 'x')
        with self.assertRaises(ValidationError):
            link.write({'url': "www.example.com", 'name': False})

    def test_vcard(self):
        self.card.write({
            'about': "Plants, pots; and more\nsince 1990",
            'phone': "+34 600 000 002",
            'photo': make_image(1200, 1600),
            'link_ids': [
                Command.create({'url': "https://www.linkedin.com/in/example"}),
                Command.create({'url': "https://www.example.com/hidden", 'name': "Hidden", 'is_visible': False}),
            ],
        })
        lines = self._get_vcard_lines(self.card)
        self.assertEqual(lines[:4], ['BEGIN:VCARD', 'VERSION:3.0', "N:García López;Ana;;;", "FN:Ana García López"])
        for line in (
            'TITLE:Sales Manager', 'TEL;TYPE=CELL,VOICE:+34600000000', 'TEL;TYPE=WORK,VOICE:+34600000002',
            'EMAIL;TYPE=INTERNET,WORK:ana@example.com', 'URL;TYPE=WORK:https://www.example.com',
            'NOTE:Plants\\, pots\\; and more\\nsince 1990', f'item1.URL:{self.card.url}',
            'item2.URL:https://www.linkedin.com/in/example', 'item2.X-ABLabel:LinkedIn',
        ):
            self.assertIn(line, lines)
        address, = (line for line in lines if line.startswith('ADR;TYPE=WORK:'))
        self.assertTrue(address.startswith('ADR;TYPE=WORK:;;Calle Mayor 1;Valencia;'))
        self.assertIn(';46001;', address)
        self.assertFalse([line for line in lines if 'hidden' in line.lower()])
        photo, = (line for line in lines if line.startswith('PHOTO;'))
        image = Image.open(io.BytesIO(base64.b64decode(photo.split(':', 1)[1])))
        self.assertEqual((image.format, image.size), ('JPEG', (480, 480)))

    def test_vcard_without_address(self):
        self.company.partner_id.write({'street': False, 'street2': False, 'city': False, 'zip': False})
        self.assertFalse([line for line in self._get_vcard_lines(self.card) if line.startswith('ADR')], "Only the country")
        self.card.address_id = False
        self.assertFalse([line for line in self._get_vcard_lines(self.card) if line.startswith('ADR')])

    def test_vcard_is_read_by_a_library(self):
        try:
            import vobject
        except ImportError:
            self.skipTest("The library to read vCard files is not installed")
        self.card.write({'about': "Más información", 'photo': make_image(300, 300)})
        contact = vobject.readOne(self.card._get_vcard().decode())
        self.assertEqual(contact.fn.value, "Ana García López")
        self.assertEqual((contact.n.value.given, contact.n.value.family), ("Ana", "García López"))
        self.assertEqual(contact.org.value, [self.company.name])
        self.assertEqual(contact.note.value, "Más información")
        self.assertEqual(contact.adr.value.street, "Calle Mayor 1")
        self.assertEqual(Image.open(io.BytesIO(contact.photo.value)).format, 'JPEG')

    def test_photo_formats(self):
        """ A transparent picture goes to the phone on a white background, and the formats that phones do not read are refused. """
        self.card.photo = make_image(200, 300, mode='RGBA', color=(0, 0, 0, 0))
        image = Image.open(io.BytesIO(self.card._get_photo_jpeg(480)))
        self.assertEqual((image.format, image.size), ('JPEG', (200, 200)))
        self.assertGreater(min(image.getpixel((100, 100))), 250)
        # A WEBP picture of one pixel.
        webp = BinaryBytes(base64.b64decode('UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA=='))
        with self.assertRaises(ValidationError):
            self.card.photo = webp
        contact = self.env['res.partner'].create({'name': "Luis Pérez", 'image_1920': webp})
        values, is_incomplete = self.Card._get_person_values(contact, self.company)
        self.assertFalse(values['photo'])
        self.assertTrue(is_incomplete)
        # The initials that Odoo draws for the users are not a photo that somebody misses.
        self.assertTrue(self.manager.image_1920)
        values, is_incomplete = self.Card._get_person_values(self.manager.partner_id, self.company)
        self.assertFalse(values['photo'] or is_incomplete)

    def test_qr_code(self):
        png = Image.open(io.BytesIO(self.card._get_qr_png()))
        self.assertEqual((png.format, png.size), ('PNG', (1000, 1000)))
        png = png.convert('L')
        self.assertEqual(png.getpixel((5, 5)), 255, "White margin")
        # The drawing of the SVG is the same as the one of the PNG.
        svg = self.card._get_qr_svg().decode()
        side = int(svg.split('viewBox="0 0 ')[1].split(' ')[0])
        black = set()
        for piece in svg.split('<path d="')[1].split('"')[0].split('z')[:-1]:
            left, top = (int(value) for value in piece[1:].split('h')[0].split(' '))
            black.update((left + offset, top) for offset in range(int(piece.split('h')[1].split('v')[0])))
        scale = 1000 / side
        for x in range(side):
            for y in range(side):
                is_black = png.getpixel((int((x + 0.5) * scale), int((y + 0.5) * scale))) < 128
                self.assertEqual((x, y) in black, is_black, (x, y))

    def test_style_of_the_team_and_of_the_card(self):
        self.company.primary_color = '#AA3322'
        self.assertEqual(self.card._get_style(), ('signature', '#AA3322', '#AA3322'))
        self.website.write({
            'myndaris_card_design': 'night', 'myndaris_card_own_colors': True, 'myndaris_card_color': '#112233',
            'myndaris_card_color_accent': '#FFCC00'})
        self.assertEqual(self.card._get_style(), ('night', '#112233', '#FFCC00'))
        self.card.write({'own_design': True, 'design': 'paper', 'color': '#445566'})
        self.assertEqual(self.card._get_style(), ('paper', '#445566', '#445566'))
        self.assertEqual(
            self.card._get_style({'own_design': True, 'design': 'x', 'color': 'red;}', 'color_accent': ''}),
            ('signature', '#AA3322', '#AA3322'), "Wrong values are ignored")
        self.company.primary_color = 'rgb(1, 2, 3)'
        self.assertEqual(self.card._get_style({'own_design': True, 'design': 'x', 'color': 'red'})[1], '#1F4E79')

    def test_texts_are_readable_with_any_color(self):
        for design in ('signature', 'portrait', 'night', 'paper'):
            for color in ('#FFFFFF', '#000000', '#FFE600', '#1F4E79', '#E5007E', '#00A651'):
                palette = self.card._get_palette(design, color, color)
                for text, background in (
                    ('ink', 'surface'), ('ink', 'tile'), ('ink', 'page'), ('muted', 'surface'), ('muted', 'tile'),
                    ('link', 'surface'), ('link', 'tile'), ('button-ink', 'button'), ('brand-ink', 'brand'),
                ):
                    with self.subTest(design=design, color=color, text=text, background=background):
                        self.assertGreaterEqual(get_contrast(palette[text], palette[background]), 4.5)

    def test_rights(self):
        other = self.Card.create({'name': "Other Person"})
        cards = self.Card.with_user(self.employee).search([])
        self.assertEqual(cards, self.card, "People only see their own card")
        with self.assertRaises(AccessError):
            other.with_user(self.employee).read(['name'])
        own = self.card.with_user(self.employee)
        self.assertFalse(own.can_edit)
        with self.assertRaises(AccessError):
            own.about = "Hello"
        with self.assertRaises(AccessError):
            own.link_ids = [Command.create({'url': "@ana", 'network': 'x'})]
        self.website.myndaris_card_self_edit = True
        own.invalidate_recordset()
        self.assertTrue(own.can_edit)
        own.write({'about': "Hello", 'mobile': "+34 600 000 005"})
        own.link_ids = [Command.create({'url': "@ana", 'network': 'x'})]
        for values in ({'name': "Boss"}, {'job_title': "Boss"}, {'state': 'off'}, {'slug': 'boss'}, {'user_id': self.manager.id}):
            with self.subTest(values=values), self.assertRaises(AccessError):
                own.write(values)
        with self.assertRaises(AccessError):
            self.Card.with_user(self.employee).create({'name': "Me"})
        with self.assertRaises(AccessError):
            own.unlink()
        with self.assertRaises(AccessError):
            own.link_ids.card_id = other
        managed = other.with_user(self.manager)
        managed.write({'job_title': "Boss", 'state': 'published'})
        self.assertTrue(managed.can_edit)

    def test_form_of_each_user(self):
        self.website.myndaris_card_self_edit = True
        with Form(self.card.with_user(self.employee)) as form:
            form.about = "I help shops to choose their plants"
        self.assertEqual(self.card.about, "I help shops to choose their plants")
        with Form(self.Card.with_user(self.manager)) as form:
            form.name = "New Person"
            form.mobile = "+34 600 000 009"
        self.assertEqual(form.record.slug, 'new-person')

    def test_other_company(self):
        company = self.env['res.company'].create({'name': "Other Company"})
        card = self.Card.create({'name': "Far Away", 'company_id': company.id})
        self.assertEqual(card.company_name, "Other Company")
        self.assertTrue(card.website_id)
        self.assertNotIn(card, self.Card.with_user(self.manager).search([]))

    def test_leavers_are_switched_off(self):
        contact = self.env['res.partner'].create({'name': "Former Person"})
        former = self.Card.create({'name': "Former Person", 'partner_id': contact.id, 'state': 'published'})
        draft = self.Card.create({'name': "Draft Person", 'partner_id': contact.id})
        self.assertFalse(former.has_left)
        contact.active = False
        former.invalidate_recordset()
        self.assertTrue(former.has_left)
        self.Card._cron_daily()
        self.assertEqual((former.state, former.date_off), ('off', fields.Date.today()))
        self.assertEqual((draft.state, self.card.state), ('draft', 'published'))
        self.employee.active = False
        self.card.invalidate_recordset()
        self.Card._cron_daily()
        self.assertEqual(self.card.state, 'off')

    def test_archived_user_or_contact(self):
        user = self.card.user_id
        self.card.partner_id = self.env['res.partner'].create({'name': "Ana García López"})
        self.card.user_id = user
        self.assertFalse(self.card.has_left)
        user.active = False
        self.assertTrue(self.card.has_left)
        self.card.user_id = False
        self.assertFalse(self.card.has_left)
        self.card.partner_id.active = False
        self.assertTrue(self.card.has_left)

    def test_deleted_contact_or_user(self):
        contact = self.env['res.partner'].create({'name': "Luis Pérez"})
        cards = self.Card.create([
            {'name': "Luis Pérez", 'partner_id': contact.id, 'state': 'published'},
            {'name': "Luis Pérez", 'partner_id': contact.id},
        ])
        contact.unlink()
        self.assertEqual(cards.mapped('state'), ['off', 'draft'])
        self.assertEqual(self.card.state, 'published')
        self.employee.unlink()
        self.assertEqual(self.card.state, 'off')

    def test_merged_contact(self):
        contact, duplicate = self.env['res.partner'].create([{'name': "Luis Pérez"}, {'name': "Luis Pérez"}])
        card = self.Card.create({'name': "Luis Pérez", 'partner_id': duplicate.id, 'state': 'published'})
        self.env['base.partner.merge.automatic.wizard']._merge((contact + duplicate).ids, contact)
        self.assertFalse(duplicate.exists())
        self.assertEqual((card.partner_id, card.state), (contact, 'published'))

    def test_user_created_after_the_card(self):
        contact, other = self.env['res.partner'].create([
            {'name': "Luis Pérez", 'email': "luis@example.com"}, {'name': "Eva Ruiz", 'email': "eva@example.com"}])
        card, other_card = self.Card.create([
            {'name': "Luis Pérez", 'partner_id': contact.id}, {'name': "Eva Ruiz", 'partner_id': other.id}])
        self.assertFalse(card.user_id)
        user = new_test_user(self.env, 'card_luis', groups='base.group_user', partner_id=contact.id)
        new_test_user(self.env, 'card_eva', groups='base.group_portal', partner_id=other.id)
        self.Card._cron_daily()
        self.assertEqual(card.user_id, user)
        self.assertFalse(other_card.user_id, "Customers of the portal cannot edit cards")
        card.user_id = self.manager
        card.action_update_from_contact()
        self.assertEqual(card.user_id, self.manager, "Chosen by hand")
        card.user_id = False
        card.with_user(self.manager).action_update_from_contact()
        self.assertEqual(card.user_id, user)

    def test_website_with_cards_is_not_deleted(self):
        website = self.env['website'].create({'name': "Second Website"})
        self.card.website_id = website
        with self.assertRaises(UserError):
            website.unlink()
        self.card.website_id = self.website
        website.unlink()
        self.assertTrue(self.card.exists())

    def test_employee_profile_decides(self):
        if 'hr.employee' not in self.env:
            self.skipTest("The Employees app is not installed")
        employee = self.env['hr.employee'].create({
            'name': "Ana García López", 'user_id': self.employee.id, 'job_title': "Head of Sales",
            'company_id': self.company.id})
        values, _is_incomplete = self.Card._get_person_values(self.employee.partner_id, self.company)
        self.assertEqual(values['job_title'], "Head of Sales")
        self.card.invalidate_recordset()
        self.assertFalse(self.card.has_left)
        self.employee.active = False
        self.assertTrue(employee.active and self.card.has_left, "Although the employee profile is active")
        self.employee.active = True
        self.assertFalse(self.card.has_left)
        employee.active = False
        # The public profile is a view of the database.
        self.env.flush_all()
        self.card.invalidate_recordset()
        self.assertTrue(self.card.has_left)

    def test_old_details_are_deleted(self):
        self.card.write({
            'about': "Hello", 'photo': make_image(), 'show_whatsapp': True,
            'link_ids': [Command.create({'url': "@ana", 'network': 'x'})]})
        self.assertFalse(self.card.erase_date)
        self.card.action_switch_off()
        self.assertEqual(self.card.erase_date, fields.Date.add(fields.Date.today(), months=12))
        self.card.date_off = fields.Date.today() - timedelta(days=300)
        self.Card._cron_daily()
        self.assertTrue(self.card.email)
        self.card.date_off = fields.Date.today() - timedelta(days=400)
        self.website.myndaris_card_erase_months = 0
        self.assertFalse(self.card.erase_date)
        self.Card._cron_daily()
        self.assertTrue(self.card.email, "0 keeps everything")
        self.website.myndaris_card_erase_months = 12
        self.Card._cron_daily()
        for name in ('photo', 'mobile', 'email', 'job_title', 'about', 'link_ids', 'partner_id', 'user_id'):
            self.assertFalse(self.card[name], name)
        self.assertEqual((self.card.state, self.card.slug), ('off', 'ana-garcia-lopez'), "The QR code still works")
        self.assertFalse(self.card.erase_date, "There is nothing else to delete")
        self.card.action_publish()
        self.assertFalse(self.card.date_off)

    def test_create_for_the_team(self):
        Wizard = self.env['myndaris.business.card.create'].with_user(self.manager)
        contact = self.env['res.partner'].create({
            'name': "Luis Pérez", 'function': "Driver", 'phone': "+34 600 000 003", 'email': "Luis <luis@example.com>",
            'street': "Private street 5", 'city': "Private city", 'image_1920': make_image()})
        broken = self.env['res.partner'].create({'name': "Eva Ruiz", 'phone': "ask for Eva", 'email': "nothing"})
        wizard = Wizard.create({'source': 'users'})
        self.assertIn(self.manager.partner_id, wizard.partner_ids)
        self.assertNotIn(self.employee.partner_id, wizard.partner_ids, "Already has a card")
        wizard = Wizard.with_context(
            active_model='res.partner', active_ids=(contact + broken + self.employee.partner_id).ids).create({})
        self.assertEqual((wizard.source, len(wizard.partner_ids), wizard.existing_count), ('contacts', 3, 1))
        notice = wizard.action_create()
        self.assertEqual(notice['tag'], 'display_notification')
        self.assertIn("Eva Ruiz", notice['params']['message'])
        self.assertNotIn("Luis Pérez", notice['params']['message'])
        cards = self.Card.search(notice['params']['next']['domain'], order='id')
        self.assertEqual(cards.partner_id, contact + broken)
        card = cards.filtered(lambda card: card.partner_id == contact)
        self.assertEqual(
            (card.name, card.job_title, card.phone, card.email, card.state),
            ("Luis Pérez", "Driver", "+34 600 000 003", "luis@example.com", 'draft'))
        self.assertTrue(card.photo)
        self.assertEqual(card.address_id, self.company.partner_id)
        self.assertFalse((cards - card).phone or (cards - card).email, "What is not valid is left out")
        with self.assertRaises(UserError):
            wizard.action_create()
        wizard = Wizard.create({'source': 'users', 'partner_ids': [Command.set(self.manager.partner_id.ids)]})
        self.assertEqual(wizard.action_create()['res_model'], 'myndaris.business.card', "Nothing to warn about")

    def test_update_from_contact(self):
        self.employee.partner_id.write({'function': "Director", 'phone': "+34 600 000 008"})
        self.card.about = "Hello"
        self.card.action_update_from_contact()
        self.assertEqual((self.card.job_title, self.card.phone, self.card.about), ("Director", "+34 600 000 008", "Hello"))
        self.employee.partner_id.phone = "ask for Ana"
        notice = self.card.action_update_from_contact()
        self.assertIn(self.card.name, notice['params']['message'])
        self.assertEqual(self.card.phone, "+34 600 000 008")

    def test_new_job_in_all_the_languages(self):
        self.env['res.lang']._activate_lang('es_ES')
        contact, spanish = self.employee.partner_id, self.card.with_context(lang='es_ES')
        spanish.job_title = "Jefa de ventas"
        contact.function = "Sales Manager"
        self.card.action_update_from_contact()
        self.assertEqual(spanish.job_title, "Jefa de ventas", "The job is the same: its translation is still right")
        contact.function = "Director"
        self.card.action_update_from_contact()
        self.assertEqual((self.card.job_title, spanish.job_title), ("Director", "Director"))

    def test_copy(self):
        self.card.link_ids = [Command.create({'url': "www.example.com/catalog", 'name': "Our catalog"})]
        copy = self.card.copy()
        self.assertEqual((copy.name, copy.slug, copy.state), ("Ana García López (copy)", 'ana-garcia-lopez-copy', 'draft'))
        self.assertEqual(copy.link_ids.name, "Our catalog")
        self.assertFalse(copy.user_id or copy.partner_id)

    def test_printed_sheets(self):
        self.card.photo = make_image()
        cards = self.card + self.Card.create([{'name': f"Person {number}"} for number in range(11)])
        self.assertEqual([len(sheet) for sheet in cards._get_sheets()], [10, 2])
        self.assertEqual([len(sheet) for sheet in cards[:2]._get_sheets(copies=10)], [10, 10])
        Report = self.env['ir.actions.report'].with_user(self.manager)
        for name, count in (('action_report_badges', 12), ('action_report_paper_cards', 120)):
            with self.subTest(name=name):
                content = Report._render_qweb_html(f'myndaris_business_card.{name}', cards.ids)[0].decode()
                self.assertEqual(content.count('class="o_mbc_print_qr"'), count)
                self.assertIn("Ana García López", content)

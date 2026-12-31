import json
from datetime import timedelta
from unittest.mock import patch

from psycopg2 import IntegrityError
from psycopg2.errors import SerializationFailure

from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.myndaris_bio_links.models.bio_page import (
    COLOR_FIELDS, STYLE_COLORS, _get_contrast, _get_ink)


@tagged('-at_install', 'post_install')
class TestBioPage(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env.ref('base.default_website')
        cls.website.domain = 'https://www.example.com'
        cls.website.company_id.write({
            'social_instagram': 'https://www.instagram.com/example', 'social_linkedin': 'example'})
        cls.Page = cls.env['myndaris.bio.page'].with_context(lang='en_US')
        cls.Page.search([]).unlink()

    def test_new_page_is_ready_to_use(self):
        with Form(self.Page) as form:
            form.name = "Café Olé & Friends"
        page = form.save()
        self.assertEqual(page.website_id, self.website)
        self.assertEqual(page.slug, 'cafe-ole-friends')
        self.assertEqual(page.url, 'https://www.example.com/links/cafe-ole-friends')
        self.assertEqual(page.button_ids.mapped('href'), ['/', '/contactus'])
        self.assertEqual(page.button_ids.mapped('icon'), ['website', 'email'])
        self.assertIn('https://www.instagram.com/example', page.social_ids.mapped('href'))
        self.assertNotIn('linkedin', page.social_ids.mapped('network'), "It is not a whole address")
        self.assertFalse(page.is_published)
        self.assertFalse(page.show_credit)

    def test_address_is_unique_and_stable(self):
        page, other = self.Page.create([{'name': "Olive"}, {'name': "Olive"}])
        self.assertEqual((page.slug, other.slug), ('olive', 'olive-2'))
        page.name = "Another name"
        self.assertEqual(page.slug, 'olive', "The address can be printed on a QR code")
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            other.slug = 'olive'
            other.flush_recordset()
        website = self.env['website'].create({'name': "Other"})
        self.assertEqual(self.Page.create({'name': "Olive", 'website_id': website.id}).slug, 'olive')

    def test_invalid_address(self):
        page = self.Page.create({'name': "Olive"})
        for slug in ('Olive', 'olive thyme', 'olive/thyme', '-olive', 'olive--thyme', 'a' * 61):
            with self.subTest(slug=slug), self.assertRaises(ValidationError):
                page.slug = slug
        self.assertEqual(self.Page.create({'name': "你好"}).slug, 'page')

    def test_copy(self):
        page = self.Page.create({
            'name': "Olive", 'is_published': True,
            'button_ids': [Command.create({'name': "Shop", 'url': '/shop'})],
            'social_ids': [Command.create({'kind': 'social', 'url': 'https://www.tiktok.com/@olive'})],
        })
        self.env['myndaris.bio.stat'].sudo()._count(page)
        copy = page.copy()
        self.assertEqual((copy.name, copy.slug), ("Olive (copy)", 'olive-copy'))
        self.assertEqual(copy.button_ids.mapped('name'), ["Shop"])
        self.assertEqual(copy.social_ids.mapped('network'), ['tiktok'])
        self.assertFalse(copy.is_published)
        self.assertEqual(copy.view_count, 0)

    def test_colors(self):
        page = self.Page.create({'name': "Olive", 'style': 'night'})
        self.assertEqual(tuple(page[name] for name in COLOR_FIELDS), STYLE_COLORS['night'])
        page.color_button = '#112233'
        self.assertIn('--o-mbl-button: #112233;', page._get_css_variables())
        page.style = 'pop'
        self.assertEqual(page.color_button, '#FFFFFF')
        for color in ('red', '#12345', '#123456;background:url(//example.com)'):
            with self.subTest(color=color), self.assertRaises(ValidationError):
                page.color_background = color

    def test_texts_can_be_read(self):
        """ WCAG 2.2 AA asks for a contrast of 4.5:1. """
        for style, (background, background_end, button, highlight) in STYLE_COLORS.items():
            with self.subTest(style=style):
                self.assertGreaterEqual(_get_ink(background, background_end)[1], 4.5)
                self.assertGreaterEqual(_get_ink(button)[1], 4.5)
                self.assertGreaterEqual(_get_ink(highlight)[1], 4.5)
        for color in ('#777777', '#808080', '#FF0000', '#00AA55', '#8C6BFF'):
            with self.subTest(color=color):
                ink, contrast = _get_ink(color)
                self.assertGreaterEqual(contrast, 4.5)
                self.assertAlmostEqual(contrast, _get_contrast(color, ink))
        page = self.Page.create({'name': "Olive"})
        self.assertFalse(page.is_hard_to_read)
        page.write({'color_background': '#FFFFFF', 'color_background_end': '#000000'})
        self.assertTrue(page.is_hard_to_read)

    def test_title_and_description(self):
        page = self.Page.create({'name': "Olive", 'bio': "Seasonal kitchen\nin the   old town. " + "Tasty food. " * 30})
        values = page._get_render_values()
        self.assertEqual(values['title'], "Olive | %s" % self.website.name)
        self.assertTrue(values['description'].startswith("Seasonal kitchen in the old town. Tasty"))
        self.assertLessEqual(len(values['description']), 161)
        page.write({'meta_title': "My links", 'meta_description': "All about us"})
        values = page._get_render_values()
        self.assertEqual((values['title'], values['description']), ("My links", "All about us"))

    def test_structured_data(self):
        page = self.Page.create({
            'name': "Olive </script><script>", 'button_ids': [],
            'social_ids': [
                Command.create({'kind': 'social', 'url': '@olive', 'network': 'instagram'}),
                Command.create({'kind': 'social', 'url': 'hello@example.com'}),
            ],
        })
        data = page._get_render_values()['structured_data']
        self.assertNotIn('</script>', data.__html__())
        owner = json.loads(data.__html__())['mainEntity']
        self.assertEqual(owner['name'], "Olive </script><script>")
        self.assertEqual(owner['sameAs'], ['https://www.instagram.com/olive'])

    def test_statistics(self):
        page = self.Page.create({'name': "Olive"})
        button = page.button_ids[0]
        Stat = self.env['myndaris.bio.stat'].sudo()
        for link in (None, None, None, button, button):
            Stat._count(page, link)
        self.assertEqual((page.view_count, page.click_count, button.click_count), (3, 2, 2))
        self.assertEqual(Stat.search_count([('page_id', '=', page.id)]), 2, "One line per day, not per visit")
        Stat.create({
            'page_id': page.id, 'kind': 'view', 'total': 50, 'date': fields.Date.today() - timedelta(days=90)})
        page.invalidate_recordset()
        self.assertEqual(page.view_count, 3, "Only the last 30 days")
        self.assertEqual(page.action_view_statistics()['domain'], [('page_id', '=', page.id)])
        button.unlink()
        self.assertEqual((page.view_count, page.click_count), (3, 0))

    def test_many_visitors_at_once(self):
        """ A visit rejected by the database is added to another line of the day, without repeating the request. """
        page = self.Page.create({'name': "Olive"})
        Stat = self.env['myndaris.bio.stat'].sudo()
        Stat._count(page)
        with patch.object(self.env.registry['myndaris.bio.stat'], '_add_one') as add_one:
            add_one.side_effect = [SerializationFailure(), SerializationFailure(), None]
            self.assertTrue(Stat._count(page))
            counters = [call.args[2] for call in add_one.call_args_list]
            self.assertEqual((len(counters), len(set(counters)), counters[0]), (3, 3, 0))
            add_one.side_effect = SerializationFailure()
            self.assertFalse(Stat._count(page), "It is lost: the server must not wait")
        Stat._add_one(page, None, counters[2])
        page.invalidate_recordset()
        self.assertEqual(page.view_count, 2, "The lines of the day are added up")
        self.assertEqual(Stat.search_count([('page_id', '=', page.id)]), 2)

    def test_qr_code(self):
        page = self.Page.create({'name': "Olive"})
        self.assertTrue(page.qr_code)
        self.assertIn('/qr_code/qr-olive.png', page.action_download_qr()['url'])

    def test_access_rights(self):
        page = self.Page.create({'name': "Olive"})
        designer = new_test_user(self.env, 'bio_designer', groups='base.group_user,website.group_website_designer')
        employee = new_test_user(self.env, 'bio_employee', groups='base.group_user')
        page.with_user(designer).name = "Olive & Thyme"
        with self.assertRaises(AccessError):
            page.with_user(employee).read(['name'])
        with self.assertRaises(AccessError):
            self.env['myndaris.bio.stat'].with_user(designer).create({
                'page_id': page.id, 'kind': 'view', 'date': fields.Date.today(), 'total': 1000})
        self.assertNotIn('counter', self.env['myndaris.bio.stat'].with_user(designer).fields_get())

    def test_other_company(self):
        company = self.env['res.company'].create({'name': "Other company"})
        website = self.env['website'].create({'name': "Other website", 'company_id': company.id})
        page = self.Page.create({'name': "Hidden", 'website_id': website.id})
        designer = new_test_user(self.env, 'bio_designer', groups='base.group_user,website.group_website_designer')
        self.assertNotIn(page, self.Page.with_user(designer).search([]))
        with self.assertRaises(AccessError):
            page.button_ids[0].with_user(designer).name = "Changed"

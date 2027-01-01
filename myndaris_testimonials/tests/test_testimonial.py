from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from .common import TEXT, TestimonialMixin


@tagged('post_install', '-at_install')
class TestTestimonial(TestimonialMixin, TransactionCase):

    def test_company_cannot_rewrite(self):
        testimonial = self._create_testimonial(publish=False).with_user(self.manager)
        for values in ({'text': "They are the best!"}, {'rating': '4'}, {'name': "Another Name"}, {'can_publish': False},
                       {'state': 'published'}, {'is_verified': True}, {'origin': 'manual'}):
            with self.assertRaises(UserError, msg=str(values)):
                testimonial.write(values)
        testimonial.write({'answer': "Thank you, Jane.", 'tag_ids': [(4, self.tag.id)], 'sequence': 3})
        with self.assertRaises(UserError):
            testimonial.copy()
        with self.assertRaises(UserError):
            testimonial.unlink()

    def test_short_text(self):
        testimonial = self._create_testimonial().with_user(self.manager)
        testimonial.short_text = "They listened to us [...] finished on time."
        self.assertEqual(testimonial.short_text, "[…] They listened to us […] finished on time. […]")
        for text in ("They are wonderful", "happy with our old garden", "finished on time. […] They listened to us"):
            with self.assertRaises(ValidationError, msg=text):
                testimonial.short_text = text
        testimonial.short_text = TEXT
        self.assertFalse(testimonial.short_text, "The complete text is not a shortened one")

    def test_manual(self):
        with self.assertRaises(UserError):
            self._create_manual(origin='request')
        with self.assertRaises(UserError):
            self._create_manual(is_verified=True)
        testimonial = self._create_manual(source=False, can_publish=False)
        self.assertEqual((testimonial.origin, testimonial.state), ('manual', 'new'))
        testimonial.text = f"{TEXT} And cheap."
        with self.assertRaises(UserError):
            testimonial.action_publish()
        testimonial.can_publish = True
        with self.assertRaises(UserError, msg="The source is shown on the website"):
            testimonial.action_publish()
        testimonial.source = "A letter"
        testimonial.action_publish()
        self.assertEqual(testimonial.state, 'published')
        self.assertFalse(testimonial.is_verified)
        with self.assertRaises(UserError, msg="Once published, its text is not changed"):
            testimonial.text = TEXT
        with self.assertRaises(UserError):
            testimonial.unlink()
        self._create_manual().unlink()

    def test_source_url(self):
        with self.assertRaises(ValidationError):
            self._create_manual(source_url='javascript:alert(1)')

    def test_hide(self):
        testimonial = self._create_testimonial().with_user(self.manager)
        window = self.env['myndaris.testimonial.hide'].with_user(self.manager).with_context(
            testimonial.action_hide()['context'])
        self.assertNotIn('private', dict(window._get_reasons()))
        window.create({'reason': 'offensive'}).action_hide()
        self.assertEqual((testimonial.state, testimonial.hidden_reason), ('hidden', 'offensive'))
        self.assertEqual(self.website._get_myndaris_testimonial_stats()['hidden'], 1)
        testimonial.action_review_again()
        self.assertEqual((testimonial.state, testimonial.hidden_reason), ('new', False))

    def test_nothing_disappears_without_trace(self):
        testimonial = self._create_invited(rating='1').with_user(self.manager)
        other = self.env['website'].create({'name': "Other Website", 'company_id': self.company.id})
        with self.assertRaises(UserError, msg="It would disappear from its website"):
            testimonial.website_id = other
        testimonial.website_id = False
        with self.assertRaises(UserError):
            testimonial.website_id = other
        testimonial.action_withdraw()
        self.assertEqual((testimonial.state, testimonial.withdrawn_by), ('withdrawn', 'company'))
        self.assertIn(self.manager.partner_id, testimonial.message_ids.author_id, "Who has done it is kept")
        for website in (self.website, other):
            stats = website._get_myndaris_testimonial_stats()
            self.assertEqual((stats['published'], stats['withdrawn']), (0, 1))
        ask = testimonial.request_id
        mail = self._get_mails(ask)[-1:]
        self.assertEqual(mail.email_to, 'jane@example.com')
        self.assertIn("We have withdrawn your testimonial", mail.subject)
        self.assertIn(ask._get_token(), mail.body_html, "Its author can write it again")
        for record in (testimonial, ask.with_user(self.manager)):
            with self.assertRaises(UserError, msg=record._name):
                record.unlink()
        with self.assertRaises(UserError):
            testimonial.action_withdraw()
        testimonial.sudo()._update_from_person(self._get_form())
        self.assertEqual(self.website._get_myndaris_testimonial_stats()['withdrawn'], 0)

    def test_erased_ones_are_not_reviewed_again(self):
        testimonial = self._create_testimonial()
        testimonial._hide('offensive')
        testimonial._erase()
        for method in ('action_review_again', 'action_keep_private', 'action_publish', 'action_hide', 'action_withdraw'):
            with self.assertRaises(UserError, msg=method):
                getattr(testimonial.with_user(self.manager), method)()
        self.assertEqual(self.website._get_myndaris_testimonial_stats()['hidden'], 1)

    def test_not_to_be_published(self):
        testimonial = self._create_testimonial(publish=False, can_publish=False).with_user(self.manager)
        with self.assertRaises(UserError):
            testimonial.action_publish()
        testimonial.action_keep_private()
        self.assertEqual(testimonial.state, 'hidden')
        self.assertEqual(self.website._get_myndaris_testimonial_stats()['hidden'], 0, "The person decided it")
        with self.assertRaises(UserError):
            self._create_testimonial(publish=False).action_keep_private()

    def test_stats(self):
        for rating in ('5', '5', '4', '1', '0'):
            self._create_testimonial(rating=rating)
        self._create_testimonial(publish=False, rating='1')
        stats = self.website._get_myndaris_testimonial_stats()
        self.assertEqual((stats['published'], stats['rated'], stats['waiting']), (5, 4, 1))
        self.assertEqual(stats['average'], 3.7, "15 / 4 is 3.75, and it is never rounded up")
        self.assertEqual([bar[1] for bar in stats['bars']], [2, 1, 0, 0, 1])

    def test_websites_and_companies(self):
        testimonial = self._create_testimonial()
        other_company = self.env['res.company'].create({'name': "Another Company"})
        other = self.env['website'].create({'name': "Other Website", 'company_id': self.company.id})
        foreign = self.env['website'].create({'name': "Foreign Website", 'company_id': other_company.id})
        self.assertEqual(self.website._get_myndaris_testimonials(), testimonial)
        self.assertFalse(other._get_myndaris_testimonials())
        testimonial.website_id = False
        self.assertEqual(other._get_myndaris_testimonials(), testimonial)
        self.assertFalse(foreign._get_myndaris_testimonials())
        testimonial.sudo().company_id = other_company
        self.assertFalse(self.Testimonial.with_user(self.manager).search([]))
        alone = self.env['res.company'].create({'name': "Without Website"})
        testimonial = self._create_testimonial(publish=False)
        testimonial.write({'company_id': alone.id, 'website_id': False})
        with self.assertRaises(UserError, msg="No website would show it"):
            testimonial.action_publish()

    def test_change_and_withdraw(self):
        testimonial = self._create_testimonial()
        testimonial.write({'short_text': "They listened to us", 'answer': "Thank you"})
        testimonial._update_from_person(self._get_form())
        self.assertEqual(testimonial.state, 'published', "Nothing has changed")
        self.assertTrue(testimonial.short_text)
        testimonial._update_from_person(self._get_form(text="It took too long, and the plants were not good."))
        self.assertEqual(testimonial.state, 'new', "What is new is reviewed again")
        self.assertFalse(testimonial.short_text)
        testimonial._withdraw()
        self.assertEqual(testimonial.state, 'withdrawn')
        self.assertFalse(testimonial.name or testimonial.text or testimonial.answer or testimonial.permission_text)
        with self.assertRaises(UserError):
            testimonial.with_user(self.manager).action_publish()
        testimonial._update_from_person(self._get_form())
        self.assertEqual((testimonial.state, testimonial.text), ('new', TEXT))
        testimonial.with_user(self.manager).action_withdraw()
        self.assertTrue(testimonial.is_erased)

    def test_no_permission_any_more(self):
        testimonial = self._create_testimonial()
        testimonial._update_from_person(self._get_form(can_publish=False, permission_text=''))
        self.assertNotEqual(testimonial.state, 'published')
        self.assertFalse(testimonial.permission_on)

    def test_translation(self):
        self.env['res.lang']._activate_lang('fr_FR')
        self.env['res.lang']._activate_lang('es_ES')
        testimonial = self._create_testimonial(lang='en_US')
        testimonial.translation_ids = [(0, 0, {'lang': 'es_ES', 'text': "Nos escucharon."})]
        english, spanish, french = (
            testimonial.with_context(lang=lang)._get_public_values()[0] for lang in ('en_US', 'es_ES', 'fr_FR'))
        self.assertFalse(english['original'] or english['translated_from'])
        self.assertEqual(
            (spanish['text'], spanish['original'], spanish['translated_from']), ("Nos escucharon.", TEXT, "English"))
        self.assertEqual((french['text'], french['text_lang']), (TEXT, 'en-US'))

    def test_access(self):
        testimonial = self._create_testimonial()
        with self.assertRaises(AccessError):
            testimonial.with_user(self.employee).read(['text'])
        testimonial.with_user(self.user).read(['text', 'state'])
        for method in ('action_publish', 'action_hide', 'action_withdraw', 'action_review_again'):
            with self.assertRaises(AccessError, msg=method):
                getattr(testimonial.with_user(self.user), method)()
        with self.assertRaises(AccessError):
            testimonial.with_user(self.user).answer = "Thanks"

    def test_retention(self):
        self.website.myndaris_testimonial_retention_months = 12
        published, hidden, private, recent = (self._create_testimonial() for _index in range(4))
        hidden._hide('advertising')
        private._hide('private')
        recent._hide('private')
        (published + hidden + private).state_date = fields.Datetime.now() - timedelta(days=400)
        self.Testimonial._cron_daily()
        self.assertFalse(private.exists())
        self.assertTrue(recent.exists().text)
        self.assertTrue(published.text)
        self.assertTrue(hidden.exists().is_erased)
        self.assertEqual(self.website._get_myndaris_testimonial_stats()['hidden'], 1, "It goes on counting")

    def test_retention_of_private_requests(self):
        partners = self.env['res.partner'].create([
            {'name': f"John {name}", 'email': f'{name}@example.com'} for name in ('hidden', 'company', 'person')])
        hidden, company, person = (self._create_invited(partner) for partner in partners)
        hidden._hide('offensive')
        company.with_user(self.manager).action_withdraw()
        person._withdraw()
        requests = (hidden + company + person).request_id
        self.Testimonial._cron_daily()
        self.assertEqual(len(requests.exists()), 3, "Their links still work")
        (hidden + company + person).state_date = fields.Datetime.now() - timedelta(days=400)
        self.env.cr.execute(
            "UPDATE myndaris_testimonial_request SET create_date = create_date - interval '400 days'")
        self.env.invalidate_all()
        self.Testimonial._cron_daily()
        self.assertFalse(requests.exists())
        self.assertFalse(person.exists())
        for testimonial in (hidden, company):
            self.assertTrue(testimonial.is_erased)
            self.assertFalse(testimonial.partner_id or testimonial.request_id or testimonial.name)
            messages = self.env['mail.message'].search(
                [('model', '=', testimonial._name), ('res_id', '=', testimonial.id)])
            self.assertNotIn("Jane", str(messages.read(['body', 'subject', 'record_name'])))
        stats = self.website._get_myndaris_testimonial_stats()
        self.assertEqual((stats['hidden'], stats['withdrawn']), (1, 1))

    def test_visitor_with_account(self):
        portal = self._create_user('testimonial_portal', ['base.group_portal'])
        testimonial = self.Testimonial.with_user(portal).sudo()._create_from_person(self._get_form(), self.website)
        self.assertNotIn(portal, testimonial.create_uid + testimonial.write_uid)
        self.assertNotIn(portal.partner_id, testimonial.message_ids.author_id + testimonial.message_partner_ids)
        testimonial.message_subscribe(portal.partner_id.ids)
        testimonial._withdraw()
        self.assertNotIn(portal.partner_id, testimonial.message_partner_ids)

    def test_reviewer(self):
        self.website.myndaris_testimonial_user_id = False
        group = self.env.ref('myndaris_testimonials.group_testimonial_manager')
        testimonial = self._create_testimonial(publish=False)
        self.assertEqual(len(testimonial.activity_ids), 1)
        self.assertIn(group, testimonial.activity_ids.user_id.all_group_ids, "Somebody always knows it")
        testimonial = self._create_invited(publish=False)
        self.assertIn(group, testimonial.activity_ids.user_id.all_group_ids)
        notice = self.env['mail.message'].search([
            ('model', '=', testimonial._name), ('res_id', '=', testimonial.id),
            ('partner_ids', 'in', self.user.partner_id.ids)])
        self.assertEqual(len(notice), 1, "Who asked for it cannot review it, but knows that it has arrived")
        other = self.env['res.partner'].create({'name': "John Doe", 'email': 'john@example.com'})
        testimonial = self._create_invited(other, publish=False, user=self.manager)
        self.assertEqual(testimonial.activity_ids.user_id, self.manager)

    def test_reviewer_of_the_open_form(self):
        settings = self.env['res.config.settings'].with_user(self.manager).new({
            'website_id': self.website.id, 'myndaris_testimonial_user_id': False, 'myndaris_testimonial_open_form': True})
        settings._onchange_myndaris_testimonial_open_form()
        self.assertEqual(settings.myndaris_testimonial_user_id, self.manager)

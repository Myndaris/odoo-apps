from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.mail.tests.common import mail_new_test_user

from .common import MailingRestCommon


@tagged('post_install', '-at_install')
class TestMailingRestReports(MailingRestCommon):

    def test_who_is_resting(self):
        self._create_past(self.anna, 5)
        last = self._create_past(self.anna + self.ben, 2)
        mailing = self._create_mailing().with_user(self.user_marketing)
        action = mailing.action_myndaris_rest_people()
        People = self.env[action['res_model']].with_user(self.user_marketing).with_context(**action['context'])
        people = People.search([])
        self.assertEqual(set(people.ids), set((self.anna + self.ben).ids))
        anna = people.filtered(lambda person: person.id == self.anna.id)
        self.assertEqual((anna.name, anna.email, anna.received), ("Anna", "anna@example.com", 2))
        self.assertEqual(anna.last_mailing_id, last)
        self.assertEqual((anna.free_date - anna.last_date.date()).days, 7)
        self.assertEqual(anna.action_open_recipient()['res_id'], self.anna.id)
        self.assertEqual(People.search_count([('email', 'ilike', 'ben')]), 1)
        self.assertFalse(People.with_context(myndaris_rest_mailing_id=False).search([]))

    def test_who_was_left_out(self):
        self._create_past(self.anna, 5)
        mailing = self._send(self._create_mailing())
        action = mailing.action_myndaris_rest_people()
        self.assertEqual(action['res_model'], 'mailing.trace')
        self.assertTrue(action['context']['search_default_filter_myndaris_rest'])
        self.assertEqual(action['views'][0][0], self.env.ref('myndaris_mailing_rest.mailing_trace_view_list').id)

    def test_frequency(self):
        for days in (1, 5, 20, 60, 200):
            self._create_past(self.anna, days)
        self._create_past(self.ben, 40, trace_status='open')
        self._create_past(self.carla, 400)
        self._create_past(self.dario, 3, trace_status='bounce')
        self._send(self._create_mailing(contact_list_ids=[(6, 0, self.newsletter.ids)]))

        lines = {line.email: line for line in self.env['myndaris.mailing.frequency'].with_user(self.user_marketing).search([])}
        anna, ben = lines[self.anna.email], lines[self.ben.email]
        self.assertEqual((anna.received_7, anna.received_30, anna.received_90, anna.received_365), (2, 3, 4, 5))
        self.assertEqual((anna.name, anna.frequency, anna.left_out_90), ("Anna", '3', 1))
        self.assertEqual((ben.received_7, ben.received_30, ben.received_90, ben.opened_90), (1, 1, 2, 1))
        self.assertEqual(lines[self.carla.email].received_365, 1, "Only the mailing that has just been sent")
        self.assertEqual(ben.action_open_recipient()['res_id'], self.ben.id)
        groups = self.env['myndaris.mailing.frequency']._read_group([], ['frequency'], ['__count'])
        self.assertEqual(dict(groups)['3'], 1)

        self.ben.unlink()
        ben = self.env['myndaris.mailing.frequency'].browse(ben.id)
        self.assertFalse(ben.name)
        with self.assertRaises(UserError):
            ben.action_open_recipient()

    def test_access(self):
        employee = mail_new_test_user(self.env, login='employee_rest', groups='base.group_user')
        for model in ('myndaris.mailing.frequency', 'myndaris.mailing.rest.person'):
            with self.subTest(model=model), self.assertRaises(AccessError):
                self.env[model].with_user(employee).search([])

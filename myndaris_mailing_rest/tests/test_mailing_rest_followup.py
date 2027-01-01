from datetime import datetime, timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import MailingRestCommon


@tagged('post_install', '-at_install')
class TestMailingRestFollowup(MailingRestCommon):

    def _send_with_people_resting(self, **values):
        self._create_past(self.anna, 2)
        self._create_past(self.ben, 5)
        return self._send(self._create_mailing(**values))

    def test_scheduled_when_everyone_has_rested(self):
        mailing = self._create_mailing(myndaris_rest_later=True)
        self._create_past(self.anna, 2)
        self._create_past(self.ben, 5)
        self.assertIn("will receive this mailing later", mailing.myndaris_rest_message)
        self._send(mailing)
        followup = mailing.myndaris_rest_followup_ids
        self.assertEqual(len(followup), 1)
        self.assertEqual(followup.state, 'in_queue')
        self.assertEqual(followup.subject, mailing.subject)
        self.assertFalse(followup.myndaris_rest_later, "It must not chain more mailings")
        expected = fields.Datetime.now() + timedelta(days=5)
        self.assertLess(abs(followup.schedule_date - expected), timedelta(minutes=3))
        self.assertFalse(followup.myndaris_rest_count, "On that date everyone has rested")
        self.assertEqual(set(followup._get_remaining_recipients()), set((self.anna + self.ben).ids))
        self.assertIn("resting", mailing.message_ids[0].body)

        # five days later
        self.env['mailing.trace'].search([('sent_datetime', '!=', False)]).sent_datetime = (
            fields.Datetime.now() - timedelta(days=8))
        self._send(followup)
        self.assertEqual(self._sent_to(followup), {self.anna.email, self.ben.email})
        self.assertFalse(followup.myndaris_rest_followup_ids)

        mailing._myndaris_rest_plan_followup()
        self.assertEqual(mailing.myndaris_rest_followup_ids, followup, "Only one later mailing")

    @freeze_time('2027-03-24 08:30:20')  # 9:30 in Madrid, before the clocks change
    def test_at_the_same_hour(self):
        self.env.user.tz = 'Europe/Madrid'
        self._create_past(self.anna, 0, sent_datetime=datetime(2027, 3, 22, 15, 0))
        mailing = self._send(self._create_mailing(myndaris_rest_later=True))
        self.assertEqual(mailing.myndaris_rest_followup_ids.schedule_date, datetime(2027, 3, 29, 7, 30))

    def test_copies_are_for_the_same_people(self):
        followup = self._send_with_people_resting(myndaris_rest_later=True).myndaris_rest_followup_ids
        duplicate = followup.copy()
        self.assertEqual(set(duplicate._get_remaining_recipients()), set((self.anna + self.ben).ids))
        self.assertEqual(followup.myndaris_rest_source_id.action_myndaris_rest_followup()['res_id'], followup.id)
        with self.assertRaises(ValidationError):
            followup.ab_testing_enabled = True

    def test_not_asked_for(self):
        mailing = self._send_with_people_resting()
        self.assertFalse(mailing.myndaris_rest_followup_ids)
        self.assertEqual(mailing.myndaris_rest_count, 2)

    def test_prepare_it_by_hand(self):
        mailing = self._send_with_people_resting().with_user(self.user_marketing)
        action = mailing.action_myndaris_rest_followup()
        followup = self.env['mailing.mailing'].browse(action['res_id'])
        self.assertEqual((followup.state, followup.myndaris_rest_source_id), ('draft', mailing))
        self.assertEqual(mailing.action_myndaris_rest_followup()['res_id'], followup.id)

    def test_people_who_leave_the_list(self):
        followup = self._send_with_people_resting(myndaris_rest_later=True).myndaris_rest_followup_ids
        self.anna.list_ids = False
        self.assertEqual(followup._get_remaining_recipients(), self.ben.ids)

    def test_source_deleted(self):
        """Without the first mailing nobody knows who was left out, so nobody receives it again."""
        mailing = self._send_with_people_resting(myndaris_rest_later=True)
        followup = mailing.myndaris_rest_followup_ids
        mailing.unlink()
        self.assertTrue(followup.exists())
        self.assertFalse(followup._get_remaining_recipients())

    def test_final_mailing_of_an_ab_test(self):
        self._create_past(self.anna, 2)
        campaign = self.env['utm.campaign'].create({'name': "Summer", 'ab_testing_winner_selection': 'manual'})
        version = self._send(self._create_mailing(
            ab_testing_enabled=True, ab_testing_pc=25, campaign_id=campaign.id, myndaris_rest_later=True))
        self.assertFalse(version.myndaris_rest_followup_ids)
        version.action_select_as_winner()
        winner = self._send(campaign.ab_testing_winner_mailing_id)
        followup = winner.myndaris_rest_followup_ids
        self.assertFalse(followup.ab_testing_enabled)
        self.assertEqual(followup._get_remaining_recipients(), self.anna.ids)

    def test_uninstall(self):
        """Without the module, a later mailing must not go to the whole list."""
        followup = self._send_with_people_resting(myndaris_rest_later=True).myndaris_rest_followup_ids
        self.newsletter.subscription_ids.filtered(lambda sub: sub.contact_id == self.ben).opt_out = True
        followup._myndaris_rest_fix_recipients()
        self.env.invalidate_all()
        self.assertEqual(followup.state, 'draft')
        self.assertEqual(followup.mailing_model_real, 'mailing.contact')
        followup.myndaris_rest_followup = False  # the field disappears with the module
        self.assertEqual(followup._get_remaining_recipients(), self.anna.ids)

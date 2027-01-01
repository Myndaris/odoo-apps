from datetime import timedelta

from odoo.exceptions import UserError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .common import ResendCommon


@tagged('post_install', '-at_install')
class TestResendAuto(ResendCommon):

    def _send_auto(self, **values):
        mailing = self._create_mailing(**{
            'myndaris_resend_auto': True,
            'myndaris_resend_auto_days': 4,
            'myndaris_resend_auto_subject': "Have you seen this?",
            'myndaris_resend_auto_preview': "In case you missed it",
            **values,
        })
        mailing.action_put_in_queue()
        self._run_queue()
        return mailing

    def test_automatic_resend(self):
        mailing = self._send_auto()
        self.assertEqual(mailing.state, 'done')
        resend = mailing.myndaris_resend_ids
        self.assertEqual(len(resend), 1)
        self.assertEqual(resend.subject, "Have you seen this?")
        self.assertEqual(resend.preview, "In case you missed it")
        self.assertEqual(resend.myndaris_resend_mode, 'not_opened')
        self.assertEqual(resend.state, 'in_queue')
        self.assertEqual(resend.schedule_date, mailing.sent_date + timedelta(days=4))
        self.assertFalse(resend.myndaris_resend_auto)
        # it is prepared only once, also if the user has deleted it
        self._run_queue()
        self.assertEqual(len(mailing.myndaris_resend_ids), 1)
        resend.unlink()
        self._run_queue()
        self.assertFalse(mailing.myndaris_resend_ids)

    def test_it_goes_out_on_its_day(self):
        mailing = self._send_auto()
        resend = mailing.myndaris_resend_ids
        self._trace(mailing, self.anna).set_opened()
        self._run_queue()
        self.assertEqual(resend.state, 'in_queue')
        resend.schedule_date -= timedelta(days=5)
        self._run_queue()
        self.assertEqual(resend.state, 'done')
        self.assertEqual(len(self._sent_to(resend)), 4)
        self.assertNotIn("anna@example.com", self._sent_to(resend))
        self.assertFalse(resend.myndaris_resend_ids)

    def test_everybody_opened_it(self):
        mailing = self._send_auto()
        mailing.mailing_trace_ids.set_opened()
        resend = mailing.myndaris_resend_ids
        resend.schedule_date -= timedelta(days=5)
        self._run_queue()
        self.assertEqual(resend.state, 'done')
        self.assertFalse(resend.mailing_trace_ids)

    def test_only_if_asked(self):
        mailing = self._send_auto(myndaris_resend_auto=False)
        self.assertEqual(mailing.state, 'done')
        self.assertFalse(mailing.myndaris_resend_ids)

    def test_a_copy_is_resent_too(self):
        mailing = self._send_auto()
        duplicate = mailing.copy()
        self.assertTrue(duplicate.myndaris_resend_auto)
        self.assertFalse(duplicate.myndaris_resend_auto_done)
        self.assertFalse(duplicate.myndaris_resend_mode)

    def test_days(self):
        with self.assertRaises(ValidationError):
            self._create_mailing(myndaris_resend_auto=True, myndaris_resend_auto_days=0)

    def test_one_failure_does_not_stop_the_others(self):
        Mailing = type(self.env['mailing.mailing'])
        create = Mailing._myndaris_resend_create

        def fail(mailing, *args, **kwargs):
            if mailing.subject == "Wrong":
                raise ValueError("Something is wrong")
            return create(mailing, *args, **kwargs)

        self.patch(Mailing, '_myndaris_resend_create', fail)
        with mute_logger('odoo.addons.myndaris_resend_mailing.models.mailing_mailing'):
            wrong = self._send_auto(subject="Wrong")
            right = self._send_auto(subject="Right")
            self._run_queue()
        self.assertFalse(wrong.myndaris_resend_ids)
        self.assertTrue(right.myndaris_resend_ids)
        # it is said in the mailing, only once
        self.assertTrue(wrong.myndaris_resend_auto_done)
        self.assertEqual(len(wrong.message_ids.filtered(lambda message: "could not be prepared" in message.body)), 1)

    def test_a_resend_that_cannot_be_scheduled(self):
        """It is left as a draft and the person responsible for the mailing is told."""
        marketer = new_test_user(
            self.env, login='resend_marketer', groups='base.group_user,mass_mailing.group_mass_mailing_user')
        mailing = self._create_sent(
            self.contacts, days=1, user_id=marketer.id, myndaris_resend_auto=True,
            myndaris_resend_auto_subject="Have you seen this?")
        manual = self.env['mailing.mailing'].browse(self._create_wizard(mailing).action_send()['res_id'])
        with mute_logger('odoo.addons.myndaris_resend_mailing.models.mailing_mailing'):
            self._run_queue()
            self._run_queue()
        resend = mailing.myndaris_resend_ids - manual
        self.assertEqual(len(resend), 1)
        self.assertEqual((resend.state, resend.subject), ('draft', "Have you seen this?"))
        self.assertEqual(manual.state, 'in_queue')
        message = mailing.message_ids.filtered(lambda message: "left as a draft" in message.body)
        self.assertEqual(len(message), 1)
        self.assertIn("Another resend of this mailing is already waiting", message.body)
        self.assertIn(f'data-oe-id="{resend.id}"', message.body)
        self.assertEqual(message.notified_partner_ids, marketer.partner_id)

    def test_the_wizard_knows_the_automatic_resend(self):
        mailing = self._send_auto()
        resend = mailing.myndaris_resend_ids
        wizard = self._create_wizard(mailing)
        self.assertEqual(wizard.waiting_id, resend)
        self.assertEqual(wizard.waiting_date, resend.schedule_date)
        with self.assertRaises(UserError):
            wizard.action_send()
        resend.action_cancel()
        wizard = self._create_wizard(mailing)
        self.assertFalse(wizard.waiting_id)
        self.assertTrue(wizard.action_send())

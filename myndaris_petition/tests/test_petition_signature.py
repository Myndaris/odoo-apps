from datetime import timedelta

from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from .common import PetitionMixin


@tagged('post_install', '-at_install')
class TestPetitionSignature(PetitionMixin, TransactionCase):

    def test_email_key(self):
        for email, key in {
            'jane@example.com': 'jane@example.com',
            'jane+tag@example.com': 'jane@example.com',
            'j.ane+tag@googlemail.com': 'jane@gmail.com',
            'j.ane@example.com': 'j.ane@example.com',
            '+@example.com': '+@example.com',
        }.items():
            with self.subTest(email=email):
                self.assertEqual(self.Signature._get_email_key(email), key)

    def test_confirmation_email(self):
        signature = self._send_form(
            "one@example.com", name="Buy at spam dot com", city="Spam City", comment="Spam comment")
        self.assertEqual(signature.state, 'pending')
        mail = self._get_mails(signature)
        self.assertEqual(mail.email_to, "one@example.com")
        self.assertIn(self.petition.name, mail.subject)
        self.assertIn("Green Neighbours", mail.body_html)
        self.assertIn(signature._get_token(), mail.body_html)
        self.assertRegex(mail.body_html, r"(?i)[^-]color: ?#fff", "The text of the button can be read")
        self.assertNotIn("spam", (mail.subject + mail.body_html).lower(), "Nothing of the form is sent to the address")

    def test_same_person_only_counts_once(self):
        first = self._sign("jane@example.com")
        self._get_mails(first).unlink()
        self.assertFalse(self._send_form("jane+again@example.com"))
        self.assertFalse(self._send_form("jane@example.com"))
        mail = self._get_mails(first)
        self.assertEqual(len(mail), 1, "Only one reminder a day")
        self.assertIn("already signed", mail.subject)
        first.reminded_on -= timedelta(days=2)
        self._send_form("jane@example.com")
        self.assertEqual(len(self._get_mails(first)), 2)
        self.assertEqual(self.petition.signature_count, 1)
        # In another petition, the same person can sign.
        other = self.env['myndaris.petition'].create({'name': "Other"})
        self.assertEqual(self._sign("jane@example.com", other).petition_id, other)

    def test_confirm(self):
        first, second = self._send_form("jane@example.com", name="Joker"), self._send_form("jane+2@example.com")
        self.assertEqual(second._confirm({'name': "Jane Doe", 'is_public': True}), second)
        self.assertEqual((second.name, second.is_public, second.state), ("Jane Doe", True, 'confirmed'))
        self.assertTrue(second.date_confirmed)
        self.assertFalse(first.exists(), "The other forms of the same person are deleted")
        date = second.date_confirmed
        self.assertEqual(second._confirm({'name': "Again"}), second)
        self.assertEqual((second.name, second.date_confirmed), ("Jane Doe", date))

    def test_confirm_when_already_signed(self):
        signature = self._sign("jane@example.com")
        pending = self.Signature.create({'petition_id': self.petition.id, 'name': "Jane", 'email': "jane+2@example.com"})
        self.assertEqual(pending._confirm({}), signature)
        self.assertFalse(pending.exists())
        self.assertEqual(self.petition.signature_count, 1)
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.Signature.create({
                'petition_id': self.petition.id, 'name': "Jane", 'email': "jane@example.com", 'state': 'confirmed'})
            self.env.flush_all()

    def test_emails_per_address(self):
        """ Nobody can use the forms to fill the mailbox of another person. """
        sent = [self._send_form(f"victim+{number}@example.com") for number in range(5)]
        self.assertEqual([len(signature) for signature in sent], [1, 1, 1, 0, 0])
        others = self.env['myndaris.petition'].create([{'name': f"Petition {number}"} for number in range(2)])
        sent = [self._send_form("victim@example.com", petition) for petition in others for _number in range(3)]
        self.assertEqual([len(signature) for signature in sent], [1, 1, 1, 0, 0, 0])
        self.assertTrue(self._send_form("somebody.else@example.com"))
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE myndaris_petition_signature SET create_date = %s", (fields.Datetime.now() - timedelta(days=2),))
        self.env.invalidate_all()
        self.assertTrue(self._send_form("victim@example.com"))

    def test_token(self):
        signature, other = self._send_form("one@example.com"), self._send_form("two@example.com")
        self.assertTrue(signature._is_token_valid(signature._get_token()))
        for token in (other._get_token(), '', None, 'ñ', signature._get_token()[:-1]):
            self.assertFalse(signature._is_token_valid(token))
        signature._anonymize()
        self.assertFalse(signature._is_token_valid(signature._get_token()))

    def test_link_has_the_language_of_the_signer(self):
        french = self.env['res.lang']._activate_lang('fr_FR')
        self.website.language_ids += french
        signature = self._send_form("one@example.com")
        self.assertIn(f"/petitions/signature/{signature.id}?token=", signature._get_link())
        self.assertNotIn(f"/{french.url_code}/", signature._get_link())
        signature.lang = 'fr_FR'
        self.assertIn(f"/{french.url_code}/petitions/signature/{signature.id}", signature._get_link())

    def test_public_name(self):
        signature = self._send_form("one@example.com")
        self.assertEqual(signature._get_public_name(), "Jane D.")
        signature.name = "Jane"
        self.assertEqual(signature._get_public_name(), "Jane")
        self.petition.signer_display = 'full'
        signature.name = "Jane  Doe Smith"
        self.assertEqual(signature._get_public_name(), "Jane D.", "The signer has not agreed to more")
        signature.public_name_mode = 'full'
        self.assertEqual(signature._get_public_name(), "Jane Doe Smith")
        self.petition.signer_display = 'initial'
        self.assertEqual(signature._get_public_name(), "Jane D.")

    def test_public_list(self):
        shown = self._sign("shown@example.com", is_public=True)
        hidden = self._sign("hidden@example.com", is_public=True)
        hidden.is_hidden = True
        secret = self._sign("secret@example.com", comment="My reasons")
        self._send_form("pending@example.com", is_public=True)
        self.assertEqual(self.petition._get_signers(), shown)
        with self.assertRaises(ValidationError):
            secret.show_comment = True
        self.petition.signer_display = 'none'
        self.assertFalse(self.petition._get_signers())

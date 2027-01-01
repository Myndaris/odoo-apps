from datetime import date, timedelta

from freezegun import freeze_time
from lxml import etree

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import TODAY, ClubCommon


@tagged('post_install', '-at_install')
@freeze_time(TODAY)
class TestClubMember(ClubCommon):

    def test_create_from_a_list(self):
        """A spreadsheet only has names and emails, and some old numbers."""
        sequence = self.env.ref('myndaris_club_members.sequence_club_member')
        taken = f"{sequence.number_next_actual:04d}"
        old = self._create_member("Old Number", number=taken)
        new = self._create_member("New Number")
        self.assertEqual(old.partner_id.name, "Old Number")
        self.assertEqual(old.partner_id.email, 'old@example.com')
        self.assertTrue(new.number)
        self.assertNotEqual(new.number, taken)
        self.assertEqual(new.payer_id, new.partner_id)

    @mute_logger('odoo.sql_db')
    def test_one_membership_per_contact(self):
        member = self._create_member()
        with self.assertRaises(Exception), self.cr.savepoint():
            self.Member.create({'partner_id': member.partner_id.id, 'type_id': self.youth.id})

    def test_minor_and_guardian(self):
        guardian = self.env['res.partner'].create({'name': "Mum Test", 'email': 'mum@example.com'})
        child = self._create_member("Leo Test", birthdate=date(2017, 5, 1), type_id=self.youth.id)
        self.assertTrue(child.is_minor)
        self.assertEqual(child.age, 9)
        self.assertEqual(child._get_mail_partner(), child.partner_id)
        child.guardian_id = guardian
        self.assertEqual(child.payer_id, guardian)
        self.assertEqual(child._get_mail_partner(), guardian)
        with self.assertRaises(ValidationError):
            child.birthdate = TODAY + timedelta(days=2)

    def test_status_of_the_year(self):
        member = self._create_member()
        self.assertEqual(member.state, 'renew')
        self.assertFalse(member._get_status(TODAY)[1])
        fee = self._renew(member, mode='fee')
        self.assertEqual((fee.date_start, fee.date_end, fee.date_due), (date(2027, 3, 1), date(2027, 12, 31), date(2027, 4, 9)))
        self.assertEqual((fee.amount, fee.joining_amount), (60, 10))
        self.assertEqual((member.state, member.valid_until), ('pending', date(2027, 4, 9)))
        self.assertEqual(member._get_status(date(2027, 4, 10)), ('unpaid', False, False))
        fee.action_mark_paid()
        self.assertEqual((member.state, member.valid_until), ('active', date(2027, 12, 31)))
        # The club has some days to renew after the end
        self.assertEqual(member._get_status(date(2028, 1, 5)), ('renew', True, date(2028, 1, 30)))
        self.assertEqual(member._get_status(date(2028, 2, 1)), ('renew', False, False))

    def test_not_valid_before_joining(self):
        """Somebody who signs up in December for the next year."""
        member = self._create_member(join_date=date(2028, 1, 1))
        fee = self._renew(member, until=date(2028, 1, 1), mode='fee')
        self.assertEqual((fee.date_start, fee.date_due), (date(2028, 1, 1), date(2028, 1, 31)))
        self.assertEqual((member.state, member.valid_until), ('renew', False))
        self.assertFalse(member._get_status(date(2027, 12, 31))[1])
        self.assertEqual(member._get_status(date(2028, 1, 1)), ('pending', True, date(2028, 1, 31)))
        fee.action_mark_paid()
        self.assertFalse(member._get_status(date(2027, 12, 31))[1])
        self.assertEqual(member._get_status(date(2028, 1, 1)), ('active', True, date(2028, 12, 31)))

    def test_unpaid_period_gives_no_extra_days(self):
        self.adult.write({'period_type': 'joining', 'period_months': '1'})
        member = self._create_member(join_date=date(2027, 2, 20))
        fee = self._renew(member, mode='fee')
        self.assertEqual((fee.date_end, fee.date_due), (date(2027, 3, 19), date(2027, 4, 9)))
        self.assertEqual(member._get_status(date(2027, 3, 25)), ('renew', True, date(2027, 4, 9)))
        self.assertEqual(member._get_status(date(2027, 4, 10)), ('unpaid', False, False))

    def test_valid_only_until_the_leaving_date(self):
        member = self._create_member()
        self._renew(member, mode='paid')
        member.left_date = date(2027, 6, 30)
        self.assertEqual((member.state, member.valid_until), ('active', date(2027, 6, 29)))

    def test_cron_updates_the_status(self):
        member = self._create_member()
        self._renew(member, mode='fee')
        self.assertEqual(member.state, 'pending')
        with freeze_time('2027-04-20'):
            self.assertEqual(member.state, 'pending')
            self.Member._cron_update_states()
            self.assertEqual(member.state, 'unpaid')

    def test_trial(self):
        self.adult.trial_days = 15
        member = self._create_member(join_date=TODAY)
        self.assertEqual(member.trial_end, date(2027, 3, 24))
        self.assertEqual((member.state, member.valid_until), ('trial', date(2027, 3, 24)))
        self.assertFalse(member._get_next_fees(TODAY))
        fee = self._renew(member, until=date(2027, 3, 31), mode='fee')
        self.assertEqual(fee.date_start, date(2027, 3, 25))
        self.assertEqual(member._get_status(date(2027, 3, 26))[0], 'pending')

    def test_life_membership(self):
        honorary = self.Type.create({'name': "Test Honorary", 'fee': 0, 'period_type': 'unlimited'})
        member = self._create_member(type_id=honorary.id)
        fee = self._renew(member)
        self.assertEqual((fee.state, fee.date_end), ('paid', False))
        self.assertEqual(member._get_status(date(2060, 1, 1)), ('active', True, False))
        self.assertFalse(member._get_next_fees(date(2060, 1, 1)))
        # They become an ordinary member: the fee for life was only for the other type
        member.type_id = self.adult
        self.assertEqual(member.state, 'renew')
        fee = self._renew(member, mode='paid')
        self.assertEqual((fee.type_id, fee.date_end), (self.adult, date(2027, 12, 31)))
        self.assertEqual((member.state, member.valid_until), ('active', date(2027, 12, 31)))

    def test_leave_and_join_again(self):
        member = self._create_member()
        fee = self._renew(member, mode='fee')
        wizard = self.env['myndaris.club.leave'].with_user(self.club_user).create({
            'member_ids': [(6, 0, member.ids)], 'left_date': TODAY, 'leave_reason': 'moved'})
        self.assertTrue(wizard.has_fees)
        wizard.action_confirm()
        self.assertEqual((member.state, fee.state), ('left', 'cancel'))
        self.assertFalse(member._get_next_fees(date(2030, 1, 1)))
        with self.assertRaises(UserError):
            member.action_print_card()
        member.type_id.trial_days = 15
        member.action_rejoin()
        self.assertEqual((member.state, member.join_date), ('renew', TODAY), "The trial is only for new members")
        with self.assertRaises(UserError):
            member.action_rejoin()

    def test_first_joining_date(self):
        member = self._create_member(join_date=date(2015, 6, 1), left_date=date(2020, 1, 1))
        member.action_rejoin()
        self.assertEqual((member.join_date, member._get_first_year()), (TODAY, 2015))
        self.env.flush_all()
        rows = self.env['myndaris.club.evolution'].search([('member_id', '=', member.id)], order='date')
        self.assertEqual(rows.mapped('date'), [date(2015, 6, 1), date(2020, 1, 1), TODAY])
        self.assertEqual(rows.mapped('balance'), [1, -1, 1])

    def test_undo_a_leaving(self):
        planned = self._create_member("Planned Test", join_date=date(2015, 6, 1), left_date=date(2027, 12, 31))
        mistake = self._create_member("Mistake Test", join_date=date(2015, 6, 1), left_date=TODAY)
        self.assertEqual((planned.state, mistake.state), ('renew', 'left'))
        members = (planned | mistake).with_user(self.club_user)
        members.action_undo_leave()
        for member in members:
            self.assertEqual((member.state, member.left_date, member.join_date), ('renew', False, date(2015, 6, 1)))

    def test_leave_at_the_end_of_the_year(self):
        member = self._create_member()
        self._renew(member, mode='paid')
        member.left_date = date(2028, 1, 1)
        self.assertEqual(member.state, 'active')
        self.assertFalse(member._get_next_fees(date(2028, 2, 1)))

    def test_delete_personal_data(self):
        member = self._create_member("Secret Person", notes="Private", birthdate=date(1990, 1, 1))
        fee = self._renew(member, mode='paid')
        partner = member.partner_id
        file = self.env['ir.attachment'].create({
            'name': "authorization.txt", 'raw': b"Signed", 'res_model': member._name, 'res_id': member.id})
        with self.assertRaises(UserError):
            member.with_user(self.club_manager).action_delete_personal_data()
        member.write({'left_date': TODAY, 'leave_reason': 'request'})
        number = member.number
        with self.assertRaises(AccessError):
            member.with_user(self.club_user).action_delete_personal_data()
        member.with_user(self.club_manager).action_delete_personal_data()
        self.assertFalse(partner.exists(), "Nothing else used the contact")
        self.assertTrue(member.is_anonymized)
        self.assertEqual((member.name, member.number, member.type_id), ("Former member", number, self.adult))
        self.assertFalse(member.birthdate or member.notes or member.sudo().card_token or member.sudo().check_token)
        self.assertFalse(member.message_ids)
        self.assertFalse(file.exists())
        self.assertNotIn("Secret", fee.name)
        self.assertEqual(fee.total, 70)

    def test_delete_personal_data_of_one_of_the_family(self):
        """The fee that they share is still of the rest of the family, who need somebody to pay it."""
        group = self.env['myndaris.club.family'].create({'name': "Test Family"})
        dad = self._create_member("Dad Family", type_id=self.family.id, family_id=group.id)
        mum = self._create_member("Mum Family", type_id=self.family.id, family_id=group.id)
        fee = self._renew(dad | mum, mode='fee')
        self.assertEqual(fee.payer_id, dad.partner_id)
        self._leave(dad)
        self.assertEqual(fee.state, 'to_invoice')
        partner = dad.partner_id
        dad.with_user(self.club_manager).action_delete_personal_data()
        self.assertFalse(partner.exists())
        self.assertEqual(fee.payer_id, mum.partner_id)
        self.assertNotIn("Dad", fee.name)
        fee._create_invoices()
        # When the last one leaves, nobody stays in the fee
        fee.invoice_id.unlink()
        self._leave(mum, cancel_fees=False)
        mum.with_user(self.club_manager).action_delete_personal_data()
        self.assertFalse(fee.payer_id)

    def test_delete_personal_data_keeps_invoiced_contacts(self):
        member = self._create_member("Invoiced Person")
        self._renew(member)
        partner = member.partner_id
        member.write({'left_date': TODAY, 'leave_reason': 'request'})
        action = member.action_delete_personal_data()
        self.assertTrue(partner.exists())
        self.assertIn("Invoiced Person", action['params']['message'])
        self.assertFalse(member.partner_id)

    def test_cron_deletes_old_data_only_if_asked(self):
        member = self._create_member(join_date=date(2020, 1, 1), left_date=date(2025, 1, 1))
        recent = self._create_member("Recent Person", left_date=TODAY)
        self.Member._cron_delete_old_data()
        self.assertFalse(member.is_anonymized)
        self.company.myndaris_club_retention_months = 12
        self.Member._cron_delete_old_data()
        self.assertTrue(member.is_anonymized)
        self.assertFalse(recent.is_anonymized)

    def test_members_with_invoices_are_not_deleted(self):
        member = self._create_member()
        self._renew(member)
        with self.assertRaises(UserError):
            member.unlink()
        other = self._create_member("Other Test")
        fee = self._renew(other, mode='fee')
        other.unlink()
        self.assertFalse(fee.exists())

    def test_roles(self):
        member = self._create_member().with_user(self.club_user)
        member.write({'notes': "Checked"})
        member.phone = "+34 600 000 000"
        with self.assertRaises(AccessError):
            member.unlink()
        with self.assertRaises(AccessError):
            member.type_id.fee = 1
        with self.assertRaises(AccessError):
            member.card_token  # noqa: B018
        fee = self._renew(member, user=self.club_user, mode='fee')
        with self.assertRaises(AccessError):
            fee.with_user(self.club_user).amount = 1
        with self.assertRaises(AccessError):
            self._renew(self._create_member("Other Test"), user=self.club_user, mode='invoice')

    def test_other_companies(self):
        other = self.env['res.company'].create({'name': "Other Club"})
        other_type = self.Type.with_company(other).create({'name': "Other", 'fee': 1, 'company_id': other.id})
        member = self.Member.with_company(other).create({
            'name': "Other Member", 'type_id': other_type.id, 'company_id': other.id})
        self.assertFalse(self.Member.with_user(self.club_manager).search([('id', '=', member.id)]))
        with self.assertRaises(AccessError):
            member.with_user(self.club_manager).read(['name'])

    def test_evolution(self):
        member = self._create_member(join_date=date(2026, 5, 1), left_date=date(2026, 9, 1))
        self.env.flush_all()
        rows = self.env['myndaris.club.evolution'].search([('member_id', '=', member.id)], order='date')
        self.assertEqual(rows.mapped('balance'), [1, -1])
        self.assertEqual(rows.mapped('date'), [date(2026, 5, 1), date(2026, 9, 1)])
        # A graph shows the last of its measures: it has to be the number of members
        arch = etree.fromstring(self.env.ref('myndaris_club_members.view_club_evolution_graph').arch)
        self.assertEqual(arch.xpath("//field[@type='measure']/@name")[-1], 'balance')

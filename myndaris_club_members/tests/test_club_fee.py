from datetime import date

from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import TODAY, ClubCommon


@tagged('post_install', '-at_install')
@freeze_time(TODAY)
class TestClubFee(ClubCommon):

    def test_paid_invoice_brings_the_member_up_to_date(self):
        member = self._create_member()
        fee = self._renew(member)
        invoice = fee.invoice_id
        self.assertEqual((fee.state, member.state), ('open', 'pending'))
        self.assertEqual((invoice.state, invoice.move_type, invoice.partner_id), ('posted', 'out_invoice', member.partner_id))
        self.assertEqual(invoice.amount_untaxed, 70)
        self.assertEqual((invoice.invoice_date, invoice.invoice_date_due), (TODAY, date(2027, 4, 9)))
        self.assertIn("Alice Test", invoice.invoice_line_ids[0].name)
        self._pay(invoice)
        self.assertEqual((fee.state, member.state), ('paid', 'active'))

    def test_cancelled_deleted_and_reversed_invoices(self):
        member = self._create_member()
        fee = self._renew(member, mode='draft')
        self.assertEqual(fee.state, 'draft')
        with self.assertRaises(UserError):
            fee.unlink()
        fee.invoice_id.unlink()
        self.assertEqual(fee.state, 'to_invoice')
        fee.action_create_invoice()
        fee.invoice_id.button_cancel()
        self.assertEqual(fee.state, 'to_invoice')
        invoice = fee._create_invoices(post=True)
        self.assertEqual((fee.invoice_id, fee.state), (invoice, 'open'))
        invoice._reverse_moves([{'invoice_date': TODAY}], cancel=True)
        self.assertEqual((fee.state, member.state), ('cancel', 'renew'))

    def test_renewals_do_not_repeat(self):
        member = self._create_member()
        first = self._renew(member, mode='paid')
        self.assertFalse(member._get_next_fees(date(2027, 12, 31)))
        second = self._renew(member, until=date(2028, 1, 10), mode='fee')
        self.assertEqual((second.date_start, second.date_end), (date(2028, 1, 1), date(2028, 12, 31)))
        self.assertEqual(second.joining_amount, 0)
        self.assertEqual(second.date_due, date(2028, 1, 31))
        with self.assertRaises(ValidationError):
            second.date_start = first.date_end
        with self.assertRaises(UserError):
            self._renew(member, until=date(2028, 1, 10), mode='fee')

    def test_old_members_do_not_pay_the_past(self):
        member = self._create_member(join_date=date(2015, 6, 1))
        fee = self._renew(member, mode='fee')
        self.assertEqual((fee.date_start, fee.date_end, fee.joining_amount), (date(2027, 1, 1), date(2027, 12, 31), 0))
        self.adult.period_type = 'joining'
        other = self._create_member("Other Test", join_date=date(2015, 6, 1))
        fee = self._renew(other, mode='fee')
        self.assertEqual((fee.date_start, fee.date_end), (date(2026, 6, 1), date(2027, 5, 31)))

    def test_one_fee_per_family(self):
        group = self.env['myndaris.club.family'].create({'name': "Test Family"})
        parent = self._create_member("Mum Family", type_id=self.family.id, family_id=group.id)
        child = self._create_member("Leo Family", type_id=self.family.id, family_id=group.id)
        alone = self._create_member("Alone Family", type_id=self.family.id)
        group.payer_id = parent.partner_id
        fees = self._renew(parent | child | alone, mode='fee')
        self.assertEqual(len(fees), 2)
        shared = parent.fee_ids
        self.assertEqual((shared.member_ids, shared.payer_id, shared.total), (parent | child, parent.partner_id, 90))
        # A baby arrives: the fee of the family already covers them
        baby = self._create_member("Baby Family", type_id=self.family.id, family_id=group.id)
        self.assertEqual((baby.fee_ids, baby.state), (shared, 'pending'))
        shared.action_mark_paid()
        self.assertEqual((parent | child | baby).mapped('state'), ['active'] * 3)

    def test_one_invoice_per_payer(self):
        parent = self.env['res.partner'].create({'name': "Payer Test", 'email': 'payer@example.com'})
        children = self._create_member("Leo Test", type_id=self.youth.id, guardian_id=parent.id)
        children |= self._create_member("Mia Test", type_id=self.youth.id, guardian_id=parent.id)
        fees = self._renew(children, send_mail=True)
        self.assertEqual(len(fees), 2)
        self.assertEqual(len(fees.invoice_id), 1)
        self.assertEqual((fees.invoice_id.partner_id, fees.invoice_id.amount_untaxed), (parent, 48))
        mails = self.env['mail.mail'].search([('model', '=', 'myndaris.club.fee'), ('res_id', 'in', fees.ids)])
        self.assertEqual(len(mails), 1)
        self.assertEqual(mails.recipient_ids, parent)
        self.assertIn("Leo Test", mails.body_html)
        self.assertIn("Mia Test", mails.body_html)
        self.assertIn(fees.invoice_id.access_token, mails.body_html)

    def test_lines_can_be_removed_and_changed(self):
        members = self._create_member("Ana Test") | self._create_member("Bea Test")
        renewal = self.env['myndaris.club.renewal'].with_user(self.club_manager).create({
            'member_ids': [(6, 0, members.ids)], 'until': TODAY, 'mode': 'fee'})
        self.assertEqual((renewal.line_count, renewal.total), (2, 140))
        renewal.line_ids[1].unlink()
        renewal.line_ids.amount = 30
        renewal.action_confirm()
        self.assertEqual(members[0].fee_ids.total, 40)
        self.assertFalse(members[1].fee_ids)

    def test_age_warning(self):
        member = self._create_member(type_id=self.youth.id, birthdate=date(2000, 1, 1))
        renewal = self.env['myndaris.club.renewal'].create({'member_ids': [(6, 0, member.ids)], 'until': TODAY})
        self.assertIn("Alice Test", renewal.line_ids.warning)

    def test_reminders(self):
        fee = self._renew(self._create_member(), mode='fee')
        quiet = self._renew(self._create_member("Nomail Test", email=False), mode='fee')
        paid = self._renew(self._create_member("Paid Test"), mode='paid')
        sent = []
        for day in ('2027-04-10', '2027-04-16', '2027-04-17', '2027-04-23', '2027-04-24', '2027-05-10'):
            with freeze_time(day):
                self.Fee._cron_send_reminders()
                sent.append(fee.reminder_count)
        # The last day to pay is 9 April, and there are 7 days between two emails
        self.assertEqual(sent, [0, 1, 1, 2, 2, 3])
        with freeze_time('2027-07-01'):
            self.Fee._cron_send_reminders()
        self.assertEqual((fee.reminder_count, quiet.reminder_count, paid.reminder_count), (3, 0, 0))

    def test_reminders_by_hand(self):
        fee = self._renew(self._create_member(), mode='fee')
        action = fee.with_user(self.club_user).action_send_reminder()
        self.assertEqual(action['params']['type'], 'success')
        self.assertEqual(fee.reminder_count, 1)
        fee.action_mark_paid()
        action = fee.action_send_reminder()
        self.assertEqual(action['params']['type'], 'warning')

    def test_no_reminders_for_the_deceased(self):
        member, stopped, other = (self._create_member(f"{name} Test") for name in ("Ana", "Bea", "Eva"))
        self._renew(member | stopped | other)
        self._leave(member, leave_reason='deceased')
        self._leave(stopped, leave_reason='moved', stop_reminders=True)
        self._leave(other, leave_reason='moved')
        # Marked by hand, without the wizard
        self.assertTrue(member.fee_ids.no_reminders)
        member.fee_ids.no_reminders = False
        with freeze_time('2027-05-10'):
            self.Fee._cron_send_reminders()
        self.assertEqual([m.fee_ids.reminder_count for m in (member, stopped, other)], [0, 0, 1])

    def test_treasurer_without_the_manager_role(self):
        fee = self._renew(self._create_member(), user=self.club_treasurer)
        self.assertEqual((fee.state, fee.invoice_id.state), ('open', 'posted'))
        fee = self._renew(self._create_member("Other Test"), user=self.club_treasurer, mode='fee')
        fee.with_user(self.club_treasurer).action_create_invoice()
        self.assertEqual(fee.state, 'draft')

    def test_private_link_of_other_invoices(self):
        """The users without access to Invoicing cannot link a fee to an invoice to receive its private address."""
        invoice = self._renew(self._create_member()).invoice_id
        values = {
            'member_ids': [(6, 0, self._create_member("Other Test").ids)], 'type_id': self.adult.id,
            'date_start': TODAY, 'date_due': TODAY}
        Fee = self.Fee.with_user(self.club_user)
        with self.assertRaises(AccessError):
            Fee.create({**values, 'invoice_id': invoice.id})
        with self.assertRaises(AccessError):
            Fee.with_context(default_invoice_id=invoice.id).create(values)
        self.assertFalse(Fee.create(values).invoice_id)

    def test_due_date_of_the_invoice(self):
        fee = self._renew(self._create_member())
        fee.invoice_id.invoice_date_due = date(2027, 5, 20)
        self.assertEqual(fee.date_due, date(2027, 5, 20))
        self.assertEqual(fee.member_ids.valid_until, date(2027, 5, 20))

    def test_taxes(self):
        self._add_tax()
        member = self._create_member()
        renewal = self.env['myndaris.club.renewal'].with_user(self.club_user).create({
            'member_ids': [(6, 0, member.ids)], 'until': TODAY, 'mode': 'fee'})
        self.assertTrue(renewal.has_taxes)
        self.assertAlmostEqual(renewal.total, 84.7)
        renewal.action_confirm()
        fee = member.fee_ids
        self.assertAlmostEqual(fee.with_user(self.club_user).total_included, 84.7)
        self.assertIn("84.70", fee._get_mail_total())
        self.assertAlmostEqual(fee._create_invoices(post=True).amount_total, 84.7)

    def test_email_the_fee(self):
        fee = self._renew(self._create_member(), mode='fee')
        action = fee.with_user(self.club_user).action_send_fee()
        self.assertEqual(action['params']['type'], 'success')
        mail = self.env['mail.mail'].search([('model', '=', 'myndaris.club.fee'), ('res_id', '=', fee.id)])
        self.assertIn("This is the membership fee", mail.body_html)
        self.assertEqual(fee.reminder_count, 0)

    def test_renewals_of_other_users_and_companies(self):
        member = self._create_member()
        action = member.with_user(self.club_user).action_charge()
        self.assertEqual(action['context']['default_company_id'], self.company.id)
        renewal = self.env['myndaris.club.renewal'].with_user(self.club_manager).create({
            'member_ids': [(6, 0, member.ids)], 'until': TODAY})
        for record in (renewal, renewal.line_ids):
            with self.assertRaises(AccessError):
                record.with_user(self.club_user).check_access('read')
        other = self.env['res.company'].create({'name': "Other Club"})
        other_type = self.Type.with_company(other).create({'name': "Other", 'fee': 1, 'company_id': other.id})
        members = member | self.Member.with_company(other).create({
            'name': "Other Member", 'type_id': other_type.id, 'company_id': other.id})
        with self.assertRaises(UserError):
            members.action_charge()

    def test_overdue_search(self):
        fee = self._renew(self._create_member(), mode='fee')
        self.assertNotIn(fee, self.Fee.search([('is_overdue', '=', True)]))
        with freeze_time('2027-04-10'):
            self.env.invalidate_all()
            self.assertTrue(fee.is_overdue)
            self.assertIn(fee, self.Fee.search([('is_overdue', '=', True)]))
            self.assertNotIn(fee, self.Fee.search([('is_overdue', '=', False)]))

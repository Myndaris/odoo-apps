from datetime import date

from odoo.tests import TransactionCase, new_test_user

TODAY = date(2027, 3, 10)


class ClubCommon(TransactionCase):
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.partner_id.tz = 'UTC'
        cls.company.write({
            'myndaris_club_welcome_mail': True,
            'myndaris_club_approval_fee': 'mail',
            'myndaris_club_reminders': True,
            'myndaris_club_reminder_days': 7,
            'myndaris_club_application_days': 30,
            'myndaris_club_retention_months': 0,
        })
        if not cls.env['account.journal'].search(
                [('type', '=', 'sale'), ('company_id', '=', cls.company.id)], limit=1):
            cls.env['account.chart.template'].try_loading('generic_coa', cls.company, install_demo=False)
        company = {'company_id': cls.company.id, 'company_ids': [(6, 0, cls.company.ids)]}
        cls.club_user = new_test_user(
            cls.env, login='club_user', groups='myndaris_club_members.group_club_user', **company)
        cls.club_manager = new_test_user(
            cls.env, login='club_manager', groups='myndaris_club_members.group_club_manager', **company)
        cls.club_treasurer = new_test_user(
            cls.env, login='club_treasurer',
            groups='myndaris_club_members.group_club_user,account.group_account_invoice', **company)
        cls.Type = cls.env['myndaris.club.type']
        cls.Member = cls.env['myndaris.club.member']
        cls.Fee = cls.env['myndaris.club.fee']
        cls.adult = cls.Type.create({
            'name': "Test Adult", 'fee': 60, 'joining_fee': 10, 'payment_days': 30, 'age_from': 18})
        cls.youth = cls.Type.create({'name': "Test Youth", 'fee': 24, 'age_to': 17, 'payment_days': 30})
        cls.family = cls.Type.create({'name': "Test Family", 'fee': 90, 'is_family': True, 'payment_days': 30})

    @classmethod
    def _create_member(cls, name="Alice Test", **values):
        email = values.pop('email', f"{name.split()[0].lower()}@example.com")
        return cls.Member.create({
            'name': name, 'email': email, 'type_id': cls.adult.id, 'join_date': date(2027, 3, 1), **values})

    def _renew(self, members, until=TODAY, user=None, **values):
        """Run the renewals and return the fees that they create."""
        Renewal = self.env['myndaris.club.renewal'].with_user(user or self.club_manager)
        action = Renewal.create({'member_ids': [(6, 0, members.ids)], 'until': until, **values}).action_confirm()
        return self.Fee.search(action['domain'])

    def _leave(self, members, user=None, **values):
        self.env['myndaris.club.leave'].with_user(user or self.club_user).create({
            'member_ids': [(6, 0, members.ids)], 'left_date': TODAY, **values}).action_confirm()

    def _add_tax(self):
        """Put a tax of 21 % on the fees of the adults."""
        self.adult.product_id = self.adult.product_id.copy({'taxes_id': [(6, 0, self.env['account.tax'].create({
            'name': "Test 21%", 'amount': 21, 'type_tax_use': 'sale', 'company_id': self.company.id,
            'price_include_override': 'tax_excluded'}).ids)]})

    def _pay(self, invoice):
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({})._create_payments()

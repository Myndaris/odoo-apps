from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from odoo.addons.myndaris_dispatch_timer.tests.common import DispatchCommon


@tagged('post_install', '-at_install')
class TestDispatchAccess(DispatchCommon):

    def test_who_can_change_the_timetable(self):
        designer = new_test_user(
            self.env, 'dispatch_designer', 'base.group_user,website.group_website_designer')
        salesman = new_test_user(
            self.env, 'dispatch_salesman', 'base.group_user,sales_team.group_sale_salesman')
        self.timetable.with_user(designer).preparation_days = 2
        with self.assertRaises(AccessError):
            self.timetable.with_user(salesman).preparation_days = 3
        with self.assertRaises(AccessError):
            self.timetable.day_ids.with_user(salesman).check_access('read')

    def test_designer_without_sales_rights(self):
        """The preview and the import of the holidays read data of other applications."""
        designer = new_test_user(
            self.env, 'dispatch_designer', 'base.group_user,website.group_website_designer')
        timetable = self.timetable.with_user(designer)
        timetable.action_import_holidays()
        preview = self.env['myndaris.dispatch.preview'].with_user(designer).create({
            'timetable_id': timetable.id, 'day': '2027-01-04', 'hour': 10})
        self.assertIn("it ships today", preview.message)

    def test_companies_are_separated(self):
        other_company = self.env['res.company'].create({'name': "Other company"})
        timetable = self.env['myndaris.dispatch.timetable'].create({'company_id': other_company.id})
        designer = new_test_user(
            self.env, 'dispatch_designer', 'base.group_user,website.group_website_designer',
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)])
        with self.assertRaises(AccessError):
            timetable.with_user(designer).check_access('read')
        with self.assertRaises(AccessError):
            timetable.day_ids.with_user(designer).check_access('read')

    def test_visitors_only_get_the_message(self):
        public_user = self.website.user_id
        with self.assertRaises(AccessError):
            self.timetable.with_user(public_user).check_access('read')
        self._set_always_before_cutoff()
        website = self.website.with_user(public_user)
        self.assertIn(
            "it ships today", self.template.with_user(public_user)._myndaris_dt_render(website))

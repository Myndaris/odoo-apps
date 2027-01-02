from datetime import datetime, timedelta

from odoo import fields
from odoo.fields import Command

from odoo.addons.website_sale.tests.common import WebsiteSaleCommon


class DispatchCommon(WebsiteSaleCommon):
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The requests of the tests must reach this website, even if there are others.
        cls.website.sequence = -1
        cls.company = cls.website.company_id
        cls.env['myndaris.dispatch.timetable'].search([]).unlink()
        cls.timetable = cls.env['myndaris.dispatch.timetable'].create({
            'company_id': cls.company.id,
            'website_id': cls.website.id,
            'published': True,
            'tz': 'Europe/Madrid',
        })
        cls.spain = cls.env.ref('base.es')
        cls.portugal = cls.env.ref('base.pt')
        cls.company.country_id = cls.spain
        cls.template = cls.env['product.template'].create({
            'name': "Blue mug",
            'type': 'consu',
            'list_price': 10,
            'website_published': True,
        })

    @classmethod
    def _add_holiday(cls, date_from, date_to=None, name="Holiday", **values):
        cls.timetable.holiday_ids = [Command.create({
            'name': name, 'date_from': date_from, 'date_to': date_to or date_from, **values,
        })]

    @classmethod
    def _set_always_before_cutoff(cls):
        """For the tests that do not stop the clock: every moment is before the cut-off."""
        cls.timetable.day_ids.write({'dispatch': True, 'delivery': True, 'cutoff': 24})

    def _create_combo(self, *groups):
        """Create a combo in which the customer chooses one product of each group."""
        return self.env['product.template'].create({
            'name': "Combo",
            'type': 'combo',
            'website_published': True,
            'combo_ids': [Command.create({
                'name': "Group",
                'combo_item_ids': [
                    Command.create({'product_id': template.product_variant_id.id}) for template in group],
            }) for group in groups],
        })

    def _get_estimate(self, local_time, **options):
        """Estimate of an order placed at a time of the warehouse."""
        moment = datetime.strptime(local_time, '%Y-%m-%d %H:%M')
        return self.timetable._get_estimate(
            now=self.timetable._from_local(moment.date(), moment.hour + moment.minute / 60), **options)

    def _get_dates(self, local_time, **options):
        """The dates of the dispatch and of the arrival, as texts."""
        estimate = self._get_estimate(local_time, **options)
        return tuple(
            fields.Date.to_string(estimate[key]) for key in ('dispatch', 'arrival_from', 'arrival_to'))

    def _get_text(self, status, local_time, **options):
        moment = datetime.strptime(local_time, '%Y-%m-%d %H:%M')
        html = self.timetable._render_status(
            status, now=self.timetable._from_local(moment.date(), 0) + timedelta(
                hours=moment.hour, minutes=moment.minute), **options)
        return self._to_text(html)

    def _to_text(self, markup):
        from lxml import html
        if not markup:
            return ''
        return ' '.join(html.fromstring(str(markup)).text_content().split())

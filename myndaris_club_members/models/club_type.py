from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError

MEMBER_STATES = ('trial', 'active', 'pending', 'unpaid', 'renew')


class ClubType(models.Model):
    _name = 'myndaris.club.type'
    _description = "Membership Type"
    _order = 'sequence, id'
    _check_company_auto = True

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        comodel_name='res.company', required=True, index=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    description = fields.Text(
        translate=True, help="Shown on the join page: who it is for and what the member gets.")
    color = fields.Char(default='#0E7C6F', help="Color of the membership cards of this type.")
    is_public = fields.Boolean(
        string="On the Join Page", default=True, help="Visitors can ask for this type on the website.")

    fee = fields.Monetary(help="Price of each period. With 0, the members of this type do not pay.")
    joining_fee = fields.Monetary(help="Charged only once, with the first fee. With 0, there is none.")
    product_id = fields.Many2one(
        comodel_name='product.product', string="Product for the Invoice", required=True, check_company=True,
        ondelete='restrict', domain=[('type', '=', 'service')],
        default=lambda self: self.env.ref('myndaris_club_members.product_membership_fee', raise_if_not_found=False),
        help="The invoices use the taxes and the income account of this product, never its price.")
    period_type = fields.Selection(
        selection=[
            ('calendar', "Fixed dates, the same for everybody"),
            ('joining', "From the day each member joins"),
            ('unlimited', "Only one fee, for life"),
        ],
        string="Fee Period", required=True, default='calendar')
    period_months = fields.Selection(
        selection=[('1', "Month"), ('3', "Quarter"), ('6', "Half year"), ('12', "Year")],
        string="One Fee Every", required=True, default='12')
    start_month = fields.Selection(
        selection=[
            ('1', "January"), ('2', "February"), ('3', "March"), ('4', "April"), ('5', "May"), ('6', "June"),
            ('7', "July"), ('8', "August"), ('9', "September"), ('10', "October"), ('11', "November"),
            ('12', "December"),
        ],
        string="The Year Starts in", required=True, default='1',
        help="January for calendar years, September for a school year, July for a sports season...")
    prorate = fields.Boolean(
        string="Charge Only the Remaining Months",
        help="Those who join when the period has already started pay the months that are left, counting the current one.")
    trial_days = fields.Integer(
        string="Free Trial (Days)", help="The first fee starts when the trial ends. With 0, there is no trial.")
    payment_days = fields.Integer(
        string="Days to Pay", default=30,
        help="They count from the start of the period, or from the day of the invoice if it is later. Meanwhile, "
             "the membership is valid.")
    is_family = fields.Boolean(
        string="One Fee per Family", help="The members of the same family with this type share one fee.")
    age_from = fields.Integer(string="From Age")
    age_to = fields.Integer(string="To Age", help="With 0, there is no limit.")

    member_ids = fields.One2many(comodel_name='myndaris.club.member', inverse_name='type_id')
    member_count = fields.Integer(string="Members", compute='_compute_member_count')
    active_count = fields.Integer(string="Up to Date", compute='_compute_member_count')
    pending_count = fields.Integer(string="Payment Pending", compute='_compute_member_count')
    unpaid_count = fields.Integer(string="Unpaid", compute='_compute_member_count')
    renew_count = fields.Integer(string="No Current Fee", compute='_compute_member_count')
    application_count = fields.Integer(string="New Applications", compute='_compute_application_count')
    period_text = fields.Char(string="Period", compute='_compute_period_text')

    @api.constrains('fee', 'joining_fee', 'trial_days', 'payment_days', 'age_from', 'age_to')
    def _check_numbers(self):
        for club_type in self:
            if min(club_type.fee, club_type.joining_fee, club_type.trial_days, club_type.payment_days,
                   club_type.age_from, club_type.age_to) < 0:
                raise ValidationError(self.env._("The fees, the days and the ages cannot be negative."))
            if club_type.age_to and club_type.age_to < club_type.age_from:
                raise ValidationError(self.env._("The last age must be higher than the first one."))

    @api.depends('member_ids.state')
    def _compute_member_count(self):
        groups = self.env['myndaris.club.member']._read_group(
            [('type_id', 'in', self.ids), ('state', 'in', MEMBER_STATES)], ['type_id', 'state'], ['__count'])
        counts = {(club_type.id, state): count for club_type, state, count in groups}
        for club_type in self:
            by_state = {state: counts.get((club_type.id, state), 0) for state in MEMBER_STATES}
            club_type.member_count = sum(by_state.values())
            club_type.active_count = by_state['active'] + by_state['trial']
            club_type.pending_count = by_state['pending']
            club_type.unpaid_count = by_state['unpaid']
            club_type.renew_count = by_state['renew']

    def _compute_application_count(self):
        counts = dict(self.env['myndaris.club.application']._read_group(
            [('type_id', 'in', self.ids), ('state', '=', 'new')], ['type_id'], ['__count']))
        for club_type in self:
            club_type.application_count = counts.get(club_type, 0)

    @api.depends('period_type', 'period_months')
    @api.depends_context('lang')
    def _compute_period_text(self):
        texts = {
            '1': self.env._("per month"),
            '3': self.env._("per quarter"),
            '6': self.env._("every six months"),
            '12': self.env._("per year"),
        }
        for club_type in self:
            club_type.period_text = (
                self.env._("one single payment") if club_type.period_type == 'unlimited'
                else texts.get(club_type.period_months))

    # === PERIODS === #

    def _get_period(self, first_day, day):
        """Return the period of this type that contains a day.

        :param date first_day: first day of the member that has to be paid
        :param date day: any day of the period
        :return: first and last day of the period; the last one is False if it never ends
        :rtype: tuple(date, date | bool)
        """
        self.ensure_one()
        if self.period_type == 'unlimited':
            return first_day, False
        months = int(self.period_months)
        origin = first_day if self.period_type == 'joining' else date(day.year - 1, int(self.start_month), 1)
        number = ((day.year - origin.year) * 12 + day.month - origin.month) // months
        if origin + relativedelta(months=number * months) > day:
            number -= 1
        # Always from the origin, so that a member who joined on the 31st keeps that day
        return (
            origin + relativedelta(months=number * months),
            origin + relativedelta(months=(number + 1) * months) - timedelta(days=1),
        )

    def _get_period_fee(self, first_day, start, end):
        """The price of a period for a member who is charged from first_day."""
        self.ensure_one()
        if not self.prorate or self.period_type != 'calendar' or first_day <= start:
            return self.fee
        months = (end.year - first_day.year) * 12 + end.month - first_day.month + 1
        return self.currency_id.round(self.fee * months / int(self.period_months))

    def _get_total_with_taxes(self, *amounts):
        """What the member really pays: the invoice adds the taxes of the product to each amount."""
        # sudo: visitors and the users of the club cannot see the accounts. Only the taxes are used.
        product = self.sudo().product_id.with_company(self.company_id)
        taxes = product.taxes_id._filter_taxes_by_company(self.company_id)
        if product and not taxes:
            # The same order as in the lines of the invoices
            taxes = product._get_product_accounts()['income'].tax_ids.filtered(
                lambda tax: tax.type_tax_use == 'sale')._filter_taxes_by_company(self.company_id)
        if not taxes:
            return sum(amounts)
        return sum(
            taxes.compute_all(amount, currency=self.currency_id, product=product)['total_included']
            for amount in amounts)

    def _is_age_valid(self, age):
        self.ensure_one()
        return self.age_from <= age and (not self.age_to or age <= self.age_to)

    # === CARDS === #

    def _get_card_colors(self):
        """Return the background of the card and a text color that can be read on it (4.5:1).

        :rtype: tuple(str, str)
        """
        self.ensure_one()
        color = (self.color or '').strip()
        try:
            channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)] if len(color) == 7 else None
        except ValueError:
            channels = None
        if not color.startswith('#') or not channels:
            return '#0E7C6F', '#FFFFFF'
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        luminance = 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
        # The contrast with white is higher than the contrast with black below this luminance
        return color, '#FFFFFF' if 1.05 / (luminance + 0.05) >= 4.5 else '#000000'

    # === BUTTONS === #

    def action_open_applications(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_club_members.action_club_application')
        action['domain'] = [('type_id', '=', self.id)]
        return action

    def action_open_members(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_club_members.action_club_member')
        action.update({
            'display_name': self.name,
            'domain': [('type_id', '=', self.id)],
            'context': {
                'default_type_id': self.id,
                **({f"search_default_{self.env.context['club_state']}": 1} if self.env.context.get('club_state') else {
                    'search_default_current': 1}),
            },
        })
        return action

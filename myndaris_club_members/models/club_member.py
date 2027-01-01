import base64
import secrets
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import NO_ACCESS

ADULT_AGE = 18
LEAVE_REASONS = [
    ('request', "At their request"),
    ('unpaid', "Unpaid fees"),
    ('moved', "Moved away"),
    ('rules', "Decision of the club"),
    ('deceased', "Deceased"),
    ('other', "Other"),
]


class ClubMember(models.Model):
    _name = 'myndaris.club.member'
    _description = "Club Membership"  # The emails say "Your Club Membership"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'number, id'
    _rec_names_search = ['name', 'number', 'partner_id.email']
    _check_company_auto = True

    # Empty only once the personal data has been deleted
    partner_id = fields.Many2one(
        comodel_name='res.partner', string="Contact", index=True, copy=False, ondelete='restrict',
        check_company=True, tracking=True)
    name = fields.Char(compute='_compute_name', inverse='_inverse_name', store=True, readonly=False)
    email = fields.Char(related='partner_id.email', readonly=False)
    phone = fields.Char(related='partner_id.phone', readonly=False)
    image_1920 = fields.Image(related='partner_id.image_1920', readonly=False)
    avatar_128 = fields.Image(related='partner_id.avatar_128')
    number = fields.Char(string="Member No.", copy=False, index='btree_not_null', tracking=True)
    company_id = fields.Many2one(
        comodel_name='res.company', required=True, index=True, default=lambda self: self.env.company)
    type_id = fields.Many2one(
        comodel_name='myndaris.club.type', string="Membership Type", required=True, index=True,
        check_company=True, ondelete='restrict', tracking=True)
    type_color = fields.Char(related='type_id.color', string="Type Color")
    family_id = fields.Many2one(
        comodel_name='myndaris.club.family', string="Family or Group", index='btree_not_null',
        check_company=True, ondelete='set null', tracking=True)
    payer_id = fields.Many2one(
        comodel_name='res.partner', string="Fees Invoiced to", compute='_compute_payer_id', store=True,
        readonly=False, precompute=True, check_company=True, index='btree_not_null',
        help="By default, the contact of the family, the guardian or the member.")
    birthdate = fields.Date(string="Date of Birth")
    age = fields.Integer(compute='_compute_age')
    is_minor = fields.Boolean(string="Under 18", compute='_compute_age')
    guardian_id = fields.Many2one(
        comodel_name='res.partner', string="Parent or Guardian", check_company=True, index='btree_not_null',
        tracking=True)
    guardian_phone = fields.Char(related='guardian_id.phone', string="Guardian's Phone", readonly=False)
    guardian_email = fields.Char(related='guardian_id.email', string="Guardian's Email", readonly=False)

    join_date = fields.Date(
        string="Joined on", required=True, index=True, tracking=True,
        default=lambda self: self.env.company._get_myndaris_club_today())
    # Only for those who left and came back: the card says since when, and the reports keep the first years
    first_join_date = fields.Date(string="First Joined on", readonly=True, copy=False)
    previous_left_date = fields.Date(string="Left before on", readonly=True, copy=False)
    trial_end = fields.Date(
        string="Trial Ends on", compute='_compute_trial_end', store=True, readonly=False, precompute=True)
    left_date = fields.Date(string="Left on", copy=False, index=True, tracking=True)
    leave_reason = fields.Selection(
        selection=LEAVE_REASONS, string="Reason for Leaving", copy=False, tracking=True)
    consent_date = fields.Datetime(string="Rules Accepted on", readonly=True, copy=False)
    notes = fields.Text(string="Internal Notes")
    is_anonymized = fields.Boolean(string="Personal Data Deleted", readonly=True, copy=False)

    fee_ids = fields.Many2many(
        comodel_name='myndaris.club.fee', relation='myndaris_club_fee_member_rel', column1='member_id',
        column2='fee_id', string="Fees", copy=False)
    fee_count = fields.Integer(string="Number of Fees", compute='_compute_fee_count')
    state = fields.Selection(
        selection=[
            ('trial', "Free Trial"),
            ('active', "Up to Date"),
            ('pending', "Payment Pending"),
            ('unpaid', "Unpaid"),
            ('renew', "No Current Fee"),
            ('left', "Left"),
        ],
        string="Status", compute='_compute_state', store=True, index=True, tracking=True)
    valid_until = fields.Date(
        compute='_compute_state', store=True,
        help="Last day on which the card is valid. Empty if it is not valid or if the membership has no end.")

    # Secret texts of the addresses of the card and of its QR code. The second one only says if it is valid.
    card_token = fields.Char(copy=False, index=True, groups=NO_ACCESS)
    check_token = fields.Char(copy=False, index=True, groups=NO_ACCESS)
    card_url = fields.Char(string="Card on the Phone", compute='_compute_card_url')

    _sql_constraints = [
        ('partner_unique', 'UNIQUE(company_id, partner_id)',
         "This contact is already a member. Look for them also among the former members."),
        ('number_unique', 'UNIQUE(company_id, number)', "Another member already has this number."),
    ]

    # === COMPUTES AND CHECKS === #

    @api.depends('partner_id.name')
    def _compute_name(self):
        for member in self:
            member.name = member.partner_id.name or (self.env._("Former member") if member.is_anonymized else False)

    def _inverse_name(self):
        for member in self:
            if member.partner_id and member.name and member.name != member.partner_id.name:
                member.partner_id.name = member.name

    @api.depends('partner_id', 'family_id.payer_id', 'guardian_id')
    def _compute_payer_id(self):
        for member in self:
            member.payer_id = member.family_id.payer_id or member.guardian_id or member.partner_id

    @api.depends('birthdate')
    def _compute_age(self):
        for member in self:
            today = (member.company_id or self.env.company)._get_myndaris_club_today()
            member.age = self._get_age(member.birthdate, today) if member.birthdate else 0
            member.is_minor = bool(member.birthdate) and member.age < ADULT_AGE

    @api.model
    def _get_age(self, birthdate, day):
        return max(relativedelta(day, birthdate).years, 0)

    @api.depends('type_id', 'join_date')
    def _compute_trial_end(self):
        for member in self:
            days = member.type_id.trial_days
            member.trial_end = member.join_date + timedelta(days=days - 1) if days and member.join_date else False

    @api.depends('fee_ids')
    def _compute_fee_count(self):
        for member in self:
            member.fee_count = len(member.fee_ids)

    @api.depends(
        'join_date', 'trial_end', 'left_date', 'type_id.payment_days', 'fee_ids.state', 'fee_ids.type_id',
        'fee_ids.date_start', 'fee_ids.date_end', 'fee_ids.date_due')
    def _compute_state(self):
        for member in self:
            today = (member.company_id or self.env.company)._get_myndaris_club_today()
            member.state, _is_valid, member.valid_until = member._get_status(today)

    def _get_status(self, today):
        """Return the situation of the member on a day.

        :return: the status, whether the card is valid that day, and until when (False if it never ends)
        :rtype: tuple(str, bool, date | bool)
        """
        self.ensure_one()
        if self.left_date and self.left_date <= today:
            return 'left', False, False
        if self.join_date and self.join_date > today:
            return 'renew', False, False
        state, is_valid, valid_until = self._get_fee_status(today)
        if is_valid and self.left_date:
            last_day = self.left_date - timedelta(days=1)
            valid_until = min(valid_until or last_day, last_day)
        return state, is_valid, valid_until

    def _get_fee_status(self, today):
        """The same values as _get_status, only from the trial and the fees."""
        fees = self.fee_ids.filtered(lambda fee: fee.state != 'cancel' and fee.date_start and fee.date_due)
        paid = fees.filtered(lambda fee: fee.state == 'paid')
        owed = fees - paid
        # A fee for life only counts while the member keeps its type
        covering = fees.filtered(lambda fee: fee.date_end or fee.type_id == self.type_id)
        current = covering.filtered(lambda f: f.date_start <= today and (not f.date_end or f.date_end >= today))
        if current & paid:
            ends = (covering & paid).mapped('date_end')
            return 'active', True, max(ends) if all(ends) else False
        if owed.filtered(lambda fee: fee.date_due < today):
            return 'unpaid', False, False
        if self.trial_end and self.trial_end >= today:
            return 'trial', True, self.trial_end
        if current:
            return 'pending', True, min(owed.mapped('date_due'))
        # The period has just ended. If it was paid, there are the same days as for any other payment while the
        # club renews; if it was not, the days that are left to pay it.
        last_days = [
            fee.date_end + timedelta(days=self.type_id.payment_days) for fee in paid
            if fee.date_end and fee.date_end < today]
        last_days += [fee.date_due for fee in owed if fee.date_start <= today]
        is_valid = bool(last_days) and max(last_days) >= today
        return 'renew', is_valid, max(last_days) if is_valid else False

    def _compute_card_url(self):
        for member in self:
            # sudo: the token is only used to write the address that the club sends to the member
            token = member.sudo().card_token
            member.card_url = f"{member.sudo().get_base_url()}/club-membership/card/{token}" if token else False

    @api.constrains('partner_id', 'is_anonymized')
    def _check_partner_id(self):
        for member in self:
            if not member.partner_id and not member.is_anonymized:
                raise ValidationError(self.env._("Choose or create the contact of the member."))

    @api.constrains('join_date', 'left_date', 'birthdate')
    def _check_dates(self):
        for member in self:
            if member.left_date and member.left_date < member.join_date:
                raise ValidationError(self.env._("A member cannot leave before joining."))
            if member.birthdate and member.birthdate > member.company_id._get_myndaris_club_today():
                raise ValidationError(self.env._("The date of birth cannot be in the future."))

    # === CRUD === #

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [dict(vals) for vals in vals_list]
        for vals in vals_list:
            if vals.get('name') and not vals.get('partner_id'):
                # Lets the club import its list of members without creating the contacts before
                vals['partner_id'] = self.env['res.partner'].create({'name': vals.pop('name')}).id
            if not vals.get('number'):
                vals['number'] = self._get_next_number(vals.get('company_id') or self.env.company.id)
        members = super().create(vals_list)
        members._set_card_tokens()
        members._join_family_fee()
        return members

    def write(self, vals):
        result = super().write(vals)
        if vals.get('type_id') or vals.get('family_id'):
            self._join_family_fee()
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_except_with_fees(self):
        for member in self:
            if member.fee_ids.filtered(lambda fee: fee.invoice_id or fee.state == 'paid'):
                raise UserError(self.env._(
                    "%s has fees, so their history has to stay. Use the button \"Leaves the club\" and, later, "
                    "\"Delete personal data\".", member.name))

    def unlink(self):
        fees = self.fee_ids
        result = super().unlink()
        fees.filtered(lambda fee: not fee.member_ids).unlink()
        return result

    @api.model
    def _get_next_number(self, company_id):
        sequence = self.env['ir.sequence'].with_company(company_id)
        while True:
            number = sequence.next_by_code('myndaris.club.member')
            # The club may have written some numbers by hand or imported them.
            # sudo: a number is taken even if the user cannot see the member
            if not number or not self.sudo().search_count(
                    [('company_id', '=', company_id), ('number', '=', number)], limit=1):
                return number

    def _set_card_tokens(self):
        for member in self:
            # sudo: nobody can read or write the secret texts by hand
            member.sudo().write({
                'card_token': secrets.token_urlsafe(24), 'check_token': secrets.token_urlsafe(16)})

    # === FEES === #

    def _join_family_fee(self):
        """Add the members to the running fee of their family, if it is shared."""
        for member in self:
            if not member.type_id.is_family or not member.family_id or member.state == 'left':
                continue
            today = member.company_id._get_myndaris_club_today()
            fees = member.family_id.member_ids.fee_ids.filtered(lambda fee, member=member, today=today: (
                fee.type_id == member.type_id and fee.state != 'cancel' and member not in fee.member_ids
                and (not fee.date_end or fee.date_end >= today)
            ))
            # sudo: the users of the club can add members, but not change the fees
            fees.sudo().write({'member_ids': [(4, member.id)]})

    def _get_next_fees(self, until):
        """Return the values of the next fee of each member, or of each family that shares it.

        :param date until: only the periods that start on this day or before
        :rtype: list(dict)
        """
        groups = {}
        for member in self:
            shared = member.type_id.is_family and member.family_id
            key = (member.type_id, member.family_id if shared else member)
            groups[key] = groups.get(key, self.browse()) | member
        values_list = []
        for (club_type, _key), members in groups.items():
            today = members[0].company_id._get_myndaris_club_today()
            fees = members.fee_ids.filtered(lambda fee: fee.state != 'cancel')
            if fees.filtered(lambda fee, club_type=club_type: not fee.date_end and fee.type_id == club_type):
                # Already covered for life
                continue
            ends = [end for end in fees.mapped('date_end') if end]
            first_day = min(m.trial_end + timedelta(days=1) if m.trial_end else m.join_date for m in members)
            next_day = max(first_day, max(ends) + timedelta(days=1)) if ends else first_day
            period_start, end = club_type._get_period(first_day, next_day)
            if club_type.period_type == 'joining' and period_start != next_day:
                period_start, end = club_type._get_period(next_day, next_day)
            if end and end < today:
                # Nobody is charged for the past: start with the current period
                period_start, end = club_type._get_period(first_day, today)
                next_day = period_start
            start = max(period_start, next_day)
            members = members.filtered(
                lambda m, day=max(start, today): not m.left_date or m.left_date > day)
            if start > until or not members:
                continue
            values_list.append({
                'member_ids': [(6, 0, members.ids)],
                'type_id': club_type.id,
                'company_id': members[0].company_id.id,
                'payer_id': members[0].payer_id.id,
                'date_start': start,
                'date_end': end,
                'date_due': max(start, today) + timedelta(days=club_type.payment_days),
                'amount': club_type._get_period_fee(start, period_start, end),
                # Not for the members who were already in the club when it started to use this application
                'joining_amount': club_type.joining_fee if not fees and first_day >= period_start else 0,
            })
        return values_list

    # === CARD === #

    def _get_mail_partner(self):
        """Who receives the emails about a member: the guardian if they are under 18."""
        self.ensure_one()
        candidates = [self.guardian_id, self.partner_id] if self.is_minor else [self.partner_id, self.guardian_id]
        for partner in (*candidates, self.payer_id):
            if partner.email:
                return partner
        return self.env['res.partner']

    def _get_qr_image(self, width=360):
        """The QR code of the card, as an image that can be written inside a page or a document."""
        self.ensure_one()
        # sudo: this secret text only opens the page that says if the card is valid
        member = self.sudo()
        url = f"{member.get_base_url()}/club-membership/check/{member.check_token}"
        # Not quiet: that option removes the white margin of the code, and many phones cannot read it without it
        image = self.env['ir.actions.report'].barcode('QR', url, width=width, height=width, quiet=False)
        return f"data:image/png;base64,{base64.b64encode(image).decode()}"

    def _get_card_values(self):
        """What the card shows today, on paper and on the phone."""
        self.ensure_one()
        state, is_valid, valid_until = self._get_status(self.company_id._get_myndaris_club_today())
        background, color = self.type_id._get_card_colors()
        return {
            'state': state, 'is_valid': is_valid, 'valid_until': valid_until, 'background': background,
            'color': color}

    def _get_first_year(self):
        self.ensure_one()
        return (self.first_join_date or self.join_date).year

    def _get_initials(self):
        self.ensure_one()
        return " ".join(f"{word[0].upper()}." for word in (self.name or '').split()[:3])

    def action_open_card(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': self.card_url, 'target': 'new'}

    def action_print_card(self):
        members = self.filtered(lambda member: member.state != 'left')
        if not members:
            raise UserError(self.env._("Former members have no card."))
        return self.env.ref('myndaris_club_members.action_report_club_card').report_action(members)

    def action_send_card(self):
        members = self.filtered(lambda member: member.state != 'left' and member._get_mail_partner())
        members._send_card()
        return self._notify_sent(len(members), len(self - members))

    def _send_card(self):
        # sudo: the users of the club can only send this template
        template = self.env.ref('myndaris_club_members.mail_template_card').sudo()
        for member in self:
            template.send_mail(member.id, email_layout_xmlid='mail.mail_notification_light')

    @api.model
    def _notify_sent(self, sent, skipped):
        message = self.env._("Emails on their way: %s.", sent)
        if skipped:
            message += " " + self.env._("Not sent, because there is no email address or nothing to send: %s.", skipped)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'message': message,
                'type': 'success' if sent else 'warning',
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def action_new_card(self):
        """Lost or shared card: the previous addresses and QR codes stop working."""
        members = self.filtered(lambda member: member.state != 'left')
        members._set_card_tokens()
        for member in members:
            member._message_log(body=self.env._("New card: the previous QR code and address no longer work."))

    # === BUTTONS === #

    def action_charge(self):
        """Open the renewals only with these members."""
        if len(self.company_id) > 1:
            raise UserError(self.env._("Choose only members of one company to charge their fees."))
        action = self._open_wizard('myndaris.club.renewal', self.env._("Charge the Fee"), size='extra-large')
        action['context']['default_company_id'] = self.company_id.id
        return action

    def action_leave(self):
        return self._open_wizard('myndaris.club.leave', self.env._("Leaves the Club"))

    def _open_wizard(self, model, name, size='medium'):
        return {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': model,
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_member_ids': self.ids, 'dialog_size': size},
        }

    def action_undo_leave(self):
        """It was a mistake, or they have changed their mind before the day: as if they had never left."""
        if any(member.is_anonymized for member in self):
            raise UserError(self.env._("The data of this member has been deleted. Create a new member."))
        self.write({'left_date': False, 'leave_reason': False})

    def action_rejoin(self):
        for member in self:
            if member.is_anonymized:
                raise UserError(self.env._("The data of this member has been deleted. Create a new member."))
            if member.state != 'left':
                raise UserError(self.env._("%s has not left the club yet.", member.name))
            member.write({
                'first_join_date': member.first_join_date or member.join_date,
                'previous_left_date': member.left_date,
                'left_date': False,
                'leave_reason': False,
                'join_date': member.company_id._get_myndaris_club_today(),
                # The free trial is only for new members
                'trial_end': False,
            })

    def action_open_fees(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_club_members.action_club_fee')
        action.update({'domain': [('member_ids', 'in', self.ids)], 'context': {'create': False}})
        return action

    def action_open_contact(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'res.partner',
            'view_mode': 'form',
            'res_id': self.partner_id.id,
        }

    # === PRIVACY === #

    def action_delete_personal_data(self):
        if not self.env.su and not self.env.user.has_group('myndaris_club_members.group_club_manager'):
            raise AccessError(self.env._("Only the managers of Club Members can delete personal data."))
        kept = self._delete_personal_data()
        message = self.env._(
            "The personal data has been deleted. The number, the type, the dates and the fees stay for the statistics.")
        if kept:
            message += " " + self.env._(
                "These contacts stay in Odoo because invoices, users or other documents use them: %s.",
                ", ".join(kept.mapped('name')))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'message': message,
                'type': 'success',
                'sticky': bool(kept),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def _delete_personal_data(self):
        """Leave the former members without any personal data.

        :return: the contacts that stay because something else uses them
        :rtype: res.partner
        """
        members = self.filtered(lambda member: not member.is_anonymized)
        if any(member.state != 'left' for member in members):
            raise UserError(self.env._("Only the data of the members who have already left can be deleted."))
        partners = members.partner_id | members.guardian_id
        families = members.family_id
        # sudo: the application is a copy of the same data
        self.env['myndaris.club.application'].sudo().search([('member_id', 'in', members.ids)]).unlink()
        members.write({
            'is_anonymized': True,
            'partner_id': False,
            'guardian_id': False,
            'payer_id': False,
            'family_id': False,
            'birthdate': False,
            'consent_date': False,
            'notes': False,
        })
        # The name is written in the fees: compute it again before deleting the messages about the change
        self.env.flush_all()
        self.env.cr.precommit.run()
        for member in members.sudo():
            # sudo: the secret texts, and the messages of other users
            member.write({'card_token': False, 'check_token': False})
            member.activity_ids.unlink()
            member.message_ids.unlink()
            member.message_follower_ids.unlink()
        # sudo: the files of the member, such as a signed authorization, whoever added them
        self.env['ir.attachment'].sudo().search([
            ('res_model', '=', self._name), ('res_id', 'in', members.ids)]).unlink()
        # sudo: the fees without an invoice keep the amount, but not who paid it
        for fee in members.fee_ids.filtered(lambda fee: not fee.invoice_id).sudo():
            others = fee.member_ids.filtered(lambda member: not member.is_anonymized)
            if not others:
                fee.payer_id = False
            elif fee.payer_id in partners:
                # The rest of the family is still in the club
                fee.payer_id = others[0].payer_id
        families.filtered(lambda family: not family.member_ids).sudo().unlink()
        kept = self.env['res.partner']
        for partner in partners:
            if partner._is_myndaris_club_contact_used():
                kept |= partner
            else:
                # sudo: the managers of the club cannot delete contacts, and nothing else uses this one
                partner.sudo().unlink()
        return kept

    # === SCHEDULED ACTIONS === #

    @api.model
    def _cron_update_states(self):
        """The status depends on the day: trials and periods end without anybody touching the record."""
        members = self.search([('is_anonymized', '=', False), ('state', '!=', 'left')])
        for name in ('state', 'valid_until'):
            self.env.add_to_compute(self._fields[name], members)
        members.flush_recordset(['state', 'valid_until'])

    @api.model
    def _cron_delete_old_data(self):
        for company in self.env['res.company'].search([]):
            today = company._get_myndaris_club_today()
            self.env['myndaris.club.application'].search([
                ('company_id', '=', company.id),
                ('state', '!=', 'new'),
                ('processed_date', '<', today - timedelta(days=company.myndaris_club_application_days)),
            ]).unlink()
            # The join page says that the applications without an answer are kept for one year at most
            self.env['myndaris.club.application'].search([
                ('company_id', '=', company.id),
                ('state', '=', 'new'),
                ('create_date', '<', fields.Datetime.now() - relativedelta(years=1)),
            ]).unlink()
            months = company.myndaris_club_retention_months
            if months:
                self.search([
                    ('company_id', '=', company.id),
                    ('is_anonymized', '=', False),
                    ('state', '=', 'left'),
                    ('left_date', '<', today - relativedelta(months=months)),
                ])._delete_personal_data()

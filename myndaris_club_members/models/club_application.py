from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import email_normalize

from .club_member import ADULT_AGE


class ClubApplication(models.Model):
    _name = 'myndaris.club.application'
    _description = "Membership Application"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'
    _check_company_auto = True

    name = fields.Char(required=True)
    email = fields.Char()
    phone = fields.Char()
    birthdate = fields.Date(string="Date of Birth")
    is_minor = fields.Boolean(string="Under 18", compute='_compute_is_minor')
    street = fields.Char()
    zip = fields.Char(string="ZIP")
    city = fields.Char()
    guardian_name = fields.Char(string="Parent or Guardian")
    guardian_email = fields.Char(string="Guardian's Email")
    guardian_phone = fields.Char(string="Guardian's Phone")
    message = fields.Text()
    consent_date = fields.Datetime(string="Rules Accepted on", readonly=True)
    lang = fields.Char(string="Language", readonly=True)
    website_id = fields.Many2one(comodel_name='website', readonly=True, ondelete='set null')
    company_id = fields.Many2one(
        comodel_name='res.company', required=True, index=True, default=lambda self: self.env.company)
    type_id = fields.Many2one(
        comodel_name='myndaris.club.type', string="Membership Type", required=True, check_company=True,
        ondelete='restrict')
    previous_id = fields.Many2one(
        comodel_name='myndaris.club.application', string="Same Family as", readonly=True, check_company=True,
        index='btree_not_null', ondelete='set null')
    next_ids = fields.One2many(comodel_name='myndaris.club.application', inverse_name='previous_id')

    state = fields.Selection(
        selection=[('new', "New"), ('approved', "Approved"), ('rejected', "Rejected")],
        string="Status", required=True, default='new', readonly=True, index=True, tracking=True)
    processed_date = fields.Date(readonly=True)
    partner_id = fields.Many2one(
        comodel_name='res.partner', string="Existing Contact", check_company=True, index='btree_not_null',
        help="If this person is already in your contacts, choose them. If it is empty, a new contact is created.")
    guardian_partner_id = fields.Many2one(
        comodel_name='res.partner', string="Existing Contact of the Guardian", check_company=True,
        index='btree_not_null',
        help="If the parent or guardian is already in your contacts, choose them. If it is empty, a new contact is "
             "created, unless they are already in the same family.")
    similar_partner_ids = fields.Many2many(comodel_name='res.partner', compute='_compute_similar_partner_ids')
    similar_guardian_ids = fields.Many2many(comodel_name='res.partner', compute='_compute_similar_partner_ids')
    member_id = fields.Many2one(
        comodel_name='myndaris.club.member', readonly=True, index='btree_not_null', ondelete='set null')

    @api.depends('birthdate')
    def _compute_is_minor(self):
        for application in self:
            today = (application.company_id or self.env.company)._get_myndaris_club_today()
            application.is_minor = bool(application.birthdate) and self.env['myndaris.club.member']._get_age(
                application.birthdate, today) < ADULT_AGE

    @api.depends('email', 'partner_id', 'guardian_name', 'guardian_email', 'guardian_partner_id', 'state')
    def _compute_similar_partner_ids(self):
        for application in self:
            is_new = application.state == 'new'
            application.similar_partner_ids = application._get_contacts_by_email(
                is_new and not application.partner_id and application.email)
            application.similar_guardian_ids = application._get_contacts_by_email(
                is_new and application.guardian_name and not application.guardian_partner_id
                and application.guardian_email)

    def _get_contacts_by_email(self, email):
        email = email_normalize(email or '')
        return self.env['res.partner'].search(
            [('email_normalized', '=', email)], limit=5) if email else self.env['res.partner']

    @api.constrains('type_id', 'company_id')
    def _check_type_id(self):
        for application in self:
            if application.type_id.company_id != application.company_id:
                raise ValidationError(self.env._("Choose a membership type of the same company."))

    # === APPROVAL === #

    def action_approve(self):
        """Create the members, with their first fee, and send them their cards."""
        applications = self.filtered(lambda application: application.state == 'new')
        if not applications:
            raise UserError(self.env._("These applications are already closed."))
        members = self.env['myndaris.club.member']
        # The first one of each family, before the others
        for application in applications.sorted('id'):
            member = members.create(application._get_member_values())
            application.write({
                'member_id': member.id,
                'state': 'approved',
                'processed_date': application.company_id._get_myndaris_club_today(),
            })
            application._set_family()
            members |= member
        applications.activity_ids.unlink()
        for company, group in members.grouped('company_id').items():
            # The fees that start with a trial are created later, with the renewals
            fees = self.env['myndaris.club.fee'].create(
                group._get_next_fees(company._get_myndaris_club_today())
            ).filtered(lambda fee: fee.state == 'to_invoice')
            if company.myndaris_club_welcome_mail:
                group.filtered(lambda member: member._get_mail_partner())._send_card()
            if fees and company.myndaris_club_approval_fee == 'invoice':
                # sudo: the settings of the club say that the approval creates the invoice, whoever approves
                fees.sudo()._create_invoices(post=True)
            if company.myndaris_club_approval_fee != 'write':
                fees._send_fee_mail('myndaris_club_members.mail_template_fee')
        if len(members) > 1:
            return self.env['ir.actions.act_window']._for_xml_id('myndaris_club_members.action_club_member')
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.club.member',
            'view_mode': 'form',
            'res_id': members.id,
        }

    def _get_member_values(self):
        self.ensure_one()
        Partner = self.env['res.partner']
        # Only the languages that are installed can be written in the contacts
        lang = self.lang if self.lang in dict(self.env['res.lang'].get_installed()) else False
        # A family is often sent in parts: the parent who joins may already be the guardian of a child, or the other
        # way round
        family = self._get_family_applications().member_id
        partner = self.partner_id
        if not partner and not self.is_minor:
            partner = self._find_contact(family.guardian_id - family.partner_id, self.name, self.email)
        partner = partner or Partner.create({
            'name': self.name,
            'email': self.email,
            'phone': self.phone,
            'street': self.street,
            'zip': self.zip,
            'city': self.city,
            **({'lang': lang} if lang else {}),
        })
        guardian = self.guardian_partner_id
        if self.guardian_name and not guardian:
            adults = family.filtered(lambda member: not member.is_minor)
            guardian = self._find_contact(
                family.guardian_id | adults.partner_id, self.guardian_name, self.guardian_email) or Partner.create({
                'name': self.guardian_name,
                'email': self.guardian_email,
                'phone': self.guardian_phone,
                'street': self.street,
                'zip': self.zip,
                'city': self.city,
                **({'lang': lang} if lang else {}),
            })
        return {
            'partner_id': partner.id,
            'company_id': self.company_id.id,
            'type_id': self.type_id.id,
            'birthdate': self.birthdate,
            'guardian_id': guardian.id,
            'consent_date': self.consent_date,
        }

    @api.model
    def _find_contact(self, contacts, name, email):
        """The one of these contacts who has the same name and the same email."""
        name, email = name.casefold(), email_normalize(email or '')
        return contacts.filtered(
            lambda contact: (contact.name or '').casefold() == name and contact.email_normalized == email)[:1]

    def _get_family_applications(self):
        self.ensure_one()
        first = self.previous_id or self
        return first | first.next_ids

    def _set_family(self):
        """Put the member in the same family as the other applications that were sent with this one."""
        self.ensure_one()
        members = self._get_family_applications().member_id.sorted('id')
        if len(members) < 2:
            return
        family = members.family_id[:1] or self.env['myndaris.club.family'].create({
            'name': self.env._("Family of %s", members[0].name),
            'company_id': self.company_id.id,
            'payer_id': members[0].payer_id.id,
        })
        members.filtered(lambda member: not member.family_id).family_id = family

    def action_reject(self):
        for application in self.filtered(lambda application: application.state == 'new'):
            application.write({
                'state': 'rejected',
                'processed_date': application.company_id._get_myndaris_club_today(),
            })
            application.activity_ids.unlink()

    def action_reopen(self):
        self.filtered(lambda application: application.state == 'rejected').write({
            'state': 'new', 'processed_date': False})

    def action_open_member(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.club.member',
            'view_mode': 'form',
            'res_id': self.member_id.id,
        }

    # === JOIN FORM === #

    @api.model
    def _submit_application(self, website, values, last=None):
        """Register the form of the website.

        :param website website: website of the form
        :param dict values: data already checked by the controller
        :param myndaris.club.application last: the last application of the same visitor. It is not repeated if
            they press the button twice. The ones of other visitors are never used: that would tell a stranger
            who has applied.
        :rtype: myndaris.club.application
        """
        if (last and last.state == 'new' and last.name.casefold() == values['name'].casefold()
                and last.birthdate == values['birthdate'] and last.type_id.id == values['type_id']):
            return last
        application = self.create({
            **values,
            'website_id': website.id,
            'company_id': website.company_id.id,
            'consent_date': fields.Datetime.now(),
        })
        # sudo: visitors cannot read the users of the club
        user = website.sudo().myndaris_club_user_id.exists()
        if user.active:
            application.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id, summary=self.env._("New membership application"))
        return application

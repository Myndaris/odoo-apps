from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import email_normalize

from odoo.addons.myndaris_data_update.models.data_update import WAITING_STATES, get_responsible_domain

# Up to here the emails are prepared while the user waits. The rest are left to the scheduled action.
SEND_NOW = 50
RECENT_DAYS = 90


class DataUpdateSend(models.TransientModel):
    _name = 'myndaris.data.update.send'
    _description = "Ask to Check the Data"

    company_id = fields.Many2one(
        'res.company', string="Company", required=True, readonly=True,
        default=lambda self: self.env.company)
    user_id = fields.Many2one(
        'res.users', string="Responsible", required=True,
        domain=lambda self: f"{get_responsible_domain(self)} + [('company_ids', 'in', company_id)]",
        default=lambda self: self.env.user,
        help="The emails go out in this person's name, and this person reviews the answers.")
    campaign_name = fields.Char(
        string="Campaign", default=lambda self: self._default_campaign_name(),
        help="Name to follow these contacts together.")
    line_ids = fields.One2many('myndaris.data.update.send.line', 'wizard_id', string="Contacts")
    line_count = fields.Integer(compute='_compute_counts')
    selected_count = fields.Integer(string="Emails to Send", compute='_compute_counts')
    left_count = fields.Integer(string="Left Out", compute='_compute_counts')
    valid_days = fields.Integer(related='company_id.myndaris_link_days')
    is_automatic = fields.Boolean(compute='_compute_is_automatic')

    @api.model
    def _default_campaign_name(self):
        return _("Data check %s", fields.Date.context_today(self).strftime('%m/%Y'))

    @api.depends('line_ids.selected')
    def _compute_counts(self):
        for wizard in self:
            wizard.line_count = len(wizard.line_ids)
            wizard.selected_count = len(wizard.line_ids.filtered('selected'))
            wizard.left_count = wizard.line_count - wizard.selected_count

    @api.depends('company_id')
    def _compute_is_automatic(self):
        for wizard in self:
            # sudo: the settings of the company are not secret.
            company_sudo = wizard.company_id.sudo()
            wizard.is_automatic = (
                company_sudo.myndaris_accept_phone or company_sudo.myndaris_accept_website)

    def _add_contacts(self, partners):
        """Create one line for each customer, although several of its people are chosen."""
        self.ensure_one()
        chosen = {}
        for partner in partners:
            people = chosen.setdefault(partner.commercial_partner_id, partner.browse())
            chosen[partner.commercial_partner_id] = people | partner
        lines = self.env['myndaris.data.update.send.line'].create([
            {
                'wizard_id': self.id,
                'partner_id': main.id,
                'recipient_id': self._get_recipient(main, people).id,
            }
            for main, people in chosen.items()
        ])
        lines._check()
        for line in lines:
            # With only one contact, the user has already decided: the notice is enough.
            line.selected = not line.is_blocked and (not line.note or len(lines) == 1)

    @api.model
    def _get_recipient(self, main, people):
        """Return who receives the email: the chosen people first, and then the company, the person
        for the invoices and the rest of its people."""
        others = main.child_ids.sorted(lambda child: child.type != 'invoice')
        for partner in (*(people - main), main, *others):
            if email_normalize(partner.email, strict=False):
                return partner
        return main

    def action_send(self):
        self.ensure_one()
        self.env['myndaris.data.update'].check_access('read')
        if not self.user_id.has_group('base.group_partner_manager'):
            raise UserError(_(
                "%s cannot review the answers, because this person does not have the permission to "
                "create contacts. Choose another person in charge.", self.user_id.name))
        lines = self.line_ids.filtered(lambda line: line.selected)
        lines._check()
        lines = lines.filtered(lambda line: not line.is_blocked)
        if not lines:
            raise UserError(_("Nobody is going to receive the email. Choose at least one contact."))
        # sudo: the users cannot create data checks in any other way, so that the link always goes
        # to the stored address of the contact.
        DataUpdate = self.env['myndaris.data.update'].sudo()
        campaign_sudo = self.env['myndaris.data.update.campaign'].sudo()
        if len(self.line_ids) > 1:
            campaign_sudo = campaign_sudo.create({
                'name': self.campaign_name or self._default_campaign_name(),
                'company_id': self.company_id.id,
                'user_id': self.user_id.id,
            })
        # A new link replaces the previous one.
        DataUpdate.search([
            ('partner_id', 'in', lines.partner_id.ids),
            ('company_id', '=', self.company_id.id),
        ]).action_cancel()
        expiry = fields.Date.today() + timedelta(days=self.company_id.myndaris_link_days)
        # Without the emails that Odoo sends to the responsible of each new record.
        updates = DataUpdate.with_context(
            mail_create_nolog=True, mail_auto_subscribe_no_notify=True,
        ).create([
            {
                'partner_id': line.partner_id.id,
                'recipient_id': line.recipient_id.id,
                'email': line.email,
                'lang': line.recipient_id.lang or line.partner_id.lang
                        or self.company_id.partner_id.lang or self.env.lang,
                'company_id': self.company_id.id,
                'user_id': self.user_id.id,
                'campaign_id': campaign_sudo.id,
                'access_token': DataUpdate._new_token(),
                'date_expiry': expiry,
            }
            for line in lines
        ]).with_env(DataUpdate.env)
        updates[:SEND_NOW]._send_mails()
        if len(updates) > SEND_NOW:
            self.env.ref('myndaris_data_update.ir_cron_data_update').sudo()._trigger()
        if campaign_sudo:
            action = self.env['ir.actions.act_window']._for_xml_id(
                'myndaris_data_update.action_data_update_campaign')
            return {
                **action, 'views': [(False, 'form')], 'view_mode': 'form',
                'res_id': campaign_sudo.id}
        return self.env['myndaris.data.update']._notify_user(
            _("The email to %s is on its way.", updates.email))

    def action_preview(self):
        self.ensure_one()
        partner = self.line_ids[:1].partner_id or self.company_id.partner_id
        return partner._myndaris_preview_action(self.company_id)


class DataUpdateSendLine(models.TransientModel):
    _name = 'myndaris.data.update.send.line'
    _description = "Contact to Ask"
    _order = 'is_blocked, selected desc, id'

    wizard_id = fields.Many2one('myndaris.data.update.send', required=True, ondelete='cascade')
    partner_id = fields.Many2one(
        'res.partner', string="Contact", required=True, readonly=True, ondelete='cascade')
    recipient_id = fields.Many2one(
        'res.partner', string="Who Receives the Email", ondelete='cascade',
        domain="[('commercial_partner_id', '=', partner_id), ('email', '!=', False)]")
    email = fields.Char(string="Email", compute='_compute_email')
    selected = fields.Boolean(string="Send")
    is_blocked = fields.Boolean(readonly=True)
    note = fields.Text(string="Notice", readonly=True)

    @api.depends('recipient_id')
    def _compute_email(self):
        for line in self:
            line.email = email_normalize(line.recipient_id.email, strict=False)

    @api.onchange('recipient_id')
    def _onchange_recipient_id(self):
        self._check()
        self.selected = not self.note

    def _check(self):
        """Write in each line why the email cannot be sent, or why to think twice."""
        DataUpdate = self.env['myndaris.data.update']
        recent = fields.Date.today() - timedelta(days=RECENT_DAYS)
        asked = DataUpdate.search([
            ('partner_id', 'in', self.partner_id.ids),
            ('company_id', 'in', self.wizard_id.company_id.ids),
            ('state', 'in', (*WAITING_STATES, 'review')),
        ])
        states = {update.partner_id.id: update.state for update in asked}
        # sudo: the own companies and the users are not always visible.
        own_partners = self.env['res.company'].sudo().search([]).partner_id
        used = set()
        for line in self:
            partner, recipient = line.partner_id, line.recipient_id
            users = (partner | recipient).sudo().user_ids
            line.is_blocked = True
            if partner in own_partners or any(user._is_internal() for user in users):
                line.note = _("It is your own company or a user of your team.")
            elif not partner.active or not recipient.active:
                line.note = _("The contact is archived.")
            elif not recipient.email:
                line.note = _("It has no email address.")
            elif not line.email:
                line.note = _("The email address is not valid.")
            elif recipient.commercial_partner_id != partner:
                line.note = _("This person does not belong to the contact.")
            else:
                line.is_blocked = False
                if states.get(partner.id) == 'review':
                    line.note = _("There are changes of this customer to review first.")
                elif partner.id in states:
                    line.note = _("Already asked. Sending it again cancels the previous link.")
                elif recipient.is_blacklisted:
                    line.note = _("This address does not want to receive mass emails.")
                elif line.email in used:
                    line.note = _("Another contact of this list has the same email address.")
                elif (partner.myndaris_data_checked_on or recent) > recent:
                    line.note = _("The data was checked not long ago.")
                else:
                    line.note = False
                    used.add(line.email)

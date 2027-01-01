from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import consteq, hmac

# Without confirmation, the signature is deleted after these days.
DAYS_TO_CONFIRM = 7
# Emails that one address can receive in one day, no matter who writes it in the forms.
MAX_MAILS_PER_PETITION = 3
MAX_MAILS_PER_ADDRESS = 6


class PetitionSignature(models.Model):
    _name = 'myndaris.petition.signature'
    _description = "Petition Signature"
    _order = 'date_confirmed desc, id desc'

    petition_id = fields.Many2one(
        'myndaris.petition', required=True, readonly=True, index=True, ondelete='cascade')
    website_id = fields.Many2one('website', readonly=True, ondelete='set null')
    state = fields.Selection([
        ('pending', "Waiting for confirmation"),
        ('confirmed', "Confirmed"),
    ], string="Status", required=True, readonly=True, default='pending', index=True)
    date_confirmed = fields.Datetime(string="Signed on", readonly=True)

    name = fields.Char(readonly=True)
    email = fields.Char(readonly=True)
    # The mailbox behind the address: jane+tag@example.com is the same as jane@example.com.
    email_key = fields.Char(compute='_compute_email_key', store=True, index=True)
    city = fields.Char(readonly=True)
    comment = fields.Text(readonly=True)
    lang = fields.Char(string="Language", readonly=True)

    is_public = fields.Boolean(
        string="Agrees to Be Shown", readonly=True, help="The signer ticked the box to appear in the public list.")
    public_name_mode = fields.Selection([
        ('initial', "First name and initial of the surname"),
        ('full', "Full name"),
    ], string="Shown As", readonly=True,
        help="What the box said when the signer ticked it. The page never shows more than this, even if you change the "
             "petition later.")
    is_hidden = fields.Boolean(
        string="Hide on the Website",
        help="Use it for names that you do not want on your website. The signature still counts.")
    show_comment = fields.Boolean(
        string="Show the Comment", help="Shows the comment on the page of the petition, next to the name.")
    wants_news = fields.Boolean(
        string="Wants News", readonly=True, help="The signer asked to receive the news of the petition by email.")
    is_anonymous = fields.Boolean(string="Personal Data Deleted", readonly=True)
    reminded_on = fields.Datetime(readonly=True)

    def init(self):
        self.env.cr.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS myndaris_petition_signature_email_uniq "
            "ON myndaris_petition_signature (petition_id, email_key) WHERE state = 'confirmed'")

    @api.depends('email')
    def _compute_email_key(self):
        for signature in self:
            signature.email_key = self._get_email_key(signature.email) if signature.email else False

    @api.depends('name')
    def _compute_display_name(self):
        for signature in self:
            signature.display_name = signature.name or _("Anonymous signature")

    @api.constrains('show_comment', 'is_public')
    def _check_show_comment(self):
        if any(signature.show_comment and not signature.is_public for signature in self):
            raise ValidationError(_(
                "This person has not agreed to appear on the website, so the comment cannot be shown."))

    def unlink(self):
        self._delete_mails()
        return super().unlink()

    # === SIGN === #

    @api.model
    def _get_email_key(self, email):
        local, _at, domain = email.rpartition('@')
        local = local.partition('+')[0] or local
        if domain in ('gmail.com', 'googlemail.com'):
            local, domain = local.replace('.', ''), 'gmail.com'
        return f'{local}@{domain}'

    @api.model
    def _get_confirmed(self, petition, email_key):
        return self.search([
            ('petition_id', '=', petition.id), ('email_key', '=', email_key), ('state', '=', 'confirmed')], limit=1)

    @api.model
    def _create_signature(self, petition, website, values):
        """ Keep a signature until it is confirmed, and send the email to confirm it.

        Nothing is returned, because the visitor is always told the same: nobody can find out who has signed. The
        emails never have texts written in the form: anyone could use them to send messages to other people.
        """
        email_key = self._get_email_key(values['email'])
        now = fields.Datetime.now()
        confirmed = self._get_confirmed(petition, email_key)
        if confirmed:
            if not confirmed.reminded_on or confirmed.reminded_on < now - timedelta(days=1):
                confirmed.reminded_on = now
                confirmed._send_mail('myndaris_petition.mail_template_petition_already_signed')
            return
        recent = self.search([
            ('email_key', '=', email_key), ('state', '=', 'pending'), ('create_date', '>', now - timedelta(days=1))])
        same_petition = recent.filtered(lambda signature: signature.petition_id == petition)
        if len(recent) >= MAX_MAILS_PER_ADDRESS or len(same_petition) >= MAX_MAILS_PER_PETITION:
            return
        signature = self.create({
            **values, 'petition_id': petition.id, 'website_id': website.id, 'lang': self.env.lang})
        signature._send_mail('myndaris_petition.mail_template_petition_confirm')

    def _confirm(self, values):
        """ Count the signature. If the same person had already signed, only the first signature is kept.

        :param dict values: the data that the signer has reviewed
        :return: the signature that counts
        """
        self.ensure_one()
        if self.state == 'confirmed':
            return self
        petition, email_key = self.petition_id, self.email_key
        signature = self._get_confirmed(petition, email_key)
        if not signature:
            signature = self
            self.write({**values, 'state': 'confirmed', 'date_confirmed': fields.Datetime.now()})
        self.search([
            ('petition_id', '=', petition.id), ('email_key', '=', email_key), ('state', '=', 'pending')]).unlink()
        return signature

    # === EMAILS === #

    def _get_token(self):
        """ Return the secret of the links in the emails. It stops working when the address is deleted. """
        self.ensure_one()
        return hmac(self.env(su=True), 'myndaris_petition_signature', (self.id, self.petition_id.id, self.email))

    def _is_token_valid(self, token):
        self.ensure_one()
        return bool(self.email and token and token.isascii() and consteq(self._get_token(), token))

    def _get_link(self):
        """ Return the address of the page where the signer confirms, changes or withdraws the signature. """
        self.ensure_one()
        return self._get_absolute_url(f'/petitions/signature/{self.id}?token={self._get_token()}')

    def _get_petition_link(self):
        self.ensure_one()
        return self._get_absolute_url(self.petition_id.website_url)

    def _get_absolute_url(self, path):
        self.ensure_one()
        website = self.website_id or self.petition_id.website_id or self.env['website'].search([], limit=1)
        lang = self.env['res.lang'].search([('code', '=', self.lang)], limit=1)
        prefix = f'/{lang.url_code}' if lang and lang != website.default_lang_id else ''
        return website.get_base_url() + prefix + path

    def _get_mail_company(self):
        self.ensure_one()
        return self.website_id.company_id or self.petition_id.website_id.company_id or self.env.company

    def _get_mail_organizer(self):
        self.ensure_one()
        return self.petition_id.organizer or self._get_mail_company().name

    def _get_mailed_news(self):
        """ Return the news of the email that is being written. """
        return self.env['myndaris.petition.news'].browse(self.env.context.get('myndaris_petition_news_id'))

    def _send_mail(self, template_xmlid):
        self.ensure_one()
        # The recipient never depends on the changes that somebody makes in the template.
        self.env.ref(template_xmlid).send_mail(self.id, email_values={'email_to': self.email, 'recipient_ids': []})
        self._start_mail_queue()

    @api.model
    def _start_mail_queue(self):
        cron = self.env.ref('mail.ir_cron_mail_scheduler_action', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    def _delete_mails(self):
        # sudo: those who manage the signatures have no access to the outgoing emails.
        self.env['mail.mail'].sudo().search([('model', '=', self._name), ('res_id', 'in', self.ids)]).unlink()

    # === PERSONAL DATA === #

    def _anonymize(self):
        self._delete_mails()
        self.write({
            'name': False, 'email': False, 'city': False, 'comment': False, 'lang': False, 'reminded_on': False,
            'is_public': False, 'public_name_mode': False, 'show_comment': False, 'wants_news': False,
            'is_anonymous': True,
        })

    @api.model
    def _delete_unconfirmed(self):
        limit = fields.Datetime.now() - timedelta(days=DAYS_TO_CONFIRM)
        self.search([('state', '=', 'pending'), ('create_date', '<', limit)]).unlink()

    # === PUBLIC PAGES === #

    def _get_public_name(self):
        """ Return the name as the page shows it: "Jane D.", or "Jane Doe" if the petition and the signer want so. """
        self.ensure_one()
        words = (self.name or '').split()
        is_full = self.petition_id.signer_display == 'full' and self.public_name_mode == 'full'
        if not is_full and len(words) > 1:
            return f'{words[0]} {words[1][0].upper()}.'
        return ' '.join(words)

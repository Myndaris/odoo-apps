import re
from datetime import timedelta

from psycopg2 import IntegrityError

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tools import email_normalize, format_date, format_datetime, human_size
from odoo.tools.misc import hmac

MAX_ANSWERS = 200
MAX_LABEL_LENGTH = 200
MAX_ANSWER_LENGTH = 20000
MAX_FILES = 20
MAX_FILE_SIZE = 25 * 1024 * 1024

# Limits of the automatic replies, so that nobody can use the forms to bother other people.
MAX_REPLIES_PER_ADDRESS_AND_DAY = 3
MAX_REPLIES_PER_CONNECTION_AND_HOUR = 10

SPAM_DAYS = 30
DEFAULT_KEEP_DAYS = 365

# Data of the form itself, not of the visitor.
TECHNICAL_NAMES = (
    'email_to', 'email_cc', 'email_bcc', 'recipient_emails', 'context', 'csrf_token', 'model_name',
    'website_form_signature', 'recaptcha_token_response', 'turnstile_captcha')
# A form should never ask for this, but if it does, the inbox does not keep it.
SECRET_PATTERN = re.compile(
    r'pass(word|wd|code)|contraseña|\bcvv\b|\bcvc\b|card[\s_-]*number'
    r'|n[úu]mero[\s_-]+de[\s_-]+(la[\s_-]+)?tarjeta', re.IGNORECASE)
# Dates, times and short numbers are the only typed answers that cannot hide a text.
PLAIN_VALUE_PATTERN = re.compile(
    r'\d{1,4}([-/.]\d{1,4}){2}([ T,]+\d{1,2}:\d{2}(:\d{2})?( ?[AP]M)?)?|\d{1,2}:\d{2}|\d{1,5}', re.IGNORECASE)

EMAIL_NAMES = ('email_from', 'email', 'partner_email')
NAME_NAMES = ('contact_name', 'partner_name', 'name')
PHONE_NAMES = ('phone', 'partner_phone', 'mobile')


class FormInboxMessage(models.Model):
    _name = 'myndaris.form.inbox.message'
    _description = "Form Message"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'

    reference = fields.Char(readonly=True, copy=False)
    name = fields.Char(string="From", readonly=True)
    email = fields.Char(string="E-mail", readonly=True, index=True)
    phone = fields.Char(readonly=True)
    subject = fields.Char(readonly=True)
    excerpt = fields.Char(string="Message", readonly=True)
    create_date = fields.Datetime(string="Received", readonly=True, index=True)
    state = fields.Selection(
        selection=[
            ('new', "New"),
            ('answered', "Answered"),
            ('closed', "No reply needed"),
            ('spam', "Spam"),
        ],
        string="Status", required=True, default='new', index=True, tracking=True)
    user_id = fields.Many2one(
        comodel_name='res.users', string="Person in Charge", tracking=True, index='btree_not_null',
        domain=lambda self: self.env['myndaris.form.inbox.form']._get_users_domain())
    partner_id = fields.Many2one(comodel_name='res.partner', string="Contact", readonly=True)

    form_id = fields.Many2one(
        comodel_name='myndaris.form.inbox.form', string="Form", readonly=True, ondelete='set null', index=True)
    website_id = fields.Many2one(comodel_name='website', readonly=True, ondelete='set null')
    company_id = fields.Many2one(comodel_name='res.company', readonly=True, index=True)
    page_path = fields.Char(string="Page", readonly=True)
    page_url = fields.Char(string="Address of the Page", compute='_compute_page_url')
    lang = fields.Char(string="Language", readonly=True)

    answers = fields.Json(string="Questions and Answers", readonly=True)
    answers_html = fields.Html(string="Answers", compute='_compute_answers_html', sanitize=False)
    content = fields.Text(string="All the Answers", readonly=True)
    attachment_ids = fields.Many2many(
        comodel_name='ir.attachment', relation='myndaris_form_inbox_message_file_rel', string="Files", readonly=True,
        copy=False)
    file_count = fields.Integer(string="Number of Files", readonly=True)
    consent = fields.Selection(
        selection=[('given', "Given"), ('missing', "Not ticked"), ('none', "Not asked in the form")],
        readonly=True, default='none', required=True)
    consent_text = fields.Char(string="Text of the Consent", readonly=True)

    res_model = fields.Char(string="Model of the Record", readonly=True)
    res_id = fields.Many2oneReference(string="Created Record", model_field='res_model', readonly=True)
    record_label = fields.Char(string="Created by the Form", compute='_compute_record_label')
    delivery_failed = fields.Boolean(string="Notice by E-mail Failed", readonly=True)
    delivery_error = fields.Char(string="Reason of the Failure", readonly=True)

    auto_reply = fields.Selection(
        selection=[
            ('none', "No automatic reply"),
            ('sent', "Sent"),
            ('no_email', "Not sent: there is no valid address"),
            ('limit', "Not sent: too many replies in a short time"),
            ('spam', "Not sent: spam"),
        ],
        string="Automatic Reply", readonly=True, default='none', required=True)
    auto_reply_mail_id = fields.Many2one(
        comodel_name='mail.mail', string="E-mail of the Automatic Reply", readonly=True,
        ondelete='set null', index='btree_not_null')
    auto_reply_error = fields.Char(
        string="Error of the Automatic Reply", compute='_compute_auto_reply_error', compute_sudo=True)
    auto_reply_key = fields.Char(readonly=True, copy=False, groups='base.group_system')
    sender_key = fields.Char(readonly=True, copy=False, groups='base.group_system')

    keep = fields.Boolean(string="Never delete automatically")
    delete_date = fields.Date(string="Will Be Deleted On", compute='_compute_delete_date', compute_sudo=True)

    _sql_constraints = [
        ('auto_reply_key_unique', 'UNIQUE(auto_reply_key)', "This automatic reply has already been sent."),
    ]

    # === COMPUTE METHODS === #

    @api.depends('name', 'reference')
    def _compute_display_name(self):
        for message in self:
            message.display_name = ' - '.join(filter(None, (message.reference, message.name)))

    @api.depends('page_path', 'website_id')
    def _compute_page_url(self):
        for message in self:
            # sudo: users without access to the websites also see the address of the page.
            message.page_url = message.website_id.sudo().get_base_url() + message.page_path \
                if message.page_path and message.website_id else False

    @api.depends('answers')
    def _compute_answers_html(self):
        for message in self:
            message.answers_html = self.env['ir.qweb']._render(
                'myndaris_form_inbox.message_answers', {'answers': message.answers or []},
                minimal_qcontext=True)

    @api.depends('res_model', 'res_id')
    def _compute_record_label(self):
        for message in self:
            # The e-mails are technical records that only the administrators can open.
            visible = message.res_id and message.res_model != 'mail.mail' and message.res_model in self.env
            # sudo: users cannot read the technical models.
            message.record_label = self.env['ir.model'].sudo()._get(message.res_model).name if visible else False

    @api.depends('auto_reply_mail_id.state')
    def _compute_auto_reply_error(self):
        for message in self:
            mail = message.auto_reply_mail_id
            message.auto_reply_error = (mail.failure_reason or _("Unknown error")) \
                if mail.state == 'exception' else False

    @api.depends('state', 'keep', 'create_date', 'website_id.form_inbox_keep_days')
    def _compute_delete_date(self):
        for message in self:
            days = message._get_keep_days()
            message.delete_date = fields.Date.to_date(message.create_date) + timedelta(days=days) \
                if days and message.create_date and not message.keep else False

    # === CRUD METHODS === #

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('reference'):
                # sudo: the sequence is internal.
                vals['reference'] = self.env['ir.sequence'].sudo().next_by_code(self._name)
        messages = super().create(vals_list)
        self._update_badge()
        return messages

    def write(self, vals):
        result = super().write(vals)
        if 'state' in vals:
            self._update_badge()
        return result

    def unlink(self):
        result = super().unlink()
        self._update_badge()
        return result

    # === ACTION METHODS === #

    def action_answer(self):
        self.ensure_one()
        if not self.email:
            raise UserError(_("The visitor did not write a valid e-mail address."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Reply to %s", self.name or self.email),
            'res_model': 'myndaris.form.inbox.answer',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_message_id': self.id},
        }

    def action_mark_answered(self):
        self.write({'state': 'answered'})

    def action_close(self):
        self.write({'state': 'closed'})

    def action_reopen(self):
        self.write({'state': 'new'})

    def action_mark_spam(self):
        """Mark as spam these messages and the other ones without answer of the same senders."""
        (self | self._search_same_senders('new')).write({'state': 'spam'})

    def action_not_spam(self):
        """Take all the messages of these senders out of the spam, so that the next ones are not spam."""
        (self | self._search_same_senders('spam')).write({'state': 'new'})

    def action_open_record(self):
        self.ensure_one()
        record = self.env[self.res_model].browse(self.res_id).exists() if self.record_label else None
        if not record:
            raise UserError(_("The record created by the form does not exist any more."))
        record.check_access('read')
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': record.id,
            'view_mode': 'form',
        }

    def action_export(self):
        if not self.env.user.has_group('base.group_allow_export'):
            raise AccessError(_("You do not have permission to export data. Ask your administrator for it."))
        return self.env['myndaris.form.inbox.export']._export(self)

    # === MAIL METHODS === #

    def _message_get_suggested_recipients(self):
        """Suggest the visitor when somebody writes from the conversation."""
        recipients = super()._message_get_suggested_recipients()
        if self.partner_id or self.email:
            self._message_add_suggested_recipient(
                recipients, partner=self.partner_id, email=self.email, reason=_("Visitor"))
        return recipients

    def _get_customer_information(self):
        customers = super()._get_customer_information()
        for message in self.filtered('email'):
            customers.setdefault(message.email, {}).update({'name': message.name, 'phone': message.phone})
        return customers

    def _message_post_after_hook(self, message, *args, **kwargs):
        """Follow the conversation: a reply to the visitor closes the message, a new e-mail opens it."""
        result = super()._message_post_after_hook(message, *args, **kwargs)
        # sudo: only to know who writes and who receives it.
        message_sudo = message.sudo()
        author_is_internal = any(not user.share for user in message_sudo.author_id.user_ids)
        if message_sudo.message_type == 'comment' and author_is_internal and not message_sudo.is_internal:
            recipients = [email_normalize(partner.email) for partner in message_sudo.partner_ids]
            if self.email and self.email in recipients and self.state in ('new', 'closed'):
                self.write({'state': 'answered', 'user_id': self.user_id.id or self.env.uid})
        elif message_sudo.message_type == 'email' and not author_is_internal and self.state != 'spam':
            # sudo: the e-mail comes from the visitor.
            self_sudo = self.sudo()
            if self_sudo.state != 'new':
                self_sudo.state = 'new'
            self_sudo._notify_team(answer=message_sudo)
        return result

    # === BUSINESS METHODS === #

    def _search_same_senders(self, state):
        emails = [email for email in self.mapped('email') if email]
        return self.search([
            ('email', 'in', emails), ('state', '=', state), ('company_id', 'in', self.company_id.ids)])

    def _get_keep_days(self):
        """Return the days that the message is kept, or 0 if there is no limit."""
        self.ensure_one()
        days = self.website_id.form_inbox_keep_days if self.website_id else DEFAULT_KEEP_DAYS
        return min(days or SPAM_DAYS, SPAM_DAYS) if self.state == 'spam' else days

    def _update_badge(self):
        """Tell the open sessions of the users of the inbox to count the new messages again."""
        group = self.env.ref('myndaris_form_inbox.group_user', raise_if_not_found=False)
        if group:
            # sudo: the notice carries no data, and it can be caused by a visitor.
            group.sudo()._bus_send('myndaris_form_inbox/update', {})

    def _get_public_form_name(self):
        """Return the name of the form for the visitor, or nothing if it only makes sense for the team."""
        self.ensure_one()
        return self.form_id.name if self.form_id.page_path else ''

    @api.model
    def _store_submission(self, website, model_name, record_id, params, page_url='', host='', address='', tz=''):
        """Keep a copy of a form that the visitor has just sent.

        :param website: website of the form
        :param str model_name: model of the record that the form has created
        :param int record_id: id of that record
        :param dict params: names and values that the visitor has sent
        :param str page_url: address of the page, as told by the browser
        :param str host: host of the request
        :param str address: IP address of the visitor, only used to count: it is not stored
        :param str tz: time zone of the browser, for the dates when the company does not have its own
        :return: the message, or nothing if this form is not kept
        """
        # sudo: visitors cannot read the data of the company.
        website = website.sudo()
        default_lang_code = website.default_lang_id.code
        Form = self.env['myndaris.form.inbox.form'].with_context(lang=default_lang_code)
        if model_name not in Form._get_allowed_models():
            return self.browse()
        path, lang = Form._split_page_url(website, page_url, host)
        lang_code = lang.code or self.env.lang or default_lang_code
        page = Form._get_page(website, path) if path else self.env['website.page']
        page_forms = Form._get_page_forms(website, page)
        form = Form._get_form(website, path, model_name, page, page_forms)
        if form and not form.keep_messages:
            return self.browse()

        # The team reads the questions in the main language of the website, and the visitor in theirs.
        fields_info = Form._read_page_form(page_forms, model_name, params)
        visitor_info = fields_info if lang_code == default_lang_code else Form._read_page_form(
            Form._get_page_forms(website, page, lang_code), model_name, params)
        self = self.with_context(  # noqa: PLW0642
            lang=default_lang_code, tz=website.company_id.partner_id.tz or tz, mail_create_nolog=True,
            mail_create_nosubscribe=True, mail_auto_subscribe_no_notify=True)
        answers, files = self._read_answers(model_name, params, fields_info, visitor_info)
        sender = self._read_sender(answers, params, fields_info, model_name)
        is_spam = bool(sender['email'] and self.search_count([
            ('email', '=', sender['email']), ('state', '=', 'spam'), ('company_id', '=', website.company_id.id),
        ], limit=1))
        message = self.create({
            **sender,
            **self._read_consent(form, params, fields_info),
            **self._read_delivery(model_name, record_id),
            'state': 'spam' if is_spam else 'new',
            'user_id': form._filter_recipients(form.user_id, website.company_id).id,
            'form_id': form.id,
            'website_id': website.id,
            'company_id': website.company_id.id,
            'page_path': path,
            'lang': lang_code,
            'answers': answers,
            'content': '\n'.join(f"{answer['label']}: {answer['value']}" for answer in answers),
            'res_model': model_name,
            'res_id': record_id,
            'sender_key': self._hash_address(address),
        })
        message._store_files(files)
        message._send_automatic_reply()
        if not is_spam:
            message._notify_team()
        return message

    # === READING THE FORM === #

    @api.model
    def _read_answers(self, model_name, params, fields_info, visitor_info):
        """Turn the values of the form into readable questions and answers.

        An answer is ``plain`` when neither the question nor the value can carry a text typed by the
        visitor, and ``internal`` when it has data of Odoo that the visitor has not seen in the form.

        :return: the answers and the files
        :rtype: tuple(list(dict), list)
        """
        # The same way in which Odoo reads the fields of its forms.
        model = self.env['ir.model'].sudo()._get(model_name).with_user(SUPERUSER_ID)
        model_fields = model._get_form_writable_fields(params)
        answers, files = [], []
        for param, value in params.items():
            param = param.replace('&quot;', '"')
            is_file = hasattr(value, 'filename')
            name = param.split('[', 1)[0] if is_file else param
            info = fields_info.get(name, {})
            field = model_fields.get(name, {})
            if name in TECHNICAL_NAMES or (info.get('hidden') and field) or len(answers) >= MAX_ANSWERS:
                continue
            label = info.get('label') or field.get('string') or name.replace('_', ' ').strip()
            answer = {
                'name': name[:MAX_LABEL_LENGTH],
                'label': label[:MAX_LABEL_LENGTH],
                'visitor_label': (visitor_info.get(name, {}).get('label') or label)[:MAX_LABEL_LENGTH],
                'plain': False,
                'internal': False,
            }
            if is_file:
                if not value.filename:
                    continue
                files.append(value)
                answer.update(value=value.filename[:MAX_LABEL_LENGTH], file=True)
            elif SECRET_PATTERN.search(name) or SECRET_PATTERN.search(label) or info.get('type') == 'password':
                answer['value'] = _("(hidden for security)")
            else:
                value = str(value).strip()
                if not value:
                    continue
                options = {*info.get('options', ()), *visitor_info.get(name, {}).get('options', ())}
                answer['value'], is_plain = self._read_value(field, value, options, info.get('type'))
                # Whoever sends the request can invent a question and write anything in its name.
                answer['plain'] = is_plain and (name in fields_info or name in visitor_info or bool(field))
                answer['internal'] = bool(field.get('relation')) and not is_plain
            answers.append(answer)
        return answers, files

    @api.model
    def _read_value(self, field, value, options, block_type):
        """Return a value as a person would write it, and whether it is free of typed texts."""
        field_type = field.get('type')
        if field_type == 'boolean' or block_type == 'boolean':
            return _("Yes"), True
        if field_type == 'selection':
            label = dict(field.get('selection') or []).get(value)
            return label or value[:MAX_ANSWER_LENGTH], bool(label)
        if field_type in ('many2one', 'many2many', 'one2many') and field.get('relation') in self.env:
            choices = [choice.strip() for choice in value.split(',')[:50]]
            ids = [int(choice) for choice in choices if re.fullmatch(r'[0-9]{1,9}', choice)]
            # sudo: only the names. The visitor only receives the ones that are options of the form.
            records = self.env[field['relation']].sudo().browse(ids).exists()
            names = ', '.join(records.mapped('display_name'))
            return names or value[:MAX_ANSWER_LENGTH], bool(names) and all(choice in options for choice in choices)
        if field_type in ('date', 'datetime'):
            try:
                if field_type == 'date':
                    return format_date(self.env, fields.Date.to_date(value)), True
                return format_datetime(
                    self.env, fields.Datetime.to_datetime(value), tz=self.env.context.get('tz'), dt_format='short'), True
            except ValueError:
                return value[:MAX_ANSWER_LENGTH], False
        if value in options:
            return value, True
        choices = value.split(',')
        if options and all(choice in options for choice in choices):
            return ', '.join(dict.fromkeys(choices)), True
        return value[:MAX_ANSWER_LENGTH], bool(PLAIN_VALUE_PATTERN.fullmatch(value))

    @api.model
    def _read_sender(self, answers, params, fields_info, model_name):
        """Find who writes and what about."""
        def find(names, purpose=None):
            by_purpose = [name for name, info in fields_info.items() if purpose and info['purpose'] == purpose]
            for name in (*by_purpose, *names):
                value = params.get(name)
                if isinstance(value, str) and value.strip():
                    return ' '.join(value.split())[:MAX_LABEL_LENGTH]
            return ''

        candidates = [
            find(EMAIL_NAMES, 'email'),
            *(params.get(name) for name, info in fields_info.items() if info['type'] == 'email'),
        ]
        email = next(filter(None, (
            email_normalize(value) for value in candidates if isinstance(value, str))), False)
        # In an opportunity, "name" is the subject and not the person.
        is_lead = model_name == 'crm.lead'
        subject_names = ('name', 'subject') if is_lead else ('subject',)
        texts = [
            answer['value'] for answer in answers
            if not answer['plain'] and not answer.get('file') and answer['name'] not in subject_names]
        excerpt = ' '.join(max(texts, key=len, default='').split())
        return {
            'name': find(NAME_NAMES[:2] if is_lead else NAME_NAMES, 'name') or email or _("Unknown visitor"),
            'email': email,
            'phone': find(PHONE_NAMES, 'phone'),
            'subject': find(subject_names),
            'excerpt': excerpt[:160] + ('…' if len(excerpt) > 160 else ''),
        }

    @api.model
    def _read_consent(self, form, params, fields_info):
        """Tell whether the visitor ticked the consent. Browsers do not send the checkboxes without a tick."""
        wanted = ' '.join((form.consent_name or '').split()).casefold()
        if not wanted:
            return {'consent': 'none'}
        labels = {name: name for name in params} | {name: info['label'] or name for name, info in fields_info.items()}
        for name, label in labels.items():
            if wanted in (' '.join(name.split()).casefold(), label.casefold()):
                return {
                    'consent': 'given' if params.get(name) else 'missing',
                    'consent_text': label[:MAX_LABEL_LENGTH],
                }
        return {'consent': 'missing', 'consent_text': form.consent_name}

    @api.model
    def _read_delivery(self, model_name, record_id):
        """Tell whether the e-mail that the form sends to the company has failed."""
        mail = self.env['mail.mail'].browse(record_id).exists() if model_name == 'mail.mail' else None
        if not mail or mail.state != 'exception':
            return {}
        return {'delivery_failed': True, 'delivery_error': (mail.failure_reason or '')[:500]}

    def _store_files(self, files):
        """Copy the files of the form next to the message."""
        self.ensure_one()
        if not files:
            return
        attachments = self.env['ir.attachment']
        skipped = []
        for file in files:
            file.stream.seek(0)
            content = file.stream.read(MAX_FILE_SIZE + 1)
            file.stream.seek(0)
            if len(content) > MAX_FILE_SIZE or len(attachments) >= MAX_FILES:
                skipped.append(file.filename)
                continue
            # The visitor is still the user, so Odoo stores the files with web code as plain text.
            attachments += attachments.create({
                'name': file.filename[:MAX_LABEL_LENGTH],
                'raw': content,
                'res_model': self._name,
                'res_id': self.id,
            })
        self.write({'attachment_ids': [Command.set(attachments.ids)], 'file_count': len(attachments)})
        if skipped:
            self._message_log(body=_(
                "These files were not copied to the inbox, which keeps up to %(count)s files of %(size)s "
                "for each message: %(names)s",
                count=MAX_FILES, size=human_size(MAX_FILE_SIZE), names=', '.join(skipped)))

    # === AUTOMATIC REPLY === #

    @api.model
    def _hash_address(self, address):
        """Return a mark to count the messages of one connection without storing its address."""
        day = fields.Date.to_string(fields.Date.today())
        return hmac(self.sudo().env, 'myndaris_form_inbox', f'{day} {address}')[:32] if address else False

    def _get_automatic_reply(self):
        self.ensure_one()
        mode = self.form_id.reply_mode or 'general'
        if mode == 'own':
            return self.form_id.reply_id
        if mode == 'general' and self.website_id.form_inbox_auto_reply:
            return self.website_id.form_inbox_reply_id.exists()
        return self.env['myndaris.form.inbox.reply']

    def _send_automatic_reply(self):
        """Send the automatic reply, if there is one and nobody is abusing it."""
        self.ensure_one()
        reply = self._get_automatic_reply()
        if not reply:
            return
        if self.state == 'spam':
            self.auto_reply = 'spam'
            return
        if not self.email:
            self.auto_reply = 'no_email'
            return
        if not self._reserve_automatic_reply():
            self.auto_reply = 'limit'
            return
        answers = []
        if reply.include_copy:
            is_verified = self._is_verified_sender()
            answers = [
                {'label': answer['visitor_label'], 'value': answer['value']}
                for answer in self.answers if answer['plain'] or (is_verified and not answer['internal'])]
        email_from = reply._get_email_from(self.website_id)
        mail = self.env['mail.mail'].create({
            **reply._render_reply(
                self.website_id, self.lang, reference=self.reference,
                form_name=self._get_public_form_name() or self.website_id.name, answers=answers),
            'email_from': email_from,
            'reply_to': self._notify_get_reply_to(default=email_from)[self.id],
            'email_to': self.email,
            'author_id': self.env.ref('base.partner_root').id,
            'model': self._name,
            'res_id': self.id,
            'message_type': 'auto_comment',
            'subtype_id': self.env.ref('mail.mt_note').id,
            # Tells the other mail servers not to answer to an automatic reply.
            'headers': repr({'Auto-Submitted': 'auto-replied', 'X-Auto-Response-Suppress': 'All'}),
            # The text stays in the conversation once the e-mail is sent.
            'is_notification': True,
            'auto_delete': True,
        })
        self.write({'auto_reply': 'sent', 'auto_reply_mail_id': mail.id})
        self._send_queued_emails()

    def _reserve_automatic_reply(self):
        """Check the limits and reserve one automatic reply for this address."""
        self.ensure_one()
        now = fields.Datetime.now()
        sent = [('auto_reply', '=', 'sent'), ('id', '!=', self.id)]
        last_hour = [*sent, ('create_date', '>=', now - timedelta(hours=1))]
        if self.search_count([*last_hour, ('website_id', '=', self.website_id.id)]) \
                >= self.website_id.form_inbox_hour_limit:
            return False
        if self.sender_key and self.search_count([*last_hour, ('sender_key', '=', self.sender_key)]) \
                >= MAX_REPLIES_PER_CONNECTION_AND_HOUR:
            return False
        same_address = self.search([
            *sent, ('create_date', '>=', now - timedelta(days=1)), ('email', '=', self.email)])
        if len(same_address) >= MAX_REPLIES_PER_ADDRESS_AND_DAY or self.form_id in same_address.form_id:
            return False
        try:
            # Two messages sent at the same moment cannot reserve the same reply.
            with self.env.cr.savepoint():
                self.auto_reply_key = f'{now.date()} {len(same_address)} {self.email}'
                self.flush_recordset(['auto_reply_key'])
        except IntegrityError:
            self.invalidate_recordset(['auto_reply_key'])
            return False
        return True

    def _is_verified_sender(self):
        """Tell whether the address belongs, for sure, to the person who sends the form."""
        self.ensure_one()
        user = self.env.user
        if user._is_public():
            return False
        if user._is_internal():
            return self.email in (email_normalize(user.login), user.email_normalized)
        # Where anybody can sign up, having an account does not prove who owns the address.
        return self.email == email_normalize(user.login) \
            and self.env['res.users']._get_signup_invitation_scope() == 'b2b'

    def _send_queued_emails(self):
        """Send the e-mails at once, without making the visitor wait."""
        cron = self.env.ref('mail.ir_cron_mail_scheduler_action', raise_if_not_found=False)
        if cron:
            cron._trigger()

    # === NOTICES TO THE TEAM === #

    def _notify_team(self, answer=None):
        """Notify the message to the person in charge and to the users chosen in the settings.

        Each one receives it in their language.

        :param answer: e-mail with which the visitor has written again, if it is not a new message
        """
        self.ensure_one()
        form = self.form_id
        users = form._filter_recipients(
            self.website_id.form_inbox_notify_user_ids | form.notify_user_ids | self.user_id, self.company_id)
        if answer:
            # Odoo already sends the e-mails of the conversation to its followers.
            users = users.filtered(lambda user: user.partner_id not in self.message_partner_ids)
        for lang, lang_users in users.grouped('lang').items():
            message = self.with_context(lang=lang or self.env.lang)
            names = {'name': self.name, 'form': form.name or self.website_id.name}
            message.message_notify(
                partner_ids=lang_users.partner_id.ids,
                author_id=self.env.ref('base.partner_root').id,
                email_from=self.env['myndaris.form.inbox.reply']._get_email_from(self.website_id),
                subject=message.env._("%(name)s has written again (%(form)s)", **names) if answer
                    else message.env._("New message from %(name)s (%(form)s)", **names),
                body=message.env['ir.qweb']._render(
                    'myndaris_form_inbox.email_new_message', {'message': message, 'answer_body': answer and answer.body},
                    minimal_qcontext=True),
                force_send=False,
            )
        if users:
            self._send_queued_emails()

    # === CLEANING === #

    @api.autovacuum
    def _gc_messages(self):
        """Delete the old messages and forget the marks used to count the automatic replies."""
        now = fields.Datetime.now()
        for website in self.env['website'].search([]):
            if website.form_inbox_keep_days:
                self._delete_before(
                    now - timedelta(days=website.form_inbox_keep_days), [('website_id', '=', website.id)])
        self._delete_before(now - timedelta(days=DEFAULT_KEEP_DAYS), [('website_id', '=', False)])
        self._delete_before(now - timedelta(days=SPAM_DAYS), [('state', '=', 'spam')])
        self.search([
            ('create_date', '<', now - timedelta(days=2)),
            '|', ('sender_key', '!=', False), ('auto_reply_key', '!=', False),
        ], limit=10000).write({'sender_key': False, 'auto_reply_key': False})

    @api.model
    def _delete_before(self, date, domain):
        self.search([('create_date', '<', date), ('keep', '=', False), *domain], limit=10000).unlink()

import re
from urllib.parse import unquote, urlsplit

from psycopg2 import IntegrityError

from odoo import _, api, fields, models

# Forms that are not messages: subscriptions, new customers and withdrawals of orders. Odoo keeps
# them in their own place and they are never copied to the inbox.
EXCLUDED_MODELS = ('mailing.contact', 'res.partner', 'res.users', 'withdrawal.request')
# Forms with very personal files, such as a CV: they are only copied when somebody asks for it.
PRIVATE_MODELS = ('hr.applicant',)

CONSENT_PATTERN = re.compile(
    r'consent|privacy|gdpr|terms|policy|\bagree|\baccept'
    r'|privacidad|consiento|acepto|condiciones|rgpd'
    r'|datenschutz|einwillig|confidentialit|j.accepte|privacidade|aceito|acconsento', re.IGNORECASE)


class FormInboxForm(models.Model):
    _name = 'myndaris.form.inbox.form'
    _description = "Website Form"
    _order = 'website_id, name, id'

    name = fields.Char(required=True)
    website_id = fields.Many2one(comodel_name='website', required=True, readonly=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='website_id.company_id', store=True, index=True)
    page_path = fields.Char(
        string="Page", readonly=True,
        help="Empty when the form is not in a normal page: for example, in the footer of all the pages.")
    model_name = fields.Char(string="Technical Action", required=True, readonly=True)
    action_label = fields.Char(string="What the Form Does", compute='_compute_action_label')

    keep_messages = fields.Boolean(string="Keep the messages in the inbox", default=True)
    user_id = fields.Many2one(
        comodel_name='res.users', string="Person in Charge",
        domain=lambda self: self._get_users_domain(),
        help="The new messages of this form are assigned to this person, who is also notified.")
    notify_user_ids = fields.Many2many(
        comodel_name='res.users', relation='myndaris_form_inbox_form_users_rel', string="Also Notify",
        domain=lambda self: self._get_users_domain(),
        help="These users are notified of each message, in addition to the ones of the general settings.")
    reply_mode = fields.Selection(
        selection=[
            ('general', "The general one"),
            ('own', "Its own reply"),
            ('none', "No reply"),
        ],
        string="Automatic Reply", required=True, default='general')
    reply_id = fields.Many2one(
        comodel_name='myndaris.form.inbox.reply', string="Reply of This Form", ondelete='set null')
    consent_name = fields.Char(
        string="Consent Checkbox",
        help="Text of the checkbox that visitors tick to accept the privacy policy. Each message shows "
             "whether it was ticked. It is found automatically when the text mentions the privacy, the "
             "terms or the consent.")

    message_ids = fields.One2many(comodel_name='myndaris.form.inbox.message', inverse_name='form_id')
    message_count = fields.Integer(string="Messages", compute='_compute_message_count')
    new_count = fields.Integer(string="New", compute='_compute_message_count')

    _page_unique = models.Constraint(
        'UNIQUE(website_id, page_path, model_name)',
        "This form is already in the list.",
    )

    # === COMPUTE METHODS === #

    @api.depends('model_name')
    def _compute_action_label(self):
        for form in self:
            form.action_label = self._get_action_label(form.model_name)

    @api.depends('message_ids.state')
    def _compute_message_count(self):
        counts = {}
        for form, state, count in self.env['myndaris.form.inbox.message']._read_group(
            [('form_id', 'in', self.ids)], ['form_id', 'state'], ['__count'],
        ):
            counts.setdefault(form.id, {})[state] = count
        for form in self:
            states = counts.get(form.id, {})
            form.message_count = sum(count for state, count in states.items() if state != 'spam')
            form.new_count = states.get('new', 0)

    # === ACTION METHODS === #

    def action_open_messages(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_form_inbox.action_messages')
        action.update({
            'domain': [('form_id', '=', self.id)],
            'context': {'search_default_not_spam': 1},
            'display_name': self.name,
        })
        return action

    def action_open_page(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': self.website_id.get_base_url() + (self.page_path or '/'),
            'target': 'new',
        }

    def action_find_forms(self):
        """Add the forms of the pages that are not in the list yet."""
        self.browse().check_access('write')
        # sudo: the pages are only read to look for forms.
        forms = self.sudo()._find_forms(self.env['website'].search([]))
        message = _("New forms found: %s", len(forms)) if forms else _(
            "There are no new forms in your pages. All of them are already in the list.")
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'message': message,
                'type': 'success' if forms else 'info',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    # === BUSINESS METHODS === #

    @api.model
    def _get_users_domain(self):
        group = self.env.ref('myndaris_form_inbox.group_user', raise_if_not_found=False)
        return [('share', '=', False), ('all_group_ids', 'in', group.ids if group else [])]

    @api.model
    def _filter_recipients(self, users, company):
        """Return the users who can read the messages of this company, the only ones who are told about them."""
        return users.filtered(lambda user: (
            user.active and not user.share and company in user.company_ids
            and user.has_group('myndaris_form_inbox.group_user')))

    @api.model
    def _get_action_label(self, model_name):
        # sudo: users cannot read the technical models.
        model = self.env['ir.model'].sudo()._get(model_name)
        return model.website_form_label or model.name or model_name

    @api.model
    def _get_allowed_models(self):
        """Return the models that the website forms can create and that are messages."""
        return self.env['ir.model'].sudo().search([
            ('website_form_access', '=', True), ('model', 'not in', EXCLUDED_MODELS),
        ]).mapped('model')

    @api.model
    def _split_page_url(self, website, page_url, host):
        """Return the path and the language of the page where the visitor was.

        The address comes from the browser of the visitor: it only counts if it is of this website.
        """
        url = urlsplit(page_url)
        if not url.netloc or url.netloc not in (host, urlsplit(website.domain or '').netloc):
            return '', self.env['res.lang']
        languages = website.language_ids
        path = '/' + unquote(url.path).strip('/')
        lang = languages.filtered(lambda lang: lang.url_code == path.split('/')[1])[:1]
        if lang:
            path = '/' + path[1:].partition('/')[2]
        if path == '/' and website.homepage_url:
            path = website.homepage_url
        return path[:500], lang or website.default_lang_id

    @api.model
    def _get_page(self, website, path):
        """Return the page of the website with this path, first the specific one of the website."""
        pages = self.env['website.page'].search([
            ('url', '=', path), ('website_id', 'in', (website.id, False)),
        ])
        return pages.sorted(lambda page: not page.website_id)[:1]

    @api.model
    def _get_page_forms(self, website, page, lang_code=None):
        """Return the forms inside a page, as a list of lxml elements."""
        if not page:
            return []
        view = page.view_id.with_context(
            lang=lang_code or website.default_lang_id.code, website_id=website.id)
        return view._get_combined_arch().xpath('//form[@data-model_name]')

    @api.model
    def _read_page_form(self, page_forms, model_name, names=()):
        """Describe the fields of a form as the visitor sees them.

        :param list page_forms: forms of the page
        :param str model_name: action of the form
        :param names: names of the fields that were sent, to choose the form when there are several
        :return: for each field, its label, type, options, purpose and whether it is hidden
        :rtype: dict(str, dict)
        """
        candidates = []
        for page_form in page_forms:
            if page_form.get('data-model_name') != model_name:
                continue
            fields_info = {}
            for block in page_form.xpath(".//*[contains(concat(' ', @class, ' '), ' s_website_form_field ')]"):
                labels = block.xpath(".//*[contains(@class, 's_website_form_label_content')]")
                label = ' '.join(''.join(labels[0].itertext()).split()) if labels else ''
                for node in block.xpath('.//input[@name] | .//textarea[@name] | .//select[@name]'):
                    info = fields_info.setdefault(node.get('name'), {
                        'label': label,
                        'type': block.get('data-type') or node.get('type') or '',
                        'hidden': 's_website_form_dnone' in block.get('class', ''),
                        'purpose': node.get('data-fill-with') or '',
                        'options': set(),
                    })
                    if node.get('type') in ('radio', 'checkbox'):
                        info['options'].add(node.get('value') or '')
                    for option in node.xpath('.//option'):
                        info['options'].add(option.get('value') or ''.join(option.itertext()).strip())
            candidates.append(fields_info)
        return max(candidates, key=lambda info: len(set(info) & set(names)), default={})

    @api.model
    def _find_consent_name(self, fields_info):
        """Return the name of the checkbox to accept the privacy policy, if the form has it."""
        for name, info in fields_info.items():
            if info['type'] in ('boolean', 'checkbox') and (
                CONSENT_PATTERN.search(info['label']) or CONSENT_PATTERN.search(name)
            ):
                return name
        return False

    @api.model
    def _find_forms(self, websites):
        """List the forms of the pages of the websites, and return the ones that were not there."""
        new_forms = self.browse()
        allowed_models = set(self._get_allowed_models())
        for website in websites:
            pages = self.env['website.page'].search([('website_id', 'in', (website.id, False))])
            paths = set()
            for page in pages.sorted(lambda page: not page.website_id):
                if page.url in paths:
                    continue
                paths.add(page.url)
                if 'data-model_name' not in (page.view_id.arch_db or ''):
                    continue
                page_forms = self._get_page_forms(website, page)
                for model_name in {page_form.get('data-model_name') for page_form in page_forms} & allowed_models:
                    if not self._search_form(website, page.url, model_name):
                        new_forms |= self._create_form(website, page, page.url, model_name, page_forms)
        return new_forms

    @api.model
    def _search_form(self, website, path, model_name):
        return self.search([
            ('website_id', '=', website.id), ('page_path', '=', path), ('model_name', '=', model_name),
        ], limit=1)

    @api.model
    def _create_form(self, website, page, path, model_name, page_forms):
        label = self._get_action_label(model_name)
        return self.create({
            'name': page.name if page else _("Other forms: %s", label),
            'website_id': website.id,
            'page_path': path,
            'model_name': model_name,
            'keep_messages': model_name not in PRIVATE_MODELS,
            'consent_name': self._find_consent_name(self._read_page_form(page_forms, model_name)),
        })

    @api.model
    def _get_form(self, website, path, model_name, page, page_forms):
        """Return the form of a message.

        The path comes from the visitor, so only the pages that really have the form get their own
        record. All the other forms with the same action share one.
        """
        if not any(page_form.get('data-model_name') == model_name for page_form in page_forms):
            page, path, page_forms = page.browse(), '', []
        form = self._search_form(website, path, model_name)
        if not form:
            try:
                with self.env.cr.savepoint():
                    form = self._create_form(website, page, path, model_name, page_forms)
            except IntegrityError:
                # Another message has just created it.
                return self.browse()
        return form

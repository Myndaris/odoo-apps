import functools
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .catalog import MANUAL_TEMPLATES, PERSON_METHODS, PROTECTED_TEMPLATES, TEMPLATE_METHODS
from .origin import PERSON, get_origin, replace, replace_in, unmark

# Messages written by people, or received from them and passed on to the followers.
WRITTEN_TYPES = ('comment', 'email', 'email_outgoing')


def _split(value):
    return [text.strip() for text in (value or '').split(',') if text.strip()]


class MyndarisEmailRule(models.Model):
    _name = 'myndaris.email.rule'
    _description = "Automatic Email"
    _order = 'app_id, sequence, id'

    name = fields.Char(required=True, translate=True, readonly=True)
    code = fields.Char(required=True, readonly=True, index=True)
    app_id = fields.Many2one('myndaris.email.app', string="App", required=True, readonly=True, ondelete='restrict')
    module = fields.Char(string="Technical Name of the App", required=True, readonly=True)
    sequence = fields.Integer(default=10)
    audience = fields.Selection([
        ('external', "Customers"),
        ('both', "Customers and colleagues"),
        ('internal', "Colleagues"),
    ], string="For", required=True, default='external', readonly=True)
    recipient_info = fields.Char(string="Who Receives It", translate=True, readonly=True)
    moment = fields.Char(string="When It Is Sent", translate=True, readonly=True)
    locked = fields.Boolean(
        string="Always Sent", readonly=True,
        help="Passwords, invitations and security messages. They cannot be switched off.")

    # How the email is recognised when Odoo is about to send it
    templates = fields.Char(string="Templates", readonly=True)
    methods = fields.Char(string="Methods", readonly=True)
    match = fields.Selection([
        ('stage', "Template of a stage"),
        ('assign', "New person in charge"),
        ('notice', "Message in a document"),
        ('template', "Template without its own line"),
    ], string="Recognised By", readonly=True)
    match_models = fields.Char(string="Models", readonly=True)
    template_id = fields.Many2one('mail.template', string="Email Template", readonly=True, ondelete='cascade', index=True)
    preview_template_id = fields.Many2one('mail.template', compute='_compute_preview_template_id')

    available = fields.Boolean(compute='_compute_available', search='_search_available')
    stopped_company_ids = fields.Many2many(
        'res.company', 'myndaris_email_rule_company_rel', 'rule_id', 'company_id',
        string="Stopped In", help="Companies where this email is not sent.")
    enabled = fields.Boolean(
        string="Sent", compute='_compute_enabled', inverse='_inverse_enabled', search='_search_enabled',
        help="Switch it off and Odoo stops sending this email for the current company.")
    stopped_count = fields.Integer(string="Stopped (30 Days)", compute='_compute_stopped_count')

    _code_unique = models.Constraint('UNIQUE(code)', "There is already an automatic email with this code.")

    # ------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------

    @api.depends('template_id', 'templates')
    def _compute_preview_template_id(self):
        for rule in self:
            template = rule.template_id
            for xmlid in [] if template else _split(rule.templates):
                template = self.env.ref(xmlid, raise_if_not_found=False)
                if template:
                    break
            rule.preview_template_id = template or False

    @api.depends('module')
    def _compute_available(self):
        installed = self.env['ir.module.module']._installed()
        for rule in self:
            rule.available = rule.module in installed

    @api.model
    def _search_available(self, operator, value):
        installed = list(self.env['ir.module.module']._installed())
        wanted = bool(value) if operator in ('=', 'in') else not value
        return [('module', 'in' if wanted else 'not in', installed)]

    @api.depends('stopped_company_ids')
    @api.depends_context('company')
    def _compute_enabled(self):
        for rule in self:
            rule.enabled = self.env.company not in rule.stopped_company_ids

    def _inverse_enabled(self):
        company = self.env.company
        for rule in self:
            rule.stopped_company_ids = [(3, company.id) if rule.enabled else (4, company.id)]

    @api.model
    def _search_enabled(self, operator, value):
        wanted = bool(value) if operator in ('=', 'in') else not value
        return [('stopped_company_ids', 'not in' if wanted else 'in', self.env.company.ids)]

    def _compute_stopped_count(self):
        groups = self.env['myndaris.email.stopped']._read_group(
            [('rule_id', 'in', self.ids), ('create_date', '>=', fields.Datetime.now() - timedelta(days=30))],
            ['rule_id'], ['__count'])
        counts = {rule.id: count for rule, count in groups}
        for rule in self:
            rule.stopped_count = counts.get(rule.id, 0)

    @api.constrains('locked', 'stopped_company_ids')
    def _check_locked(self):
        for rule in self:
            if rule.locked and rule.stopped_company_ids:
                raise ValidationError(_("“%s” cannot be switched off: people need it to enter Odoo or to keep their account safe.", rule.name))

    @api.model_create_multi
    def create(self, vals_list):
        self.env.transaction.invalidate_ormcache()
        return super().create(vals_list)

    def write(self, vals):
        self.env.transaction.invalidate_ormcache()
        return super().write(vals)

    def unlink(self):
        self.env.transaction.invalidate_ormcache()
        return super().unlink()

    # ------------------------------------------------------------
    # Panel
    # ------------------------------------------------------------

    @api.model
    def action_open_panel(self):
        """Open the list, with the templates of the apps installed since the last time."""
        self.check_access('write')
        self._add_new_templates()
        return self.env['ir.actions.act_window']._for_xml_id('myndaris_email_control.action_email_rule')

    @api.model
    def _add_new_templates(self):
        """Give a line to every template of an app that the module does not know."""
        self = self.sudo()
        known = {xmlid for rule in self.search([]) for xmlid in _split(rule.templates)}
        known.update(MANUAL_TEMPLATES)
        listed = self.search([('template_id', '!=', False)]).template_id
        installed = self.env['ir.module.module']._installed()
        data = self.env['ir.model.data'].search([('model', '=', 'mail.template'), ('module', 'in', list(installed))])
        languages = [code for code, _name in self.env['res.lang'].get_installed()]
        for record in data:
            template = self.env['mail.template'].browse(record.res_id).exists()
            xmlid = record.complete_name
            if not template or template in listed or xmlid in known:
                continue
            listed |= template
            rule = self.create({
                'name': template.name or xmlid,
                'code': f'template.{xmlid}',
                'app_id': self._get_app(record.module).id,
                'module': record.module,
                'sequence': 100,
                'audience': 'both',
                'template_id': template.id,
                'locked': template.model == 'res.users' or xmlid in PROTECTED_TEMPLATES,
            })
            for lang in languages:
                translated = template.with_context(lang=lang)
                rule.with_context(lang=lang).write({
                    'name': translated.name or xmlid,
                    'moment': translated.description or rule.with_context(lang=lang).env._("When the app sends this template on its own."),
                    'recipient_info': rule.with_context(lang=lang).env._("Whoever the template is addressed to"),
                })

    @api.model
    def _get_app(self, module):
        """The heading of an app in the panel. It is created for the apps that the module does not know."""
        rule = self.search([('module', '=', module)], limit=1)
        if rule:
            return rule.app_id
        info = self.env['ir.module.module'].search([('name', '=', module)], limit=1)
        app = self.env['myndaris.email.app'].create({'name': info.shortdesc or module})
        for code, _name in self.env['res.lang'].get_installed():
            app.with_context(lang=code).name = info.with_context(lang=code).shortdesc or module
        return app

    @api.model
    def get_panel_data(self):
        """Figures of the header of the panel, for the current company."""
        self.check_access('read')
        company = self.env.company
        rules = self.search([('available', '=', True)])
        return {
            'total': len(rules),
            'off': len(rules.filtered(lambda rule: not rule.enabled)),
            'stopped': self.env['myndaris.email.stopped'].search_count([
                ('company_id', '=', company.id),
                ('create_date', '>=', fields.Datetime.now() - timedelta(days=30)),
            ]),
            'company': company.name if len(self.env.user.company_ids) > 1 else False,
            'paused_until': company._myndaris_email_paused_until(),
        }

    def action_switch_off(self):
        selected = self.filtered(lambda rule: not rule.locked)
        selected.enabled = False

    def action_switch_on(self):
        self.enabled = True

    def action_preview(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('mail.mail_template_preview_action')
        action['name'] = self.name
        action['context'] = {'default_mail_template_id': self.preview_template_id.id, 'dialog_size': 'large'}
        return action

    def action_open_template(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.template',
            'res_id': self.preview_template_id.id,
            'views': [(False, 'form')],
        }

    def action_view_stopped(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_email_control.action_email_stopped')
        action['domain'] = [('rule_id', '=', self.id)]
        action['context'] = {}
        return action

    def action_send_test(self):
        """Send the email to whoever presses the button, filled with the last document of that kind."""
        self.ensure_one()
        template = self.preview_template_id
        user = self.env.user
        if not user.email:
            raise UserError(_("Write your email address in your user profile first."))
        record = self.env[template.model].search([], limit=1, order='id desc')
        if not record:
            raise UserError(_("There is no document to fill the email with yet. Create one and try again."))
        mail = self.env['mail.mail'].browse(replace(template, PERSON).send_mail(record.id, email_values={
            'email_to': user.email_formatted,
            'email_cc': False,
            'recipient_ids': [],
            'partner_ids': [],
            'scheduled_date': False,
            'auto_delete': True,
            'model': False,
            'res_id': False,
        })).sudo()
        mail.subject = _("[Test] %s", mail.subject or template.name)
        mail.send()
        if mail.exists() and mail.state == 'exception':
            raise UserError(_("The test email could not be sent: %s", mail.failure_reason or _("unknown reason")))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': _("A test email is on its way to %(email)s, filled with %(document)s.",
                             email=user.email, document=record.display_name),
            },
        }

    # ------------------------------------------------------------
    # Deciding if an email is sent
    # ------------------------------------------------------------

    @api.model
    @api.ormcache()
    def _get_index(self):
        """Everything needed to recognise an email, as plain values that are kept in memory."""
        index = {
            'code': {}, 'templates': {}, 'locked': set(), 'stopped': {},
            'stage': {}, 'assign': {}, 'notice': {}, 'template': {},
        }
        # Templates that came with an app. The others were written by the users
        index['official'] = frozenset(self.env['ir.model.data'].sudo().search([
            ('model', '=', 'mail.template'), ('module', 'not in', ('__export__', '__custom__')),
        ]).mapped('res_id'))
        for rule in self.sudo().search([('available', '=', True)]):
            index['code'][rule.code] = rule.id
            if rule.template_id:
                index['templates'][rule.template_id.id] = rule.id
            for xmlid in _split(rule.templates):
                template_id = self.env['ir.model.data']._xmlid_to_res_id(xmlid, raise_if_not_found=False)
                if template_id:
                    index['templates'][template_id] = rule.id
            if rule.match:
                for model in _split(rule.match_models):
                    index[rule.match][model] = rule.id
            if rule.locked:
                index['locked'].add(rule.id)
            elif rule.stopped_company_ids:
                index['stopped'][rule.id] = frozenset(rule.stopped_company_ids.ids)
        return index

    @api.model
    def _is_idle(self):
        """True when nothing is switched off and no company is paused, which is the usual case."""
        return not self._get_index()['stopped'] and not self.env['res.company']._myndaris_email_any_pause()

    @api.model
    def _find_rule(self, model, message_type=None, external=False):
        """Say which line of the panel an email belongs to.

        :return: id of the rule, False for an automatic email without a line, None for a message of a person
        """
        index = self._get_index()
        codes = index['code']
        origin = get_origin(self.env)
        if message_type == 'out_of_office':
            return codes.get('out_of_office', False)
        if origin and origin.name == PERSON.name:
            if message_type != 'tracking':
                return None
            origin = None
        if origin is None and message_type in WRITTEN_TYPES:
            return None
        name = origin.name if origin else None
        if name in codes:
            return codes[name]
        if name == 'stage':
            return index['stage'].get(model) or index['templates'].get(origin.template_id) or codes['stage_other']
        if name == 'assign':
            return index['assign'].get(model) or codes['assigned_other']
        template_id = origin.template_id if origin else False
        if template_id:
            known = index['templates'].get(template_id)
            return known or (template_id not in index['official'] and index['template'].get(model)) or False
        if message_type is None:
            return False
        if external:
            return codes['updates_customer']
        return index['notice'].get(model) or codes['notices_other' if message_type == 'user_notification' else 'updates_internal']

    @api.model
    def _reason_to_stop(self, rule_id, model, company, external):
        """Return 'switch' or 'pause' if the email must not be sent, False if it must."""
        index = self._get_index()
        if rule_id is None or rule_id in index['locked']:
            return False
        if company.id in index['stopped'].get(rule_id, ()):
            return 'switch'
        if not rule_id and model == 'res.users':
            return False
        if external and company._myndaris_email_paused_until():
            return 'pause'
        return False

    @api.model
    def _get_company(self, record, users=None):
        """Company whose switches decide about an email.

        It is the one of the document. A document without a company, such as a meeting, follows its website or the
        person in charge of it, and an email without a document follows the colleagues who receive it. The current
        company is the last option: in a scheduled job it is always the main one, whoever the email is about.
        """
        company = self.env['res.company']
        if record:
            record = record.sudo()
            company = record._mail_get_companies()[record.id]
            for name in ('website_id', 'user_id'):
                owner = record[name] if not company and name in record._fields else None
                if isinstance(owner, models.BaseModel) and 'company_id' in owner._fields:
                    company = owner.company_id
        if not company and users:
            company = users.sudo().company_id
        return company if len(company) == 1 else self.env.company

    # ------------------------------------------------------------
    # Recognising the emails that do not say where they come from
    # ------------------------------------------------------------

    def _register_hook(self):
        """Mark what some methods of Odoo send, so that it can be recognised later.

        The original method always runs. It only finds one more value in its context.
        """
        super()._register_hook()
        for name, path in self._get_hooks():
            model_name, _dot, method_name = path.rpartition('.')
            model_class = self.env.registry.get(model_name)
            method = getattr(model_class, method_name, None) if model_class is not None else None
            if method is None or hasattr(method, 'myndaris_email_original'):
                continue
            setattr(model_class, method_name, self._make_hook(method, name))

    def _unregister_hook(self):
        super()._unregister_hook()
        for _name, path in self._get_hooks():
            model_name, _dot, method_name = path.rpartition('.')
            model_class = self.env.registry.get(model_name)
            if model_class is not None and hasattr(vars(model_class).get(method_name), 'myndaris_email_original'):
                delattr(model_class, method_name)

    @api.model
    def _get_hooks(self):
        hooks = [(rule.code, path) for rule in self.sudo().search([('methods', '!=', False)]) for path in _split(rule.methods)]
        hooks += [(PERSON, path) for path in PERSON_METHODS]
        hooks += [('template', path) for path in TEMPLATE_METHODS]
        return hooks

    @staticmethod
    def _make_hook(method, name):
        @functools.wraps(method)
        def hooked(self, *args, **kwargs):
            origin, template_id = name, False
            if name == 'template':
                template = args[0] if args else kwargs.get('mail_template')
                template_id = template.id if isinstance(template, models.BaseModel) else False
                current = get_origin(self.env)
                origin = current.name if current else name  # who sends it matters more than its template
            args = [replace_in(value, origin, template_id) for value in args]
            kwargs = {key: replace_in(value, origin, template_id) for key, value in kwargs.items()}
            return unmark(method(replace(self, origin, template_id), *args, **kwargs), self.env)
        hooked.myndaris_email_original = method
        return hooked

    @api.model
    def _log_stopped(self, vals_list):
        if vals_list:
            self.env['myndaris.email.stopped'].sudo().create(vals_list)

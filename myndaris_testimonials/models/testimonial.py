import re

from dateutil.relativedelta import relativedelta

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import UserError, ValidationError

# What the person wrote or decided: nobody else changes it.
PERSON_FIELDS = {
    'name', 'role', 'organization', 'photo', 'rating', 'text', 'date', 'can_publish', 'can_use_photo', 'company_id'}
# What the program knows, which is never written by hand.
FACT_FIELDS = {
    'origin', 'request_id', 'is_verified', 'email', 'permission_text', 'permission_on', 'published_on', 'state',
    'hidden_reason', 'withdrawn_by', 'is_erased', 'state_date'}
# The sign that tells the visitors that something has been left out of a text.
CUT_MARK = '[…]'
CUT_RE = re.compile(r'\[\s*(?:…|\.{3})\s*\]')


class Testimonial(models.Model):
    _name = 'myndaris.testimonial'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'myndaris.testimonial.link.mixin']
    _description = "Testimonial"
    _order = 'sequence, date desc, id desc'
    _check_company_auto = True
    _link_kind = 'testimonial'

    # What the person writes
    name = fields.Char(help="Name of the person, as it is shown on the website.")
    role = fields.Char(string="Position")
    organization = fields.Char(string="Works At")
    photo = fields.Image(string="Photo or Logo", max_width=512, max_height=512)
    rating = fields.Selection([
        ('0', "Without stars"), ('1', "1 star"), ('2', "2 stars"), ('3', "3 stars"), ('4', "4 stars"), ('5', "5 stars"),
    ], string="Stars", required=True, default='0')
    text = fields.Text(string="Original Text")
    date = fields.Date(string="Written On", default=fields.Date.context_today)
    can_publish = fields.Boolean(string="Can Be Published", help="The person allows publishing the testimonial.")
    can_use_photo = fields.Boolean(string="Photo Can Be Used", help="The person allows showing the photo or logo.")

    # Where it comes from
    origin = fields.Selection([
        ('request', "Private request"),
        ('form', "Open form"),
        ('manual', "Added by hand"),
    ], required=True, readonly=True, default='manual', index=True)
    request_id = fields.Many2one('myndaris.testimonial.request', readonly=True, ondelete='set null', index=True)
    partner_id = fields.Many2one(related='request_id.partner_id', string="Contact", store=True, index=True)
    is_verified = fields.Boolean(
        string="Verified Customer", readonly=True,
        help="It was written from the private link sent to somebody who is a customer. It cannot be changed by hand.")
    email = fields.Char(
        readonly=True, help="Written in the open form, only to check who the person is. It is never published.")
    source = fields.Char(help="Where the testimonial was before, such as Google or a letter. It is shown on the website.")
    source_url = fields.Char(string="Link to the Source")
    permission_text = fields.Text(readonly=True)
    permission_on = fields.Datetime(string="Accepted On", readonly=True)

    # What the company decides
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, default=lambda self: self.env.company, index=True)
    website_id = fields.Many2one(
        'website', check_company=True, domain="[('company_id', '=', company_id)]", ondelete='set null',
        help="Without website, it can be shown on all the websites of the company. What a person has written for one "
             "website cannot be moved to another one.")
    sequence = fields.Integer(default=10)
    state = fields.Selection([
        ('new', "To review"),
        ('published', "Published"),
        ('hidden', "Hidden"),
        ('withdrawn', "Withdrawn"),
    ], string="Status", required=True, readonly=True, default='new', index=True, tracking=True,
        group_expand=True)
    state_date = fields.Datetime(string="Last Status Change", readonly=True, default=fields.Datetime.now)
    published_on = fields.Datetime(string="First Published On", readonly=True)
    hidden_reason = fields.Selection([
        ('offensive', "Insults or discriminatory language"),
        ('personal_data', "Personal data of other people"),
        ('advertising', "Advertising or spam"),
        ('illegal', "Illegal content"),
        ('off_topic', "It is not about us"),
        ('false', "It is not a real experience"),
        ('private', "The person does not allow publishing it"),
    ], string="Reason", readonly=True, tracking=True)
    withdrawn_by = fields.Selection([
        ('person', "The person, on the website"),
        ('company', "The company, because the person asked for it"),
    ], readonly=True, tracking=True)
    lang = fields.Selection(
        selection='_get_languages', string="Language", required=True,
        default=lambda self: self.env.lang or self.env.user.lang or self._get_languages()[0][0])
    short_text = fields.Text(
        string="Shortened Text",
        help="Copy here the parts of the original that you want to show, and write […] where something is left out. "
             "The website says that it is shortened and lets everybody read all the text.")
    translation_ids = fields.One2many('myndaris.testimonial.translation', 'testimonial_id', string="Translations")
    answer = fields.Text(
        string="Public Answer", translate=True, help="Shown under the testimonial as the answer of the company.")
    tag_ids = fields.Many2many(
        'myndaris.testimonial.tag', string="Tags", help="Services or products. Visitors can filter by them, and each "
                                                        "block of the website can show some of them.")
    is_erased = fields.Boolean(string="Personal Data Deleted", readonly=True)
    is_text_locked = fields.Boolean(compute='_compute_is_text_locked')

    _sql_constraints = [
        ('request_uniq', 'UNIQUE(request_id)', "This request already has its testimonial."),
    ]

    @api.model
    def _get_languages(self):
        return self.env['res.lang'].get_installed()

    @api.depends('name', 'state', 'is_erased')
    def _compute_display_name(self):
        for testimonial in self:
            name = testimonial.name
            if testimonial.is_erased:
                name = _("Withdrawn testimonial") if testimonial.state == 'withdrawn' else _("Anonymous testimonial")
            testimonial.display_name = name

    @api.depends('origin', 'published_on', 'state')
    def _compute_is_text_locked(self):
        for testimonial in self:
            testimonial.is_text_locked = (
                testimonial.origin != 'manual' or bool(testimonial.published_on) or testimonial.state == 'withdrawn')

    # === HONESTY: THE COMPANY DOES NOT CHANGE WHAT PEOPLE WRITE === #

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not self.env.su and any(vals.get(name) for name in FACT_FIELDS - {'state', 'origin'}) \
                    or not self.env.su and (vals.get('state', 'new'), vals.get('origin', 'manual')) != ('new', 'manual'):
                raise UserError(_(
                    "The testimonials that you add are always marked as added by hand and need to be reviewed."))
            if vals.get('short_text'):
                vals['short_text'] = self._check_short_text(vals.get('text') or '', vals['short_text'])
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            if FACT_FIELDS & vals.keys():
                raise UserError(_("The status and the origin of a testimonial cannot be changed by hand."))
            if PERSON_FIELDS & vals.keys() and any(testimonial.is_text_locked for testimonial in self):
                raise UserError(_(
                    "Only the person who wrote the testimonial can change it, with the private link. You can hide it, "
                    "shorten it with a visible sign or publish an answer."))
            if vals.get('website_id') and any(
                    testimonial.is_text_locked and testimonial.website_id.id != vals['website_id']
                    for testimonial in self):
                raise UserError(_(
                    "This testimonial cannot be moved to another website, because it would disappear from its own one. "
                    "Leave the website empty to show it on all the websites of the company."))
        if vals.get('short_text'):
            for testimonial in self:
                text = vals['text'] if 'text' in vals else testimonial.text
                vals = {**vals, 'short_text': self._check_short_text(text or '', vals['short_text'])}
        elif 'text' in vals:
            # It belongs to the previous text.
            vals = {**vals, 'short_text': False}
        if 'state' in vals:
            vals = {**vals, 'state_date': fields.Datetime.now()}
            if any('published' in (testimonial.state, vals['state']) for testimonial in self):
                # The pages that Odoo keeps in memory have the menu, which depends on it.
                self.env.registry.clear_cache()
        return super().write(vals)

    def copy(self, default=None):
        raise UserError(_("A testimonial cannot be duplicated: each one is the opinion of one person."))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_opinions(self):
        if not self.env.su and any(testimonial.is_text_locked for testimonial in self):
            raise UserError(_(
                "The opinions of other people are not deleted: then the average and the numbers of the website would not "
                "be true. Hide it with its reason or, if the person has asked for it, use the button to withdraw it. The "
                "personal data of the hidden and withdrawn ones is deleted by itself."))

    @api.model
    def _check_short_text(self, text, short_text):
        """ Check that the short text only has words of the original, in the same order.

        :return: the short text with the sign in every place where something is missing
        """
        text = ' '.join(text.split())
        position, result = 0, []
        for part in CUT_RE.split(short_text):
            part = ' '.join(part.split())
            if not part:
                continue
            start = text.find(part, position)
            # Whole words: "happy" is not a part of "unhappy".
            while start != -1 and re.search(r'\w\w', text[max(start - 1, 0):start + 1]
                                            + ' ' + text[start + len(part) - 1:start + len(part) + 1]):
                start = text.find(part, start + 1)
            if start == -1:
                raise ValidationError(_(
                    "The shortened text can only have words of the original, in the same order. Write […] in each place "
                    "where you have left something out.\n\nThis part is not in the original: %s", part))
            if text[position:start].strip():
                result.append(CUT_MARK)
            result.append(part)
            position = start + len(part)
        if not result or result == [text]:
            return False
        if text[position:].strip():
            result.append(CUT_MARK)
        return ' '.join(result)

    @api.constrains('source_url')
    def _check_source_url(self):
        for testimonial in self:
            if testimonial.source_url and not testimonial.source_url.startswith(('https://', 'http://')):
                raise ValidationError(_("Write the complete link to the source, such as https://www.example.com"))

    # === REVIEW === #

    def _check_can_review(self):
        self.check_access('write')
        if any(testimonial.is_erased for testimonial in self):
            raise UserError(_("The data of this testimonial has been deleted, so it cannot be used any more."))

    def action_publish(self):
        self._check_can_review()
        for testimonial in self:
            if not testimonial.can_publish:
                raise UserError(_(
                    "%s has not allowed publishing this testimonial.", testimonial.display_name))
            if not testimonial.name or not (testimonial.text or '').strip():
                raise UserError(_("Write the name and the text before publishing it."))
            if testimonial.origin == 'manual' and not (testimonial.source and testimonial.date):
                raise UserError(_(
                    "Write where the testimonial comes from and its date: the website shows them, because it was not "
                    "written there."))
            if not self.env['website'].search([
                    ('company_id', '=', testimonial.company_id.id),
                    ('id', '=?', testimonial.website_id.id)], limit=1):
                raise UserError(_(
                    "No website can show this testimonial, because %s has no website in Odoo.",
                    testimonial.company_id.name))
            # sudo: the status is only written by the code.
            testimonial.sudo().write({
                'state': 'published',
                'hidden_reason': False,
                'published_on': testimonial.published_on or fields.Datetime.now(),
            })
        self._close_activities()

    def action_hide(self):
        self._check_can_review()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Hide the testimonial"),
            'res_model': 'myndaris.testimonial.hide',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_testimonial_ids': self.ids},
        }

    def _hide(self, reason):
        self._check_can_review()
        self.sudo().write({'state': 'hidden', 'hidden_reason': reason})
        self._close_activities()

    def action_keep_private(self):
        """ Take it out of the list of the ones to review: the person wrote it only for the company. """
        if any(testimonial.can_publish for testimonial in self):
            raise UserError(_("The person allows publishing it. Publish it, or hide it with its reason."))
        self._hide('private')

    def action_review_again(self):
        self._check_can_review()
        self.sudo().write({'state': 'new', 'hidden_reason': False})

    def action_withdraw(self):
        """ The person has asked the company to withdraw it. Those who received a private request are told by email, so
        that no opinion disappears behind the back of its author. """
        self._check_can_review()
        for testimonial in self:
            testimonial.sudo()._withdraw('company')
            testimonial._message_log(body=_("Withdrawn from Odoo, because the person asked for it."))
            testimonial.sudo().request_id._send_mail('myndaris_testimonials.mail_template_testimonial_withdrawn')

    def _close_activities(self):
        self.sudo().activity_unlink(['mail.mail_activity_data_todo'])

    def _notify_reviewer(self):
        """ Create an activity for the employee who reviews the testimonials. """
        for testimonial in self:
            user = testimonial._get_reviewer()
            if not user or testimonial.activity_ids.filtered(lambda activity: activity.user_id == user):
                continue
            testimonial = testimonial.with_context(lang=user.lang)
            testimonial.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id, summary=testimonial.env._("Review the testimonial"))

    def _get_reviewer(self):
        """ Return who reviews this testimonial: the person chosen in the settings, who asked for it, or any other one
        who can do it. """
        self.ensure_one()
        group = self.env.ref('myndaris_testimonials.group_testimonial_manager')
        domain = [('groups_id', 'in', group.id), ('company_ids', 'in', self.company_id.id), ('share', '=', False)]
        # sudo: visitors have no access to the users.
        Users = self.env['res.users'].sudo()
        for user in (self._get_website().myndaris_testimonial_user_id, self.request_id.create_uid):
            if reviewer := Users.search([*domain, ('id', 'in', user.ids)]):
                return reviewer
        return Users.search(domain, order='id', limit=1)

    def _notify_asker(self):
        """ Tell the employee who asked for the testimonial that it has arrived, if somebody else reviews it. """
        self.ensure_one()
        user = self.request_id.create_uid
        if not user.active or user == self._get_reviewer() or self.company_id not in user.company_ids:
            return
        testimonial = self.with_context(lang=user.lang)
        # Without the name of the person: it can go by email, and then it could not be deleted.
        testimonial.message_notify(
            partner_ids=user.partner_id.ids,
            subject=testimonial.env._("A testimonial that you asked for has arrived"),
            body=testimonial.env._("Your colleagues will read it before publishing it."))

    # === THE PERSON WHO WRITES === #

    @api.model
    def _create_from_person(self, values, website, request=None):
        """ Save what somebody has written on the website.

        :param dict values: the checked values of the form
        :param request: the private request, if there is one
        """
        if request:
            # Written first: if the form is sent twice at the same time, the second one waits here for the first.
            request.write({'state': 'answered', 'reminder_date': False})
            request.flush_recordset()
        # As the superuser, and without followers: if the person has an account on the website, its name would stay in the
        # record after deleting their data, and they would receive the messages of the employees.
        testimonial = self.with_user(SUPERUSER_ID).with_context(mail_create_nosubscribe=True).create({
            **values,
            'origin': 'request' if request else 'form',
            'request_id': request.id if request else False,
            'is_verified': bool(request and request.customer_proof),
            'tag_ids': [(6, 0, request.tag_ids.ids if request else [])],
            'company_id': request.company_id.id if request else website.company_id.id,
            'website_id': request.website_id.id if request else website.id,
            'date': fields.Date.context_today(self),
            'permission_on': fields.Datetime.now() if values['permission_text'] else False,
        })
        testimonial._notify_reviewer()
        testimonial._notify_asker()
        return testimonial

    def _update_from_person(self, values):
        """ Save the changes of the person. A new content is reviewed again before it is published. """
        self.ensure_one()
        is_new_content = bool(values.get('photo')) or any(
            (self[name] or '') != (values[name] or '')
            for name in ('name', 'role', 'organization', 'rating', 'text') if name in values)
        vals = dict(values)
        if is_new_content or self.state == 'withdrawn':
            vals.update({'date': fields.Date.context_today(self), 'is_erased': False})
        if is_new_content or self.state == 'withdrawn' or values['can_publish'] != self.can_publish:
            vals.update({'state': 'new', 'hidden_reason': False, 'withdrawn_by': False})
        if (self.text or '') == values['text']:
            del vals['text']
        else:
            self.translation_ids.unlink()
        if values['permission_text'] != (self.permission_text or ''):
            vals['permission_on'] = fields.Datetime.now() if values['permission_text'] else False
        was_new = self.state == 'new'
        self.write(vals)
        if self.state == 'new' and not was_new:
            self._message_log(body=_("The person has changed the testimonial on the website."))
            self._notify_reviewer()

    def _withdraw(self, withdrawn_by='person'):
        self.write({
            'state': 'withdrawn', 'withdrawn_by': withdrawn_by, 'hidden_reason': False, 'published_on': False})
        self._erase()

    def _erase(self):
        """ Delete everything that says who the person is or what they wrote. """
        self.translation_ids.unlink()
        self.sudo().activity_ids.unlink()
        self.message_unsubscribe(self.message_partner_ids.filtered('partner_share').ids)
        # The notices to the employees have the name of the person, and they are not in the history of the record.
        self.env['mail.message'].sudo().search([
            ('model', '=', self._name), ('res_id', 'in', self.ids), ('message_type', '=', 'user_notification')]).unlink()
        # Each message keeps the name of the person, as the name of the record.
        self.sudo().message_ids.record_name = False
        self.write({
            'name': False, 'role': False, 'organization': False, 'photo': False, 'rating': '0', 'text': False,
            'short_text': False, 'answer': False, 'email': False, 'source': False, 'source_url': False,
            'permission_text': False, 'permission_on': False, 'can_publish': False, 'can_use_photo': False,
            'is_erased': True,
        })

    @api.model
    def _cron_daily(self):
        """ Send the reminders, and delete the personal data that is not needed any more. """
        Request = self.env['myndaris.testimonial.request']
        Request._send_reminders()
        now = fields.Datetime.now()
        testimonials = self.search(
            [('state', '!=', 'published'), ('state_date', '<', now - relativedelta(months=1))])

        def is_old(testimonial):
            months = testimonial._get_website().myndaris_testimonial_retention_months
            return months and testimonial.state_date < now - relativedelta(months=months)

        testimonials = testimonials.filtered(is_old)
        # The website goes on saying how many the company has hidden for breaking the rules or withdrawn. Nothing that
        # says who wrote them is kept.
        counted = testimonials.filtered(lambda testimonial: testimonial.withdrawn_by == 'company' or (
            testimonial.state == 'hidden' and testimonial.hidden_reason != 'private'))
        counted.filtered(lambda testimonial: not testimonial.is_erased)._erase()
        counted.request_id.unlink()
        (testimonials - counted).unlink()
        Request._delete_old()

    # === WEBSITE === #

    def _get_public_values(self):
        """ Return what the website shows of these testimonials, in the language of the visitor. Nothing else of the
        records reaches the templates. """
        languages = dict(self.env['res.lang'].get_installed())
        lang = self.env.lang or 'en_US'
        result = []
        for testimonial in self:
            translation = testimonial.translation_ids.filtered(lambda line: line.lang == lang)
            if not translation and testimonial.lang.split('_')[0] != lang.split('_')[0]:
                translation = testimonial.translation_ids.filtered(
                    lambda line: line.lang.split('_')[0] == lang.split('_')[0])
            if testimonial.lang == lang:
                translation = translation.browse()
            translation = translation[:1]
            result.append({
                'id': testimonial.id,
                'name': testimonial.name,
                'initials': ''.join(word[0] for word in testimonial.name.split()[:2]).upper(),
                'detail': ', '.join(part for part in (testimonial.role, testimonial.organization) if part),
                'photo_url': testimonial._get_photo_url() if testimonial.can_use_photo and testimonial.photo else False,
                'rating': int(testimonial.rating),
                'text': translation.text or testimonial.short_text or testimonial.text,
                'text_lang': (translation.lang or testimonial.lang).replace('_', '-'),
                'original': testimonial.text if translation or testimonial.short_text else False,
                'original_lang': testimonial.lang.replace('_', '-'),
                'translated_from': translation and (
                    # "French / Français" and "English (US)"
                    languages.get(testimonial.lang, testimonial.lang).split(' / ')[-1].split(' (')[0]),
                'date': testimonial.date,
                'origin': testimonial.origin,
                'is_verified': testimonial.is_verified,
                'source': testimonial.source,
                'source_url': testimonial.source_url,
                'tags': testimonial.tag_ids.mapped('name'),
                'answer': testimonial.answer,
                'answer_by': testimonial.company_id.name,
            })
        return result

    def _get_photo_url(self):
        self.ensure_one()
        return f'/testimonials/{self.id}/photo?v={int(self.write_date.timestamp())}'

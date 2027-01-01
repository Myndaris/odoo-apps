from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.translate import html_translate


class Petition(models.Model):
    _name = 'myndaris.petition'
    _description = "Petition"
    _inherit = ['image.mixin', 'website.seo.metadata', 'website.published.multi.mixin']
    _order = 'sequence, id desc'

    name = fields.Char(string="Title", required=True, translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    summary = fields.Text(
        translate=True,
        help="One or two sentences. They are also shown in the list of petitions and when the page is shared.")
    body = fields.Html(
        string="Text", translate=html_translate, sanitize_overridable=True, sanitize_attributes=False,
        sanitize_form=False)
    addressed_to = fields.Char(translate=True, help="Who can decide about it, for example: the City Council.")
    organizer = fields.Char(
        help="Who starts the petition and looks after the data of the signers. If it is empty, the company of the "
             "website is shown.")

    state = fields.Selection([
        ('open', "Collecting signatures"),
        ('victory', "Victory"),
        ('closed', "Closed"),
    ], string="Status", required=True, default='open', copy=False, index=True)
    date_close = fields.Date(
        string="Last Day to Sign", copy=False,
        help="The petition closes by itself after this day. Leave it empty if there is no limit.")
    closed_on = fields.Date(readonly=True, copy=False)

    goal = fields.Integer(
        default=500, help="Signatures that you want to reach. You can raise it at any time. 0 to have no goal.")
    offline_count = fields.Integer(
        string="Signatures on Paper", copy=False,
        help="Signatures that you have collected outside this website. They are added to the counter, and the page "
             "says so.")
    signature_count = fields.Integer(string="Online Signatures", compute='_compute_counts', compute_sudo=True)
    total_count = fields.Integer(string="Signatures", compute='_compute_counts', compute_sudo=True)
    progress = fields.Integer(string="Progress (%)", compute='_compute_counts', compute_sudo=True)

    city_mode = fields.Selection([
        ('required', "Required"),
        ('optional', "Optional"),
        ('hidden', "Do not ask"),
    ], string="City", required=True, default='optional')
    ask_comment = fields.Boolean(
        string="Ask Why They Sign", default=True,
        help="An optional comment. It is only shown on the website if the signer agrees and you approve it.")
    signer_display = fields.Selection([
        ('initial', "First name and initial of the surname"),
        ('full', "Full name"),
        ('none', "Do not show the signers"),
    ], string="Public List of Signers", required=True, default='initial',
        help="Only the people who tick the box to appear in it are shown. If you change to the full name later, those "
             "who had agreed to the initial keep it.")
    thank_you = fields.Text(
        string="Thank-you Message", translate=True,
        help="Shown after confirming the signature. If it is empty, a general text is used.")

    retention_months = fields.Integer(
        string="Months to Keep the Data", default=12,
        help="After these months from the closing of the petition, the names, email addresses, cities and comments "
             "are deleted and only the number of signatures is kept. 0 to do it only by hand.")
    signature_ids = fields.One2many('myndaris.petition.signature', 'petition_id', string="List of Signatures")
    news_ids = fields.One2many('myndaris.petition.news', 'petition_id', string="News")

    _sql_constraints = [
        ('counts_not_negative', 'CHECK(goal >= 0 AND offline_count >= 0 AND retention_months >= 0)',
         "The goal, the signatures on paper and the months cannot be negative."),
    ]

    @api.depends('signature_ids.state', 'goal', 'offline_count')
    def _compute_counts(self):
        counts = dict(self.env['myndaris.petition.signature']._read_group(
            [('petition_id', 'in', self.ids), ('state', '=', 'confirmed')], ['petition_id'], ['__count']))
        for petition in self:
            petition.signature_count = counts.get(petition._origin, 0)
            petition.total_count = petition.signature_count + petition.offline_count
            petition.progress = min(100 * petition.total_count // petition.goal, 100) if petition.goal > 0 else 0

    def _compute_website_url(self):
        super()._compute_website_url()
        for petition in self:
            if petition.id:
                petition.website_url = '/petitions/%s' % self.env['ir.http']._slug(petition)

    @api.constrains('state', 'date_close')
    def _check_date_close(self):
        for petition in self:
            if petition.state == 'open' and petition._is_date_passed():
                raise ValidationError(_(
                    "The last day to sign \"%s\" has already passed. To collect signatures, choose another day or "
                    "leave it empty.", petition.name))

    @api.constrains('state')
    def _check_reopen(self):
        opened = self.filtered(lambda petition: petition.state == 'open')
        # sudo: website designers cannot read the signatures.
        if self.env['myndaris.petition.signature'].sudo().search_count(
                [('petition_id', 'in', opened.ids), ('is_anonymous', '=', True)], limit=1):
            raise ValidationError(_(
                "The personal data of the signers has been deleted, so repeated signatures could not be detected. "
                "Duplicate the petition to start again."))

    @api.model_create_multi
    def create(self, vals_list):
        petitions = super().create(vals_list)
        petitions._update_closed_on()
        return petitions

    def write(self, vals):
        res = super().write(vals)
        if 'state' in vals:
            self._update_closed_on()
        return res

    def unlink(self):
        # The database would delete the signatures, but not the emails sent to the signers.
        self.env['myndaris.petition.signature'].sudo().search([('petition_id', 'in', self.ids)]).unlink()
        return super().unlink()

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if 'name' not in (default or {}):
            for petition, vals in zip(self, vals_list):
                vals['name'] = _("%s (copy)", petition.name)
        return vals_list

    # === DATES === #

    def _get_today(self):
        """ Return the current date where the petition is, whatever the time zone of the visitor. """
        self.ensure_one()
        petition = self.sudo()  # visitors cannot read the company and the user
        company = petition.website_id.company_id or petition.create_uid.company_id
        tz = company.partner_id.tz or petition.create_uid.tz or 'UTC'
        return fields.Date.context_today(self.with_context(tz=tz))

    def _is_date_passed(self):
        self.ensure_one()
        return bool(self.date_close) and self.date_close < self._get_today()

    def _get_public_state(self):
        """ The status changes some hours after the last day, but nobody can sign from the first minute. """
        self.ensure_one()
        return 'closed' if self.state == 'open' and self._is_date_passed() else self.state

    def _update_closed_on(self):
        for petition in self:
            if petition.state == 'open':
                petition.closed_on = False
            elif not petition.closed_on:
                petition.closed_on = petition.date_close if petition._is_date_passed() else petition._get_today()

    # === ACTIONS === #

    def action_view_signatures(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_petition.petition_signature_action')
        action['domain'] = [('petition_id', '=', self.id)]
        action['context'] = {'search_default_confirmed': 1, 'hide_petition': True}
        return action

    def action_export_signatures(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': f'/petitions/{self.id}/signatures.csv', 'target': 'download'}

    def action_delete_personal_data(self):
        """ Delete now the data of the signers, without waiting for the months of the petition. """
        self.env['myndaris.petition.signature'].check_access('unlink')
        if any(petition.state == 'open' for petition in self):
            raise UserError(_(
                "Close the petition first: without the email addresses, repeated signatures could not be detected."))
        self._delete_personal_data()

    # === PERSONAL DATA === #

    def _delete_personal_data(self):
        signatures = self.env['myndaris.petition.signature'].sudo().search([
            ('petition_id', 'in', self.ids), ('is_anonymous', '=', False)])
        pending = signatures.filtered(lambda signature: signature.state == 'pending')
        (signatures - pending)._anonymize()
        pending.unlink()

    @api.model
    def _cron_daily(self):
        """ Close the petitions after their last day and delete the personal data that is not needed any more. """
        Petition = self.with_context(active_test=False)
        Petition.search([('state', '=', 'open'), ('date_close', '!=', False)]).filtered(
            lambda petition: petition._is_date_passed()).state = 'closed'
        Petition.search([('state', '!=', 'open'), ('closed_on', '!=', False), ('retention_months', '>', 0)]).filtered(
            lambda petition:
                petition.closed_on + relativedelta(months=petition.retention_months) <= petition._get_today()
        )._delete_personal_data()
        self.env['myndaris.petition.signature']._delete_unconfirmed()

    # === PUBLIC PAGES === #

    def _get_organizer(self, website):
        self.ensure_one()
        return self.organizer or website.company_id.sudo().name

    def _get_days_left(self):
        """ Return the days that are left to sign, 0 on the last one, or None if there is no limit. """
        self.ensure_one()
        return (self.date_close - self._get_today()).days if self.date_close else None

    def _get_signers(self, domain=(), limit=10):
        """ Return the last signers who agreed to appear on the page.

        :param domain: conditions for the signatures
        :return: sudoed signatures
        """
        self.ensure_one()
        # sudo: visitors cannot read the signatures. The templates only show the public name, the city and the comment.
        Signature = self.env['myndaris.petition.signature'].sudo()
        if self.signer_display == 'none':
            return Signature
        return Signature.search([
            ('petition_id', '=', self.id), ('state', '=', 'confirmed'), ('is_public', '=', True),
            ('is_hidden', '=', False), *domain,
        ], limit=limit)

    def _default_website_meta(self):
        res = super()._default_website_meta()
        opengraph, twitter = res['default_opengraph'], res['default_twitter']
        opengraph['og:type'] = 'article'
        opengraph['og:title'] = twitter['twitter:title'] = self.name
        if self.summary:
            opengraph['og:description'] = twitter['twitter:description'] = self.summary
            res['default_meta_description'] = self.summary
        if self.image_128:
            image = self.env['website'].image_url(self, 'image_1024')
            opengraph['og:image'] = twitter['twitter:image'] = image
        return res

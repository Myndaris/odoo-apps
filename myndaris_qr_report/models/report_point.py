import ipaddress
import logging
import re
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import BinaryBytes

_logger = logging.getLogger(__name__)

CODE_LENGTH = 22
LOCAL_SUFFIXES = ('.local', '.localhost', '.lan', '.internal', '.home', '.test')

# Reports accepted, to stop abuse. Everybody on the Wi-Fi of a hotel shares one connection: that is why the
# connections have much higher limits than the phones. Their limit per day is in the settings.
MAX_VISITOR_POINT_HOUR = 5
MAX_VISITOR_DAY = 20
MAX_NETWORK_POINT_HOUR = 30
MAX_POINT_HOUR = 60
MAX_EMAIL_DAY = 5
# Sendings with a file that is not a photo. They are not saved as reports, but reading them takes time.
MAX_VISITOR_WRONG_FILES_HOUR = 10
MAX_NETWORK_WRONG_FILES_HOUR = 60
REFUSED_NOTICE_DAYS = 7


def _is_local(address):
    """Whether phones outside the local network cannot open the address."""
    host = urlsplit(address).hostname or ''
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return '.' not in host or host.endswith(LOCAL_SUFFIXES)


class MyndarisQrPoint(models.Model):
    _name = 'myndaris.qr.point'
    _description = "Report Point"
    _order = 'name, id'
    _check_company_auto = True

    name = fields.Char(
        string="Public Name", required=True, translate=True,
        help="Name that people see on the label and on the page. Do not write serial numbers or private data.")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company)
    kind_id = fields.Many2one(
        comodel_name='myndaris.qr.kind', string="Kind of Place", required=True, index=True, ondelete='cascade',
        default=lambda self: self.env['myndaris.qr.kind'].search([], limit=1),
        help="It decides the quick options that people can choose.")
    equipment_id = fields.Many2one(
        comodel_name='maintenance.equipment', string="Equipment", index=True, check_company=True,
        ondelete='set null', help="Leave it empty for places that are not in your equipment list, such as a room.")
    maintenance_team_id = fields.Many2one(
        comodel_name='maintenance.team', string="Maintenance Team", required=True, check_company=True,
        compute='_compute_maintenance_team_id', store=True, readonly=False, precompute=True,
        help="The members of this team and the technician of the equipment are told about every new problem.")
    nobody_notified = fields.Boolean(compute='_compute_nobody_notified')
    instructions = fields.Text(
        string="Instructions", translate=True,
        help="Short text at the top of the page, for example: If the machine keeps your coin, write down the time.")
    emergency_text = fields.Char(
        string="Emergency Notice", translate=True, help="Leave it empty to show the one in the settings.")
    website_id = fields.Many2one(
        comodel_name='website', string="Website", ondelete='set null',
        help="Website whose address is printed in the QR code. Leave it empty to use the one of the company.")
    lang = fields.Selection(
        selection=lambda self: self.env['res.lang'].get_installed(), string="Language of the Page",
        help="Leave it empty to open the page in the language of each phone, among those of your website.")
    contact_mode = fields.Selection(
        selection=[('settings', "As in the settings"), ('yes', "Yes, optional"), ('no', "No")],
        string="Ask for Contact Details", required=True, default='settings')
    opening = fields.Selection(
        selection=[('open', "Always open"), ('from', "From a date"), ('off', "Off")],
        string="Reports", required=True, default='open')
    open_from = fields.Date(string="Open From")

    code = fields.Char(
        string="Code", required=True, readonly=True, copy=False, index=True,
        default=lambda self: self._new_code())
    url = fields.Char(string="Address", compute='_compute_url')
    qr_image = fields.Binary(string="QR Code", compute='_compute_qr_image')
    is_local = fields.Boolean(compute='_compute_url')
    printed_on = fields.Date(string="Labels Printed On", readonly=True, copy=False)
    printed_url = fields.Char(readonly=True, copy=False)
    needs_reprint = fields.Boolean(
        string="Labels to Replace", compute='_compute_url', search='_search_needs_reprint',
        help="The address or the code has changed since the labels were printed, so the old ones do not work.")

    report_ids = fields.One2many(
        comodel_name='myndaris.qr.report', inverse_name='point_id', string="Problem Reports")
    report_count = fields.Integer(string="Total Reports", compute='_compute_statistics')
    open_count = fields.Integer(
        string="Not Solved Yet", compute='_compute_statistics',
        help="Problems that are still open, without counting the other people who reported the same one.")
    average_hours = fields.Float(string="Average Hours Until Solved", compute='_compute_statistics')
    last_report_on = fields.Datetime(string="Last Report", readonly=True, copy=False)
    refused_on = fields.Datetime(string="Last Refused Report", readonly=True, copy=False)
    refused_reason = fields.Selection(
        selection=[
            ('visitor', "too many from the same phone"),
            ('network', "too many from the same internet connection"),
            ('place', "too many for this place in one hour"),
            ('email', "too many with the same email address"),
        ],
        string="Reason of the Refusal", readonly=True, copy=False)
    was_refused = fields.Boolean(string="Reports Refused", compute='_compute_was_refused')

    _unique_code = models.Constraint('UNIQUE(code)', "Each report point needs its own code.")

    # === COMPUTE === #

    @api.depends('equipment_id', 'company_id')
    def _compute_maintenance_team_id(self):
        for point in self:
            companies = (point.company_id, self.env['res.company'])
            team = point.equipment_id.maintenance_team_id
            if not team or team.company_id not in companies:
                team = point.maintenance_team_id
            if not team or team.company_id not in companies:
                team = self.env['maintenance.team'].search(
                    [('company_id', 'in', [point.company_id.id, False])], order='company_id, id', limit=1)
            point.maintenance_team_id = team

    @api.depends('maintenance_team_id.member_ids', 'equipment_id.technician_user_id',
                 'equipment_id.category_id.technician_user_id')
    def _compute_nobody_notified(self):
        for point in self:
            equipment = point.equipment_id
            point.nobody_notified = not (
                point.maintenance_team_id.member_ids or equipment.technician_user_id
                or equipment.category_id.technician_user_id)

    @api.depends('code', 'company_id', 'website_id', 'printed_url')
    def _compute_url(self):
        for point in self:
            point.url = f'{point._get_address()}/issue/{point.code}'
            point.is_local = _is_local(point.url)
            point.needs_reprint = bool(point.printed_url) and point.printed_url != point.url

    def _search_needs_reprint(self, operator, value):
        if operator not in ('=', '!=', 'in', 'not in'):
            return NotImplemented
        wanted = bool(value) if operator in ('=', '!=') else True in value
        wanted = wanted == (operator in ('=', 'in'))
        points = self.with_context(active_test=False).search([('printed_url', '!=', False)])
        return [('id', 'in' if wanted else 'not in', points.filtered('needs_reprint').ids)]

    @api.depends('url')
    def _compute_qr_image(self):
        for point in self:
            point.qr_image = BinaryBytes(point._get_qr_png())

    @api.depends('report_ids.status', 'report_ids.hours_to_solve')
    def _compute_statistics(self):
        Report = self.env['myndaris.qr.report']
        counts = {point.id: count for point, count in Report._read_group(
            [('point_id', 'in', self.ids)], ['point_id'], ['__count'])}
        pending = {point.id: count for point, count in Report._read_group(
            [('point_id', 'in', self.ids), ('status', 'in', ('received', 'in_progress')), ('me_too', '=', False)],
            ['point_id'], ['__count'])}
        hours = {point.id: average for point, average in Report._read_group(
            [('point_id', 'in', self.ids), ('status', '=', 'solved'), ('me_too', '=', False)],
            ['point_id'], ['hours_to_solve:avg'])}
        for point in self:
            point.report_count = counts.get(point.id, 0)
            point.open_count = pending.get(point.id, 0)
            point.average_hours = hours.get(point.id, 0.0)

    @api.depends('refused_on')
    def _compute_was_refused(self):
        limit = fields.Datetime.now() - timedelta(days=REFUSED_NOTICE_DAYS)
        for point in self:
            point.was_refused = bool(point.refused_on) and point.refused_on > limit

    # === CONSTRAINTS AND CRUD === #

    @api.constrains('opening', 'open_from')
    def _check_open_from(self):
        if any(point.opening == 'from' and not point.open_from for point in self):
            raise ValidationError(self.env._("Choose the date from which the problems can be reported."))

    @api.onchange('equipment_id')
    def _onchange_equipment_id(self):
        if self.equipment_id and not self.name:
            self.name = self.equipment_id.name

    @api.ondelete(at_uninstall=False)
    def _unlink_except_with_reports(self):
        if self.sudo().report_ids:
            raise UserError(self.env._(
                "Some of these places already have problem reports. Archive them instead: their QR codes stop working "
                "and the history is kept."))

    # === ACTIONS === #

    def action_open_page(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': f'/issue/{self.code}', 'target': 'new'}

    def action_new_code(self):
        for point in self:
            point.write({'code': self._new_code(), 'refused_on': False, 'refused_reason': False})

    def action_print_labels(self):
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_qr_report.action_print_labels')
        action['context'] = {'default_point_ids': self.ids}
        return action

    def action_view_reports(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_qr_report.action_problem_report')
        action['domain'] = [('point_id', '=', self.id)]
        action['context'] = {}
        return action

    # === HELPERS === #

    @api.model
    def _new_code(self):
        return secrets.token_urlsafe(16)

    @api.model
    def _find_by_code(self, code):
        if not re.fullmatch(r'[\w-]{%d}' % CODE_LENGTH, code or '', re.ASCII):
            return self.browse()
        return self.search([('code', '=', code)], limit=1)

    def _get_address(self):
        """Address of the website, without the final slash, that goes inside the QR code."""
        self.ensure_one()
        # sudo: the people who print the labels may not have access to the websites.
        point = self.sudo()
        website = point.website_id or self.env['website'].sudo().search(
            [('company_id', '=', point.company_id.id)], limit=1)
        return website.get_base_url().rstrip('/')

    def _get_qr_png(self):
        self.ensure_one()
        return self.env['ir.actions.report'].barcode(
            'QR', self.url, width=600, height=600, barBorder=0, barLevel='M')

    def _is_open(self):
        self.ensure_one()
        return self.opening == 'open' or (
            self.opening == 'from' and self.open_from <= fields.Date.context_today(self))

    def _asks_contact(self):
        self.ensure_one()
        if self.contact_mode == 'settings':
            return self.company_id.myndaris_qr_contact
        return self.contact_mode == 'yes'

    def _get_emergency_text(self):
        self.ensure_one()
        company = self.company_id
        if self.emergency_text or not company.myndaris_qr_emergency:
            return self.emergency_text
        return company.myndaris_qr_emergency_text or company.myndaris_qr_emergency_default

    def _get_open_requests(self):
        """Return the requests of this place that nobody has finished yet, the newest first."""
        self.ensure_one()
        Request = self.env['maintenance.request']
        return Request.search([('myndaris_qr_point_id', '=', self.id), *Request._get_myndaris_qr_open_domain()])

    def _get_reported_options(self):
        """Return the quick options that somebody has already reported, each with its open request."""
        reported = {}
        for request in self._get_open_requests():
            option = request.myndaris_qr_report_ids.filtered(lambda report: not report.me_too).option_id[:1]
            if option:
                reported[option] = request
        return reported

    def _get_refusal(self, visitor_hash, network_hash, email=None):
        """Return the reason not to accept one more report, a key of ``refused_reason``, or ``False``."""
        self.ensure_one()
        Report, WrongFile = self.env['myndaris.qr.report'], self.env['myndaris.qr.wrong.file']
        now = fields.Datetime.now()
        last_hour = [('create_date', '>', now - timedelta(hours=1))]
        last_day = [('create_date', '>', now - timedelta(days=1))]
        # A new code starts again from zero: the place is open at once for everybody else.
        here = [('point_id', '=', self.id), ('point_code', '=', self.code)]
        company = [('company_id', '=', self.company_id.id)]
        visitor, network = [('visitor_hash', '=', visitor_hash)], [('network_hash', '=', network_hash)]
        limits = [
            ('visitor', Report, last_hour + here + visitor, MAX_VISITOR_POINT_HOUR),
            ('visitor', Report, last_day + visitor, MAX_VISITOR_DAY),
            ('visitor', WrongFile, last_hour + visitor, MAX_VISITOR_WRONG_FILES_HOUR),
            ('network', Report, last_hour + here + network, MAX_NETWORK_POINT_HOUR),
            ('network', Report, last_day + company + network, self.company_id.myndaris_qr_network_day),
            ('network', WrongFile, last_hour + network, MAX_NETWORK_WRONG_FILES_HOUR),
            ('place', Report, last_hour + here, MAX_POINT_HOUR),
        ]
        if email:
            limits.append(('email', Report, last_day + [('contact_email', '=', email)], MAX_EMAIL_DAY))
        return next((
            reason for reason, model, domain, maximum in limits if model.search_count(domain) >= maximum), False)

    def _note_refusal(self, reason):
        """Tell the company, in the place and in the log, that reports are being refused. Once an hour is enough."""
        self.ensure_one()
        now = fields.Datetime.now()
        is_recent = self.refused_on and self.refused_on > now - timedelta(hours=1)
        # A limit that affects many people is more important than one phone that insists.
        if is_recent and reason in (self.refused_reason, 'visitor'):
            return
        _logger.warning(
            "Problem reports refused in the place '%s' (id %s): %s. If Odoo is behind a proxy, check proxy_mode: "
            "without it, all the visitors seem to share one connection.", self.name, self.id, reason)
        self.write({'refused_on': now, 'refused_reason': reason})

    def _receive_report(self, option, values, photos=()):
        """Save what a visitor has sent and create the maintenance request, or join the open one.

        :param option: quick option chosen, or an empty record for anything else
        :param dict values: values of the report, already checked
        :param photos: JPEG files, already cleaned
        """
        self.ensure_one()
        company = self.company_id
        # The system creates the request: visitors have no access, and they must not appear as authors.
        point = self.with_env(self.env(user=SUPERUSER_ID, su=True, context={
            'lang': company.partner_id.lang or self.env.lang,
            'tz': company.partner_id.tz,
            'allowed_company_ids': company.ids,
            'mail_auto_subscribe_no_notify': True,
        }))
        # Two people who report at the same moment change the same row: the second one waits and is
        # processed again, so it finds the request of the first one.
        point.last_report_on = fields.Datetime.now()
        point.flush_recordset(['last_report_on'])
        Report = point.env['myndaris.qr.report']
        repeated = Report.search([
            ('point_id', '=', point.id), ('submission_key', '=', values['submission_key'])], limit=1)
        if repeated:
            return repeated

        option = option.with_env(point.env)
        problem = option.name or point.env._("Another problem")
        request = point._get_reported_options().get(option) if option else None
        me_too = bool(request)
        if not request:
            request = point.env['maintenance.request'].create(
                point._prepare_request_values(option, problem))
        report = Report.create({
            **values,
            'point_id': point.id,
            'point_code': point.code,
            'request_id': request.id,
            'option_id': option.id,
            'problem': problem,
            'me_too': me_too,
        })
        report._add_photos(photos)
        if not me_too or report._has_news():
            request._notify_myndaris_qr_team(is_repeated=me_too)
        else:
            request.message_post(body=point.env._(
                "This also happens to somebody else. People who have reported it with the QR code: %s",
                len(request.myndaris_qr_report_ids)))
        return report

    def _prepare_request_values(self, option, problem):
        self.ensure_one()
        return {
            'name': self.env._("%(place)s: %(problem)s", place=self.name, problem=problem),
            'company_id': self.company_id.id,
            'equipment_id': self.equipment_id.id,
            'maintenance_team_id': self.maintenance_team_id.id,
            'maintenance_type': 'corrective',
            'priority': option.priority or '1',
            'owner_user_id': False,
            'myndaris_qr_point_id': self.id,
        }

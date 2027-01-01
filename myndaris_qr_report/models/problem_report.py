import io
import logging
import secrets
from datetime import timedelta

from markupsafe import Markup
from PIL import Image, ImageOps

from odoo import api, fields, models
from odoo.tools import BinaryBytes

_logger = logging.getLogger(__name__)

PHOTO_SIZE = (1600, 1600)
# A photo of this size still fits in the memory of a small server: JPEG files are reduced while they are read.
MAX_PIXELS = {'JPEG': 120_000_000, 'PNG': 25_000_000}
# Open reports are not kept for ever either.
MAX_OPEN_DAYS = 365


def open_photo(data):
    """Return the photo without reading its pixels yet, or ``None`` if the file is not an accepted photo."""
    try:
        image = Image.open(io.BytesIO(data), formats=list(MAX_PIXELS))
        # Some phones write JPEG files with two pictures inside, which have another name here: MPO.
        max_pixels = MAX_PIXELS.get(image.format, MAX_PIXELS['JPEG'])
        return image if image.width * image.height <= max_pixels else None
    except Exception:  # Files of strangers can fail in any way: none of them is a photo.
        return None


def clean_photo(image):
    """Return the photo as a new JPEG, or ``None`` if the file is damaged.

    The picture is drawn again, so the place where it was taken and anything else hidden in the file is lost.
    """
    try:
        image.draft('RGB', PHOTO_SIZE)
        try:
            image = ImageOps.exif_transpose(image)
        except Exception:  # Without readable data about the camera, the photo stays as it is.
            _logger.info("The turn of a photo could not be read")
        image.thumbnail(PHOTO_SIZE)
        image = image.convert('RGBA')
        photo = Image.new('RGB', image.size, 'white')
        photo.paste(image, mask=image.getchannel('A'))
        output = io.BytesIO()
        photo.save(output, 'JPEG', quality=82, optimize=True)
        return output.getvalue()
    except Exception:  # As above.
        return None


class MyndarisQrReport(models.Model):
    _name = 'myndaris.qr.report'
    _description = "Problem Report"
    _order = 'create_date desc, id desc'
    _rec_name = 'problem'

    point_id = fields.Many2one(
        comodel_name='myndaris.qr.point', string="Place", required=True, readonly=True, index=True,
        ondelete='cascade')
    request_id = fields.Many2one(
        comodel_name='maintenance.request', string="Maintenance Request", required=True, readonly=True, index=True,
        ondelete='cascade')
    company_id = fields.Many2one(related='point_id.company_id', store=True, index=True)
    kind_id = fields.Many2one(related='point_id.kind_id', store=True)
    equipment_id = fields.Many2one(related='request_id.equipment_id', store=True)
    option_id = fields.Many2one(
        comodel_name='myndaris.qr.option', string="Quick Option", readonly=True, ondelete='set null')
    problem = fields.Char(required=True, readonly=True)
    me_too = fields.Boolean(
        string="It Happens to Me Too", readonly=True,
        help="The problem was already reported, and this person has joined the same maintenance request.")
    details = fields.Text(readonly=True)
    photo_ids = fields.Many2many(
        comodel_name='ir.attachment', relation='myndaris_qr_report_photo_rel', string="Photos", readonly=True)
    photo_preview = fields.Html(string="Photo Preview", compute='_compute_photo_preview', sanitize=False)
    contact_name = fields.Char(string="Name", readonly=True)
    contact_phone = fields.Char(string="Phone", readonly=True)
    contact_email = fields.Char(string="Email", readonly=True, index='btree_not_null')
    lang = fields.Char(string="Language", readonly=True)

    status = fields.Selection(
        selection=[
            ('received', "Received"),
            ('in_progress', "In progress"),
            ('solved', "Solved"),
            ('closed', "Closed"),
        ],
        compute='_compute_status', store=True)
    closed_on = fields.Datetime(string="Finished On", readonly=True)
    hours_to_solve = fields.Float(
        string="Hours Until Solved", compute='_compute_hours_to_solve', store=True, aggregator='avg')
    mail_sent_on = fields.Datetime(string="Told by Email On", readonly=True)
    is_cleaned = fields.Boolean(string="Personal Data Deleted", readonly=True)

    token = fields.Char(
        required=True, readonly=True, copy=False, index=True, default=lambda self: secrets.token_urlsafe(24))
    submission_key = fields.Char(readonly=True, copy=False)
    point_code = fields.Char(
        string="Code Used", readonly=True, copy=False, exportable=False, groups='base.group_system')
    visitor_hash = fields.Char(
        string="Phone Mark", readonly=True, copy=False, index='btree_not_null', groups='base.group_system')
    network_hash = fields.Char(
        string="Connection Mark", readonly=True, copy=False, index='btree_not_null', groups='base.group_system')

    _unique_token = models.Constraint('UNIQUE(token)', "Each problem report needs its own private link.")

    # === COMPUTE === #

    @api.depends(lambda self: [
        f'request_id.{field}' for field in self.env['maintenance.request']._get_myndaris_qr_status_fields()])
    def _compute_status(self):
        for report in self:
            report.status = report.request_id._get_myndaris_qr_status()

    @api.depends('status', 'closed_on', 'me_too')
    def _compute_hours_to_solve(self):
        for report in self:
            hours = 0.0
            if report.status == 'solved' and report.closed_on and not report.me_too:
                hours = (report.closed_on - report.create_date).total_seconds() / 3600
            report.hours_to_solve = hours

    @api.depends('photo_ids')
    def _compute_photo_preview(self):
        for report in self:
            report.photo_preview = Markup().join(
                Markup('<a href="/web/image/%(id)s" target="_blank" class="me-2"><img src="/web/image/%(id)s/240x180" '
                       'alt="%(alt)s" class="o_myndaris_qr_photo rounded border"/></a>')
                % {'id': photo.id, 'alt': self.env._("Photo %s", number)}
                for number, photo in enumerate(report.photo_ids.sorted('id'), start=1))

    # === CRUD === #

    @api.ondelete(at_uninstall=False)
    def _unlink_photos(self):
        # sudo: as in _delete_personal_data. The photos belong to the request and would stay there.
        self.sudo().photo_ids.unlink()

    # === ACTIONS === #

    def action_open_request(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'maintenance.request',
            'res_id': self.request_id.id,
            'view_mode': 'form',
        }

    def action_open_status_page(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': self._get_status_path(), 'target': 'new'}

    def action_delete_personal_data(self):
        self.check_access('write')
        self._delete_personal_data()

    # === HELPERS === #

    @api.model
    def _find_by_token(self, token):
        if not token or len(token) != 32:
            return self.browse()
        return self.search([('token', '=', token)], limit=1)

    def _get_status_path(self):
        self.ensure_one()
        return f'/issue/status/{self.token}'

    def _get_status_url(self):
        return self.point_id._get_address() + self._get_status_path()

    def _uses_current_code(self):
        """Whether the person scanned the code that the place has now. The others must not see the new one."""
        self.ensure_one()
        return self.point_code == self.point_id.code

    def _has_news(self):
        """Whether the person has sent something that the team should read."""
        self.ensure_one()
        return bool(self.details or self.photo_ids or self.contact_phone or self.contact_email)

    def _add_photos(self, photos):
        self.ensure_one()
        self.photo_ids = self.env['ir.attachment'].create([{
            'name': self.env._("Photo %(number)s of the report %(report)s.jpg", number=number, report=self.id),
            'raw': BinaryBytes(photo),
            'mimetype': 'image/jpeg',
            'res_model': 'maintenance.request',
            'res_id': self.request_id.id,
        } for number, photo in enumerate(photos, start=1)])

    def _on_status_changed(self, status):
        """Note the date and tell the people who left an email address."""
        if status not in ('solved', 'closed'):
            self.closed_on = False
            return
        self.closed_on = fields.Datetime.now()
        if status == 'solved':
            self._send_solved_email()

    def _send_solved_email(self):
        """Send one short email, without anything that the visitors have written."""
        template = self.env.ref('myndaris_qr_report.mail_template_solved', raise_if_not_found=False)
        if not template:
            return
        for report in self:
            if report.contact_email and not report.mail_sent_on:
                template.send_mail(report.id, email_layout_xmlid='mail.mail_notification_light')
                report.mail_sent_on = fields.Datetime.now()

    def _forget_contact(self):
        self.write({'contact_name': False, 'contact_phone': False, 'contact_email': False})

    def _delete_personal_data(self):
        """Delete everything that the person wrote or sent. The problem, the dates and the request stay."""
        # sudo: the photos can only be deleted by those who can edit the maintenance request.
        reports = self.sudo()
        reports.photo_ids.unlink()
        reports._forget_contact()
        reports.write({'details': False, 'visitor_hash': False, 'network_hash': False, 'is_cleaned': True})

    @api.model
    def _cron_delete_personal_data(self):
        now = fields.Datetime.now()
        # The phone and the connection are only remembered for the daily limits.
        self.search([
            ('create_date', '<', now - timedelta(days=2)),
            '|', ('visitor_hash', '!=', False), ('network_hash', '!=', False),
        ]).write({'visitor_hash': False, 'network_hash': False})
        for company in self.env['res.company'].search([('myndaris_qr_retention_days', '>', 0)]):
            days = company.myndaris_qr_retention_days
            self.search([
                ('company_id', '=', company.id),
                ('is_cleaned', '=', False),
                '|', ('closed_on', '<', now - timedelta(days=days)),
                '&', ('closed_on', '=', False), ('create_date', '<', now - timedelta(days=max(days, MAX_OPEN_DAYS))),
            ])._delete_personal_data()

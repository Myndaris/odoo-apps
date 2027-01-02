import io
import json
import logging
from base64 import b64decode

from babel.numbers import format_decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.misc import babel_locale_parse, get_lang
from odoo.tools.pdf import PdfFileReader
from odoo.tools.translate import html_translate

_logger = logging.getLogger(__name__)

MANAGER_GROUP = 'website.group_website_designer'
# In MB. The form of Odoo cannot send a bigger file with its default settings.
DEFAULT_MAX_SIZE = 90


class Flipbook(models.Model):
    _name = 'myndaris.flipbook'
    _description = "PDF Flipbook"
    _inherit = ['website.seo.metadata', 'website.published.multi.mixin', 'website.searchable.mixin']
    _order = 'sequence, id desc'

    name = fields.Char(string="Title", required=True, translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    summary = fields.Text(
        string="Short Description", translate=True,
        help="One or two sentences. They are shown with the flipbook and in the results of the search engines.")
    content = fields.Html(
        string="Text under the Book", translate=html_translate, sanitize_overridable=True, sanitize_attributes=False,
        sanitize_form=False, copy=False,
        help="Optional. Search engines cannot read the pages of the book as well as a text written here. You can also "
             "write it in the website editor.")

    # Only those who manage the flipbooks read the files. Visitors get them from the controller, which checks that the
    # flipbook is published on their website.
    pdf = fields.Binary(string="PDF File", required=True, attachment=True, groups=MANAGER_GROUP)
    pdf_name = fields.Char(string="File Name")
    pdf_size = fields.Integer(string="Size (bytes)", readonly=True)
    page_count = fields.Integer(string="Pages", readonly=True)
    max_size = fields.Integer(
        compute='_compute_max_size', default=lambda self: self._get_max_size(), export_string_translation=False)
    first_page = fields.Image(
        max_width=1024, max_height=1024, groups=MANAGER_GROUP,
        help="Image of the first page. The browser draws it when the PDF is uploaded.")
    cover = fields.Image(
        string="Another Cover", max_width=1024, max_height=1024, groups=MANAGER_GROUP,
        help="Leave it empty to show the first page of the PDF.")

    page_layout = fields.Selection([
        ('auto', "Automatic"),
        ('double', "Two pages, like a book"),
        ('single', "One page"),
    ], string="Pages on a Computer", required=True, default='auto',
        help="Automatic shows two pages, or only one if they are wider than tall, such as the ones of a presentation. "
             "Phones always show one page.")
    background = fields.Selection(
        [('light', "Light"), ('dark', "Dark")], string="Background", required=True, default='light')
    right_to_left = fields.Boolean(
        string="Read from Right to Left", help="For books in Arabic or Hebrew, and for manga.")
    show_download = fields.Boolean(
        string="Download Button", default=True,
        help="Without the button, the book still has a small link to open the PDF, for the visitors who cannot use the "
             "viewer. Anybody who can read a flipbook can also save its file.")

    visit_ids = fields.One2many('myndaris.flipbook.visit', 'flipbook_id', string="Visits per Day")
    visit_count = fields.Integer(string="Visits", compute='_compute_visit_count')
    page_link = fields.Char(
        string="Link to the Flipbook", compute='_compute_page_link',
        help="For your emails, your social networks or a QR code. Add #page=5 to open it on page 5.")

    # === COMPUTES === #

    @api.depends('visit_ids.count')
    def _compute_visit_count(self):
        counts = dict(self.env['myndaris.flipbook.visit']._read_group(
            [('flipbook_id', 'in', self.ids)], ['flipbook_id'], ['count:sum']))
        for flipbook in self:
            flipbook.visit_count = counts.get(flipbook, 0)

    @api.depends('name', 'website_id')
    def _compute_website_url(self):
        """ The name is in the default language of the website, so that the address is the same in all of them. """
        super()._compute_website_url()
        for flipbook in self:
            if flipbook.id:
                website = flipbook.website_id or self.env['website'].get_current_website()
                name = flipbook.with_context(lang=website.default_lang_id.code).name
                flipbook.website_url = f"/flipbook/{self.env['ir.http']._slug((flipbook.id, name))}"

    @api.depends('name', 'website_id')
    def _compute_page_link(self):
        for flipbook in self:
            # While the flipbook is being edited, its address is still the one that is saved.
            saved = flipbook._origin
            flipbook.page_link = saved.get_base_url() + saved.website_url if saved else False

    def _compute_max_size(self):
        """ The form refuses the files that are too big before sending them. """
        self.max_size = self._get_max_size()

    # === CRUD === #

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._add_file_values(vals) for vals in vals_list])

    def write(self, vals):
        if 'active' in vals and not vals['active']:
            vals = {**vals, 'is_published': False}  # Its address must stop working too.
        return super().write(self._add_file_values(vals))

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if 'name' not in (default or {}):
            for flipbook, vals in zip(self, vals_list):
                vals['name'] = self.env._("%s (copy)", flipbook.name)
        return vals_list

    # === ACTIONS === #

    def action_view_visits(self):
        self.ensure_one()
        return {
            **self.env['ir.actions.act_window']._for_xml_id('myndaris_flipbook.flipbook_visit_action'),
            'domain': [('flipbook_id', '=', self.id)],
            'context': {},
        }

    # === FILE === #

    @api.model
    def _get_max_size(self):
        """ Return the size in MB of the biggest PDF that can be uploaded. """
        size = self.env['ir.config_parameter'].sudo().get_param('myndaris_flipbook.max_file_size') or ''
        return int(size) if size.isdecimal() and int(size) else DEFAULT_MAX_SIZE

    @api.model
    def _decode_file(self, value):
        """ Return the bytes of the value that is being saved in a file field. """
        return b64decode(value)

    def _add_file_values(self, vals):
        """ Check the PDF that is going to be saved, and add what is shown about it. It is done here and not in a
        computed field, so that the form does not send the whole file twice. """
        if not vals.get('pdf'):
            return vals
        data = self._decode_file(vals['pdf'])
        max_size = self._get_max_size()
        if len(data) > max_size * 1024 ** 2:
            raise ValidationError(self.env._(
                "This PDF is too big: it has %(size)s and the limit is %(limit)s MB. Export it again with smaller "
                "images, or change the limit in Website > Configuration > Settings > PDF Flipbooks.",
                size=self._format_size(len(data)), limit=max_size))
        # Some programs write a few characters before the mark of the PDF files.
        if b'%PDF-' not in data[:1024]:
            raise ValidationError(self.env._("This file is not a PDF. Export your document as PDF and upload it again."))
        # Without a new image, the one of the first page of the former file is not valid any more.
        return {'first_page': False, **vals, 'pdf_size': len(data), 'page_count': self._count_pages(data)}

    def _count_pages(self, data):
        """ Return the number of pages, or 0 if this library cannot read a PDF that may open well in a browser. """
        try:
            reader = PdfFileReader(io.BytesIO(data), strict=False)
            is_locked = reader.isEncrypted and not reader.decrypt('')
            pages = 0 if is_locked else len(reader.pages)
        except Exception as error:  # noqa: BLE001 - there is no end to what a damaged file can cause
            _logger.warning("The pages of the PDF of a flipbook could not be counted: %r", error)
            return 0
        if is_locked:
            raise ValidationError(self.env._(
                "This PDF asks for a password, and your visitors could not open it. Save it without the password and "
                "upload it again."))
        return pages

    def _format_size(self, size):
        """ Return the size of a file as people write it: 850 KB, 4.2 MB. """
        value, unit = (size / 1024 ** 2, 'MB') if size >= 1000 * 1024 else (size / 1024, 'KB')
        number = format_decimal(
            max(value, 1), format='0.#' if unit == 'MB' and value < 10 else '0',
            locale=babel_locale_parse(get_lang(self.env).code))
        return f'{number} {unit}'

    # === WEBSITE === #

    def _get_cover_field(self):
        """ Return the name of the field with the image of the cover, if there is one. """
        self.ensure_one()
        return next((name for name in ('cover', 'first_page') if self[name]), None)

    def _get_public_values(self):
        """ Return what the pages and the block show of each flipbook. It is called as the superuser. """
        IrHttp = self.env['ir.http']
        values = []
        for flipbook in self:
            # The address changes with the file and the cover, so that browsers can keep them.
            version = f'v={flipbook.write_date:%y%m%d%H%M%S}'
            path = f'/flipbook/{flipbook.id}'
            url = IrHttp._url_for(flipbook.website_url)
            pdf_url = f'{path}/pdf?{version}'
            values.append({
                'flipbook': flipbook,
                'url': url,
                'pdf_url': pdf_url,
                'download_url': f'{pdf_url}&download=1' if flipbook.show_download else None,
                'cover_url': f'{path}/cover?{version}' if flipbook._get_cover_field() else None,
                'size': flipbook._format_size(flipbook.pdf_size),
                'options': json.dumps({
                    'pdf': pdf_url,
                    'size': flipbook.pdf_size,
                    'link': url,
                    'visit': f'{path}/visit',
                    'layout': flipbook.page_layout,
                    'rtl': flipbook.right_to_left,
                    'labels': {
                        'page': self.env._("Page %(page)s", page='{page}'),
                        'status': self.env._("Page %(page)s of %(total)s", page='{page}', total='{total}'),
                        'copied': self.env._("Link copied"),
                        'copy': self.env._("Copy this link:"),
                        'problem': self.env._(
                            "This page could not be loaded. Turn the page and come back to try again."),
                    },
                }),
            })
        return values

    def _default_website_meta(self):
        res = super()._default_website_meta()
        opengraph, twitter = res['default_opengraph'], res['default_twitter']
        opengraph['og:type'] = 'article'
        opengraph['og:title'] = twitter['twitter:title'] = self.name
        if self.summary:
            opengraph['og:description'] = twitter['twitter:description'] = self.summary
            res['default_meta_description'] = self.summary
        if self.sudo()._get_cover_field():
            opengraph['og:image'] = twitter['twitter:image'] = f'/flipbook/{self.id}/cover'
        return res

    @api.model
    def _search_get_detail(self, website, order, options):
        """ Let the search of the whole website find the published flipbooks. """
        search_fields = ['name']
        fetch_fields = ['name', 'website_url']
        mapping = {
            'name': {'name': 'name', 'type': 'text', 'match': True},
            'website_url': {'name': 'website_url', 'type': 'text', 'truncate': False},
        }
        if options['displayDescription']:
            search_fields.append('summary')
            fetch_fields.append('summary')
            mapping['description'] = {'name': 'summary', 'type': 'text', 'match': True}
        return {
            'model': self._name,
            'base_domain': [website._get_myndaris_flipbook_domain()],
            # The visitors have no access to the flipbooks: the domain has all the rules.
            'requires_sudo': True,
            'search_fields': search_fields,
            'fetch_fields': fetch_fields,
            'mapping': mapping,
            'icon': 'fa-book',
        }

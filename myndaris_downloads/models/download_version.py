from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools import EXTENSION_TYPES, FILE_TYPES, clean_filename, format_size, get_extension


class DownloadVersion(models.Model):
    """ A file of a document. It is another model, without any access for visitors, because Odoo gives every file field
    of a published record to anybody who knows its number. """
    _name = 'myndaris.download.version'
    _description = "Document Version"
    _order = 'id desc'

    document_id = fields.Many2one('myndaris.download', string="Document", required=True, ondelete='cascade', index=True)
    name = fields.Char(string="Version", help="For example: 2.1 or 2027. Leave it empty if you do not number them.")
    date = fields.Date(
        required=True, default=fields.Date.context_today, help="Visitors see it as the date of the document.")
    file = fields.Binary(required=True, attachment=True)
    filename = fields.Char(string="File Name", required=True)
    file_type = fields.Selection(FILE_TYPES, string="Type", compute='_compute_file_type', store=True)
    file_size = fields.Integer(string="Size (bytes)", compute='_compute_file_size', store=True)
    size = fields.Char(compute='_compute_size')
    notes = fields.Text(string="What Is New", translate=True, help="Visitors see it next to the version.")
    is_current = fields.Boolean(string="Current", compute='_compute_is_current')

    @api.depends('filename')
    def _compute_file_type(self):
        for version in self:
            version.file_type = EXTENSION_TYPES.get(get_extension(version.filename), 'other')

    @api.depends('file')
    def _compute_file_size(self):
        # sudo: the files of the fields are attachments that only the system reads directly.
        attachments = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', self._name), ('res_field', '=', 'file'), ('res_id', 'in', self.ids)])
        sizes = {attachment.res_id: attachment.file_size for attachment in attachments}
        for version in self:
            version.file_size = sizes.get(version.id, 0)

    @api.depends('file_size')
    def _compute_size(self):
        for version in self:
            version.size = format_size(self.env, version.file_size) if version.file_size else False

    @api.depends('document_id.version_id')
    def _compute_is_current(self):
        for version in self:
            version.is_current = version.document_id.version_id == version

    @api.depends('name', 'filename')
    def _compute_display_name(self):
        for version in self:
            version.display_name = version.name or version.filename

    @api.constrains('file', 'filename')
    def _check_file(self):
        extensions, max_size = self.env['myndaris.download']._get_file_limits()
        for version in self:
            extension = get_extension(version.filename)
            if extension not in extensions:
                raise ValidationError(self.env._(
                    'Files of this type are not allowed: "%(filename)s". You can add the extension in Website > '
                    'Configuration > Settings > Downloads Page.', filename=version.filename))
            if not version.file_size:
                raise ValidationError(self.env._("This file is empty: %s", version.filename))
            if version.file_size > max_size:
                raise ValidationError(self.env._(
                    'This file is too big: "%(filename)s". The limit is %(size)s MB, and it can be changed in '
                    'Website > Configuration > Settings > Downloads Page.',
                    filename=version.filename, size=max_size // 1024 ** 2))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals['filename'] = clean_filename(vals.get('filename'))
        # Odoo makes the big photos smaller, and here the file has to be exactly the one that was uploaded.
        versions = super(DownloadVersion, self.with_context(image_no_postprocess=True)).create(vals_list)
        for version in versions:
            version.document_id.version_id = version
        return versions.with_env(self.env)

    def write(self, vals):
        if 'filename' in vals:
            vals = {**vals, 'filename': clean_filename(vals['filename'])}
        return super(DownloadVersion, self.with_context(image_no_postprocess=True)).write(vals)

    def unlink(self):
        documents = self.document_id
        res = super().unlink()
        for document in documents.exists():
            if not document.version_id:
                document.version_id = document.version_ids[:1]
        return res

    def action_make_current(self):
        """ Go back to another version, for example because the last one has a mistake. """
        self.ensure_one()
        self.document_id.version_id = self

from odoo import _, http
from odoo.exceptions import UserError
from odoo.http import request
from odoo.tools import BinaryBytes

from ..tools import clean_filename, split_filename


class DownloadsUpload(http.Controller):

    @http.route('/myndaris_downloads/upload', type='http', auth='user', methods=['POST'])
    def myndaris_downloads_upload(self, category_id='', **kwargs):
        """ Create a document, not published yet, for each file that is dropped on the list. """
        Download = request.env['myndaris.download']
        Download.check_access('create')
        max_size = Download._get_file_limits()[1]
        category = request.env['myndaris.download.category'].browse(
            int(category_id) if category_id.isdecimal() else []).exists()
        errors = []
        created = 0
        for upload in request.httprequest.files.getlist('ufile'):
            filename = clean_filename(upload.filename)
            title, version = split_filename(filename)
            try:
                with request.env.cr.savepoint():
                    # A little more than the limit is enough to know that the file is too big.
                    data = upload.read(max_size + 1)
                    Download.create({
                        'name': title,
                        'category_id': category.id,
                        'version_ids': [(0, 0, {
                            'name': version,
                            'filename': filename,
                            'file': BinaryBytes(data),
                        })],
                    })
                    created += 1
            except UserError as error:
                errors.append(str(error))
        if not created and not errors:
            errors.append(_("No file has arrived. Please try again."))
        return request.make_json_response({'created': created, 'errors': errors})

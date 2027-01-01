from odoo import api, fields, models


class DownloadCount(models.Model):
    """ Only the totals are saved: nothing about who downloads, nor the time. """
    _name = 'myndaris.download.count'
    _description = "Downloads per Day"
    _order = 'date desc, id desc'
    _rec_name = 'document_id'
    _log_access = False

    document_id = fields.Many2one('myndaris.download', string="Document", required=True, ondelete='cascade', index=True)
    category_id = fields.Many2one(related='document_id.category_id', store=True)
    date = fields.Date(required=True, index=True)
    count = fields.Integer(string="Downloads", required=True)

    @api.model
    def _add_one(self, document, date):
        """ Count one download, always in a new row: if all the visitors changed the same total, those who download at
        the same time would wait for each other, and some would receive an error instead of the file. """
        self.create({'document_id': document.id, 'date': date, 'count': 1})

    @api.autovacuum
    def _gc_join_totals(self):
        """ Leave only one row with the total of each document and day. """
        groups = self._read_group(
            [], ['document_id', 'date:day'], ['count:sum', 'id:recordset'], having=[('__count', '>', 1)])
        for _document, _date, total, rows in groups:
            rows[0].count = total
            rows[1:].unlink()

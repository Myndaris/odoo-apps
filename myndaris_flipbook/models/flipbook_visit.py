from odoo import api, fields, models


class FlipbookVisit(models.Model):
    """ Only the totals are saved: nothing about who reads the flipbook, nor the time. """
    _name = 'myndaris.flipbook.visit'
    _description = "Flipbook Visits per Day"
    _order = 'date desc, id desc'
    _rec_name = 'flipbook_id'
    _log_access = False

    flipbook_id = fields.Many2one(
        'myndaris.flipbook', string="Flipbook", required=True, ondelete='cascade', index=True)
    date = fields.Date(required=True, index=True)
    count = fields.Integer(string="Visits", required=True)

    @api.model
    def _add_one(self, flipbook, date):
        """ Count one visit, always in a new row: if all the visitors changed the same total, those who arrive at the
        same time would wait for each other. """
        self.create({'flipbook_id': flipbook.id, 'date': date, 'count': 1})

    @api.autovacuum
    def _gc_join_totals(self):
        """ Leave only one row with the total of each flipbook and day. """
        groups = self._read_group(
            [], ['flipbook_id', 'date:day'], ['count:sum', 'id:recordset'], having=[('__count', '>', 1)])
        for _flipbook, _date, total, rows in groups:
            rows[0].count = total
            rows[1:].unlink()

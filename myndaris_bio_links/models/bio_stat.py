import random

from psycopg2.errors import SerializationFailure

from odoo import api, fields, models
from odoo.tools import SQL

# Lines that can share the total of a day, and how many of them are tried for each visit.
COUNTERS = 16
COUNT_TRIES = 4


class BioStat(models.Model):
    """ One line per day with the views of a page, and one more per day and link with its clicks.

    They are only totals: nothing about the visitor is stored. When many visitors come at the same time,
    the total of the day is shared between several lines with a different counter.
    """
    _name = 'myndaris.bio.stat'
    _description = "Bio Links Statistics"
    _order = 'date desc, id desc'
    _rec_name = 'date'
    _log_access = False

    page_id = fields.Many2one(
        'myndaris.bio.page', string="Page", required=True, readonly=True, ondelete='cascade')
    link_id = fields.Many2one(
        'myndaris.bio.link', string="Button", readonly=True, ondelete='cascade', index='btree_not_null')
    kind = fields.Selection([('view', "Views"), ('click', "Clicks")], string="Type", required=True, readonly=True)
    date = fields.Date(required=True, readonly=True)
    total = fields.Integer(required=True, readonly=True)
    # Without access: it is not useful in the reports, that add up the lines.
    counter = fields.Integer(required=True, readonly=True, default=0, groups=fields.NO_ACCESS)

    def init(self):
        self.env.cr.execute(SQL(
            "CREATE UNIQUE INDEX IF NOT EXISTS myndaris_bio_stat_day_uniq "
            "ON myndaris_bio_stat (page_id, date, COALESCE(link_id, 0), counter)"))

    @api.model
    def _count(self, page, link=None):
        """ Add a view of the page, or a click on one of its links. Return whether it has been counted.

        The database rejects a change on a line that another visitor has changed since the request began.
        Odoo would then sleep and repeat the request, which holds up the server when many visitors come at
        once. Here the visit is added to another line of the same day, and lost if none of them is free.
        """
        for counter in (0, *random.sample(range(1, COUNTERS), COUNT_TRIES - 1)):
            try:
                with self.env.cr.savepoint(flush=False):
                    self._add_one(page, link, counter)
            except SerializationFailure:
                continue
            self.invalidate_model(['total'])
            return True
        return False

    @api.model
    def _add_one(self, page, link, counter):
        self.env.cr.execute(SQL(
            """
            INSERT INTO myndaris_bio_stat (page_id, link_id, kind, date, counter, total)
                 VALUES (%(page)s, %(link)s, %(kind)s, %(date)s, %(counter)s, 1)
            ON CONFLICT (page_id, date, COALESCE(link_id, 0), counter)
              DO UPDATE SET total = myndaris_bio_stat.total + 1
            """,
            page=page.id,
            link=link.id if link else None,
            kind='click' if link else 'view',
            date=page._get_today(),
            counter=counter,
        ), log_exceptions=False)

    @api.model
    def _get_recent_totals(self, domain, groupby):
        """ Return the totals of the last days, by the values of the fields in groupby. """
        start = self.env['myndaris.bio.page']._get_statistics_start()
        groups = self._read_group([('date', '>=', start), *domain], groupby, ['total:sum'])
        return {tuple(values): total for *values, total in groups}

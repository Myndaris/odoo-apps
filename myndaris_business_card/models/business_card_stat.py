import random

from psycopg2.errors import SerializationFailure

from odoo import api, fields, models
from odoo.tools import SQL

# Lines that can share the total of a day, and how many of them are tried for each visit.
COUNTERS = 16
COUNT_TRIES = 4


class BusinessCardStat(models.Model):
    """ One line per day with the visits of a card, and one more with the contacts saved from it.

    They are only totals: nothing about the visitor is stored. When many visitors come at the same time,
    the total of the day is shared between several lines with a different counter.
    """
    _name = 'myndaris.business.card.stat'
    _description = "Digital Business Card Statistics"
    _order = 'date desc, id desc'
    _rec_name = 'date'
    _log_access = False

    card_id = fields.Many2one(
        'myndaris.business.card', string="Card", required=True, readonly=True, ondelete='cascade')
    kind = fields.Selection(
        [('view', "Visits"), ('save', "Contacts saved")], string="Type", required=True, readonly=True)
    date = fields.Date(required=True, readonly=True)
    total = fields.Integer(required=True, readonly=True)
    # Without access: it is not useful in the reports, that add up the lines.
    counter = fields.Integer(required=True, readonly=True, default=0, groups=fields.NO_ACCESS)

    def init(self):
        self.env.cr.execute(SQL(
            "CREATE UNIQUE INDEX IF NOT EXISTS myndaris_business_card_stat_day_uniq "
            "ON myndaris_business_card_stat (card_id, date, kind, counter)"))

    @api.model
    def _count(self, card, kind):
        """ Add one to the total of the day.

        The database rejects a change on a line that another visitor has changed since the request began.
        Odoo would then sleep and repeat the request, which holds up the server when many visitors come at
        once. Here the visit is added to another line of the same day, and lost if none of them is free.
        """
        for counter in (0, *random.sample(range(1, COUNTERS), COUNT_TRIES - 1)):
            try:
                with self.env.cr.savepoint(flush=False):
                    self._add_one(card, kind, counter)
            except SerializationFailure:
                continue
            self.invalidate_model(['total'])
            return

    @api.model
    def _add_one(self, card, kind, counter):
        self.env.cr.execute(SQL(
            """
            INSERT INTO myndaris_business_card_stat (card_id, kind, date, counter, total)
                 VALUES (%(card)s, %(kind)s, %(date)s, %(counter)s, 1)
            ON CONFLICT (card_id, date, kind, counter)
              DO UPDATE SET total = myndaris_business_card_stat.total + 1
            """,
            card=card.id, kind=kind, date=card._get_today(), counter=counter,
        ), log_exceptions=False)

    @api.model
    def _get_recent_totals(self, cards):
        """ Return the totals of the last days of these cards, by card and type. """
        groups = self._read_group(
            [('date', '>=', cards._get_statistics_start()), ('card_id', 'in', cards.ids)],
            ['card_id', 'kind'], ['total:sum'])
        return {(card, kind): total for card, kind, total in groups}

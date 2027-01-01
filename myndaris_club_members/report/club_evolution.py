from odoo import fields, models
from odoo.tools import SQL


class ClubEvolution(models.Model):
    _name = 'myndaris.club.evolution'
    _description = "Evolution of the Members"
    _auto = False
    _order = 'date desc'
    _rec_name = 'member_id'
    _depends = {'myndaris.club.member': [
        'company_id', 'type_id', 'join_date', 'left_date', 'first_join_date', 'previous_left_date']}

    member_id = fields.Many2one(comodel_name='myndaris.club.member', readonly=True)
    company_id = fields.Many2one(comodel_name='res.company', readonly=True)
    type_id = fields.Many2one(comodel_name='myndaris.club.type', string="Membership Type", readonly=True)
    date = fields.Date(readonly=True)
    joined_count = fields.Integer(string="New Members", readonly=True)
    left_count = fields.Integer(string="Members Who Left", readonly=True)
    balance = fields.Integer(string="Members", readonly=True)

    @property
    def _table_sql(self):
        """One row when a member joins and another one when they leave, also the first time if they came back."""
        members = self.env['myndaris.club.member']._fields
        return SQL("""(
            SELECT id * 4 AS id, id AS member_id, company_id, type_id, join_date AS date,
                   1 AS joined_count, 0 AS left_count, 1 AS balance
              FROM myndaris_club_member
         UNION ALL
            SELECT id * 4 + 1 AS id, id AS member_id, company_id, type_id, left_date AS date,
                   0 AS joined_count, 1 AS left_count, -1 AS balance
              FROM myndaris_club_member
             WHERE left_date <= CURRENT_DATE
         UNION ALL
            SELECT id * 4 + 2 AS id, id AS member_id, company_id, type_id, first_join_date AS date,
                   1 AS joined_count, 0 AS left_count, 1 AS balance
              FROM myndaris_club_member
             WHERE first_join_date IS NOT NULL
         UNION ALL
            SELECT id * 4 + 3 AS id, id AS member_id, company_id, type_id, previous_left_date AS date,
                   0 AS joined_count, 1 AS left_count, -1 AS balance
              FROM myndaris_club_member
             WHERE previous_left_date IS NOT NULL
        )""", to_flush=[members[name] for name in self._depends['myndaris.club.member']])

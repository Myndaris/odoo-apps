from datetime import datetime, time, timedelta

from odoo import _, api, fields, models

# The mark that links a vote with a browser is of no use after the poll. It is kept for some days so
# that the visitors who come back to see the results find which answer was theirs.
MARK_DAYS_AFTER_CLOSING = 30


class MyndarisPollVote(models.Model):
    """ An anonymous vote. It never has the user, the contact or the internet address of the voter. """
    _name = 'myndaris.poll.vote'
    _description = "Poll Vote"
    _order = 'id desc'

    poll_id = fields.Many2one(
        'myndaris.poll', string="Poll", required=True, readonly=True, index=True, ondelete='cascade')
    option_ids = fields.Many2many(
        'myndaris.poll.option', 'myndaris_poll_vote_option_rel', 'vote_id', 'option_id',
        string="Answers", readonly=True)
    create_date = fields.Datetime("Voted on")
    mark_hash = fields.Char("Browser mark", readonly=True, copy=False, groups=fields.NO_ACCESS)
    device_key = fields.Char("Device code", readonly=True, copy=False, groups=fields.NO_ACCESS)
    connection_key = fields.Char(
        "Connection code", readonly=True, copy=False, groups=fields.NO_ACCESS)

    _mark_uniq = models.Constraint(
        'UNIQUE(poll_id, mark_hash)', "This browser has already voted in the poll.")
    _device_uniq = models.Constraint(
        'UNIQUE(poll_id, device_key)', "This device has already voted in the poll.")

    def _compute_display_name(self):
        for vote in self:
            vote.display_name = _("Vote %s", vote.id)

    @api.autovacuum
    def _gc_visitor_data(self):
        """ Delete the codes calculated from the connection the day after the vote, together with the
        secret used to calculate them, and the browser marks of the polls closed some time ago. """
        now = fields.Datetime.now()
        today = datetime.combine(now.date(), time.min)
        self.env['myndaris.poll']._forget_old_salt()
        self.search([
            ('create_date', '<', today),
            '|', ('device_key', '!=', False), ('connection_key', '!=', False),
        ]).write({'device_key': False, 'connection_key': False})
        self.search([
            ('mark_hash', '!=', False),
            ('poll_id.date_close', '<', now - timedelta(days=MARK_DAYS_AFTER_CLOSING)),
        ]).mark_hash = False

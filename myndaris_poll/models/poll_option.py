from odoo import _, api, fields, models
from odoo.exceptions import UserError


class MyndarisPollOption(models.Model):
    _name = 'myndaris.poll.option'
    _description = "Poll Answer"
    _order = 'sequence, id'

    poll_id = fields.Many2one('myndaris.poll', string="Poll", required=True, index=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    name = fields.Char("Answer", required=True, translate=True, copy=True)
    image = fields.Image("Picture", max_width=1024, max_height=1024)
    image_512 = fields.Image("Picture 512", related='image', max_width=512, max_height=512, store=True)
    vote_count = fields.Integer("Votes", compute='_compute_votes')
    percentage = fields.Integer("Percentage", compute='_compute_votes')

    @api.depends('poll_id.vote_ids.option_ids')
    def _compute_votes(self):
        self.vote_count = 0
        self.percentage = 0
        for poll in self.poll_id:
            _voters, results = poll._get_results()
            for option in self & poll.option_ids:
                option.vote_count, option.percentage = results[option.id]

    @api.ondelete(at_uninstall=False)
    def _unlink_except_voted(self):
        # sudo: the message does not depend on who can read the votes.
        if self.env['myndaris.poll.vote'].sudo().search_count([('option_ids', 'in', self.ids)], limit=1):
            raise UserError(_(
                "You cannot delete an answer that already has votes. Reset the votes of the poll first, "
                "or duplicate the poll."))

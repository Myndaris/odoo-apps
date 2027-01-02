from odoo import _, api, fields, models

from .data_update import get_responsible_domain


class DataUpdateCampaign(models.Model):
    _name = 'myndaris.data.update.campaign'
    _description = "Data Check Campaign"
    _order = 'id desc'

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, readonly=True, index=True,
        default=lambda self: self.env.company)
    user_id = fields.Many2one(
        'res.users', string="Responsible", domain=get_responsible_domain,
        default=lambda self: self.env.user)
    update_ids = fields.One2many('myndaris.data.update', 'campaign_id', string="Data Checks")
    total_count = fields.Integer(string="Contacts", compute='_compute_counts')
    sent_count = fields.Integer(string="Sent", compute='_compute_counts')
    opened_count = fields.Integer(string="Opened", compute='_compute_counts')
    confirmed_count = fields.Integer(string="Confirmed", compute='_compute_counts')
    changed_count = fields.Integer(string="With Changes", compute='_compute_counts')
    unanswered_count = fields.Integer(string="Not Answered", compute='_compute_counts')
    bounced_count = fields.Integer(string="Wrong Address", compute='_compute_counts')
    failed_count = fields.Integer(string="Not Sent", compute='_compute_counts')
    review_count = fields.Integer(string="To Review", compute='_compute_counts')
    answer_rate = fields.Float(string="Answers", compute='_compute_counts')

    @api.model
    def _get_count_domains(self):
        """What each number of the campaign counts."""
        return {
            'sent_count': [('date_sent', '!=', False)],
            'opened_count': [('date_opened', '!=', False)],
            'confirmed_count': [('state', '=', 'confirmed')],
            'changed_count': [('state', 'in', ('review', 'done'))],
            'unanswered_count': [('state', 'in', ('sent', 'opened', 'expired'))],
            'bounced_count': [('state', '=', 'bounced')],
            'failed_count': [
                '|', ('state', '=', 'failed'),
                '&', ('state', '=', 'queued'), ('mail_error', '!=', False)],
            'review_count': [('state', '=', 'review')],
            'total_count': [],
        }

    @api.depends(
        'update_ids.state', 'update_ids.date_sent', 'update_ids.date_opened',
        'update_ids.mail_error')
    def _compute_counts(self):
        DataUpdate = self.env['myndaris.data.update']
        for name, domain in self._get_count_domains().items():
            counts = {
                campaign.id: count for campaign, count in DataUpdate._read_group(
                    [('campaign_id', 'in', self.ids), *domain], ['campaign_id'], ['__count'])
            }
            for campaign in self:
                campaign[name] = counts.get(campaign._origin.id, 0)
        for campaign in self:
            answers = campaign.confirmed_count + campaign.changed_count
            campaign.answer_rate = (
                100 * answers / campaign.sent_count if campaign.sent_count else 0)

    def action_open_updates(self):
        """Open the data checks of the campaign that the pressed number counts."""
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'myndaris_data_update.action_data_update')
        domain = self._get_count_domains()[self.env.context.get('myndaris_count', 'total_count')]
        return {
            **action,
            'name': self.name,
            'display_name': self.name,
            'domain': [('campaign_id', '=', self.id), *domain],
            'context': {},
        }

    def action_remind(self):
        return self.update_ids.action_remind()

    def action_send_again(self):
        return self.update_ids.action_send_again()

    def action_cancel(self):
        """Cancel the links that nobody has used yet."""
        pending = self.update_ids.filtered(lambda update: update.is_waiting)
        pending.action_cancel()
        return self.env['myndaris.data.update']._notify_user(
            _("Links cancelled: %s", len(pending)))

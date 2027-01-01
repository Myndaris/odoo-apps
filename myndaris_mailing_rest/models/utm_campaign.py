from odoo import models


class UtmCampaign(models.Model):
    _inherit = 'utm.campaign'

    def _get_mailing_recipients(self, model=None):
        """The versions of an A/B test are only drawn among people who can receive them. Whoever is resting stays
        available for the final mailing."""
        recipients = super()._get_mailing_recipients(model=model)
        mailing = self.env['mailing.mailing'].browse(self.env.context.get('myndaris_rest_ab_mailing_id'))
        if mailing and mailing.campaign_id in self:
            recipients[mailing.campaign_id.id] = (
                recipients[mailing.campaign_id.id] | mailing._myndaris_rest_people_ids())
        return recipients

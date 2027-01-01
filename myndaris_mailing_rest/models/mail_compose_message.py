from odoo import _, models
from odoo.tools import format_date, split_every


class MailComposeMessage(models.TransientModel):
    _inherit = 'mail.compose.message'

    def _action_send_mail(self, auto_commit=False):
        mails_sudo, messages = super()._action_send_mail(auto_commit=auto_commit)
        mails_sudo -= self._myndaris_rest_delete_mails(auto_commit)
        self.mass_mailing_id._myndaris_rest_plan_followup()
        return mails_sudo, messages

    def _myndaris_rest_delete_mails(self, auto_commit):
        """Odoo keeps the cancelled emails for months, and the chatter of each recipient shows them like the emails that
        were sent. Delete the ones of the people who were left out: the statistics say who they are and why."""
        mails_sudo = self.env['mail.mail'].sudo().search([
            ('mailing_id', 'in', self.mass_mailing_id.ids),
            ('state', '=', 'cancel'),
            ('failure_type', '=', 'myndaris_rest'),
        ])
        for batch in split_every(1000, mails_sudo.ids, mails_sudo.browse):
            batch.unlink()
            if auto_commit:
                self.env.cr.commit()
        return mails_sudo

    def _process_mail_values_state(self, mail_values_dict):
        """Cancel the emails of the people who have reached the limit of the mailing. The other reasons to cancel an
        email (blacklist, opt-out, wrong address) go first."""
        mail_values_dict = super()._process_mail_values_state(mail_values_dict)
        mailing = self.mass_mailing_id
        if self.composition_mode != 'mass_mail' or not self.model_is_thread or not mailing:
            return mail_values_dict
        if not mailing._myndaris_rest_limit():
            return mail_values_dict

        candidates = {
            res_id: values for res_id, values in mail_values_dict.items()
            if values.get('state') not in ('cancel', 'exception') or values.get('failure_type') == 'mail_dup'
        }
        # if a recipient has several addresses, Odoo only keeps the first one in the statistics
        addresses = {
            res_id: info['mail_to_normalized'][0].lower()
            for res_id, info in self._get_recipients_data(candidates).items() if info['mail_to_normalized']
        }
        resting = mailing._myndaris_rest_check(set(addresses.values()))
        if not resting:
            return mail_values_dict
        reached = mailing._myndaris_rest_reached(resting)
        for res_id, address in addresses.items():
            if address in reached:
                candidates[res_id].update({'state': 'cancel', 'failure_type': 'mail_dup'})
            elif address in resting:
                candidates[res_id].update({
                    'state': 'cancel',
                    'failure_type': 'myndaris_rest',
                    'failure_reason': self._myndaris_rest_reason(mailing, *resting[address]),
                    # without this, Odoo would keep the message of the email when it is deleted
                    'is_notification': False,
                })
        return mail_values_dict

    def _myndaris_rest_reason(self, mailing, received, last_date):
        _maximum, days = mailing._myndaris_rest_limit()
        values = {'received': received, 'days': days, 'date': format_date(self.env, last_date)}
        if days == 1:
            return _("Already received 1 email today.") if received == 1 else _(
                "Already received %(received)s emails today.", **values)
        if received == 1:
            return _("Already received 1 email in the last %(days)s days, on %(date)s.", **values)
        return _("Already received %(received)s emails in the last %(days)s days, the last one on %(date)s.", **values)

    def _prepare_mail_values_mailing_traces(self, mail_values_all):
        trace_values_all = super()._prepare_mail_values_mailing_traces(mail_values_all)
        for res_id, trace_values in trace_values_all.items():
            if trace_values and trace_values.get('failure_type') == 'myndaris_rest':
                trace_values['failure_reason'] = mail_values_all[res_id].get('failure_reason')
        return trace_values_all

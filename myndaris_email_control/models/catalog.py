"""What the module knows about Odoo's own emails, apart from the list of data/email_rule_data.xml."""

# Messages that somebody sends by pressing a button and choosing the recipients. They are never stopped.
PERSON_METHODS = (
    'applicant.get.refuse.reason.action_refuse_reason_apply',
    'base.module.install.request.action_send_request',
    'calendar.event.archive.or.unlink.wizard.action_send_mail_and_archive',
    'calendar.event.archive.or.unlink.wizard.action_send_mail_and_unlink',
    'calendar.event.multi.archive.or.unlink.wizard.action_send_mails_and_archive',
    'calendar.event.multi.archive.or.unlink.wizard.action_send_mails_and_unlink',
    'crm.lead.forward.to.partner.action_forward',
    'discuss.channel._email_livechat_transcript',
    'discuss.channel.invite_by_email',
    'mail.followers.edit.edit_followers',
    'mail.group.message._moderate_send_reject_email',
    'mailing.mailing.test.send_mail_test',
    'portal.share.action_send_mail',
    'pos.order.action_send_receipt',
    'pos.order.action_send_self_order_receipt',
    'slide.channel._send_share_email',
    'slide.channel.invite.action_invite',
    'slide.slide._send_share_email',
    'survey.invite._send_mail',
)

# Methods that receive the template of the email as their first value.
TEMPLATE_METHODS = (
    'calendar.attendee._notify_attendees',
)

# Templates that people choose when they write or when they press a button: they are not automatic and are not listed.
MANUAL_TEMPLATES = (
    'account.email_template_edi_credit_note',
    'account.email_template_edi_invoice',
    'account.email_template_edi_self_billing_credit_note',
    'account.email_template_edi_self_billing_invoice',
    'account.mail_template_data_payment_receipt',
    'base_install_request.mail_template_base_install_request',
    'calendar.calendar_template_delete_event',
    'calendar.calendar_template_meeting_update',
    'crm.mail_template_demo_crm_lead',
    'delivery.mail_template_data_delivery_note',
    'hr_presence.mail_template_presence',
    'hr_recruitment.email_template_data_applicant_interest',
    'hr_recruitment.email_template_data_applicant_not_interested',
    'hr_recruitment.email_template_data_applicant_refuse',
    'hr_recruitment_survey.mail_template_applicant_interview_invite',
    'point_of_sale.email_template_pos_receipt',
    'pos_self_order.delivery_email_template',
    'pos_self_order.takeout_email_template',
    'purchase.email_template_edi_purchase',
    'purchase.email_template_edi_purchase_done',
    'sale.email_template_edi_sale',
    'sale.email_template_proforma',
    'stock.mail_template_data_stock_picking_recall',
    'survey.mail_template_user_input_invite',
    'website_crm_partner_assign.email_template_lead_forward_mail',
    'website_event_track.mail_template_data_track_reminder',
    'website_slides.mail_template_channel_shared',
    'website_slides.mail_template_slide_channel_enroll',
    'website_slides.mail_template_slide_channel_invite',
    'website_slides.slide_template_shared',
)

# Templates of other apps that somebody needs as proof of a request. They are listed, but they are always sent.
PROTECTED_TEMPLATES = (
    'myndaris_withdrawal_button.mail_template_withdrawal_acknowledgement',
)

PAGE_ARCH = '''
<t name="Quote" t-name="website.myndaris_form_inbox_quote">
    <t t-call="website.layout">
        <div id="wrap">
            <section class="s_website_form">
                <form action="/website/form/" method="post" data-model_name="mail.mail">
                    <div class="s_website_form_field s_website_form_custom" data-type="char">
                        <label><span class="s_website_form_label_content">Your Name</span><span class="s_website_form_mark"> *</span></label>
                        <input type="text" class="s_website_form_input" name="name" data-fill-with="name"/>
                    </div>
                    <div class="s_website_form_field" data-type="email">
                        <label><span class="s_website_form_label_content">Your Email</span></label>
                        <input type="email" class="s_website_form_input" name="email_from" data-fill-with="email"/>
                    </div>
                    <div class="s_website_form_field s_website_form_custom" data-type="many2one">
                        <label><span class="s_website_form_label_content">Service</span></label>
                        <select class="s_website_form_input" name="Service">
                            <option value="Wedding cake">Wedding cake</option>
                            <option value="Workshop">Workshop</option>
                        </select>
                    </div>
                    <div class="s_website_form_field s_website_form_custom" data-type="one2many">
                        <label><span class="s_website_form_label_content">Extras</span></label>
                        <input type="checkbox" name="Extras" value="Candles"/>
                        <input type="checkbox" name="Extras" value="Delivery"/>
                    </div>
                    <div class="s_website_form_field s_website_form_custom" data-type="date">
                        <label><span class="s_website_form_label_content">Date</span></label>
                        <input type="text" class="s_website_form_input" name="Date"/>
                    </div>
                    <div class="s_website_form_field s_website_form_custom" data-type="char">
                        <label><span class="s_website_form_label_content">Guests</span></label>
                        <input type="text" class="s_website_form_input" name="Guests"/>
                    </div>
                    <div class="s_website_form_field s_website_form_custom" data-type="text">
                        <label><span class="s_website_form_label_content">Your Message</span></label>
                        <textarea class="s_website_form_input" name="Your Message"/>
                    </div>
                    <div class="s_website_form_field s_website_form_custom" data-type="boolean">
                        <label><span class="s_website_form_label_content">I accept the privacy policy</span></label>
                        <input type="checkbox" name="I accept the privacy policy" value="Yes"/>
                    </div>
                    <div class="s_website_form_field s_website_form_dnone">
                        <label><span class="s_website_form_label_content">Email To</span></label>
                        <input type="hidden" name="email_to" value="hello@example.com"/>
                    </div>
                </form>
            </section>
        </div>
    </t>
</t>
'''

PATH = '/myndaris-quote'


class FormInboxMixin:

    @classmethod
    def _prepare(cls):
        cls.website = cls.env['website'].search([], limit=1)
        cls.website.company_id.email = 'hello@example.com'
        cls.view = cls.env['ir.ui.view'].create({
            'name': "Quote",
            'type': 'qweb',
            'key': 'website.myndaris_form_inbox_quote',
            'arch': PAGE_ARCH,
        })
        cls.page = cls.env['website.page'].create({
            'name': "Ask for a quote",
            'url': PATH,
            'view_id': cls.view.id,
            'website_id': cls.website.id,
            'is_published': True,
        })
        cls.reply = cls.env.ref('myndaris_form_inbox.reply_general')
        cls.Message = cls.env['myndaris.form.inbox.message']

    @classmethod
    def _params(cls, **values):
        return {
            'name': "Anna Miller",
            'email_from': "Anna@Example.com",
            'Service': "Wedding cake",
            'Your Message': "A cake for 80 people, please.",
            'email_to': "hello@example.com",
            **values,
        }

    @classmethod
    def _submit(cls, page_url=None, user=None, address='203.0.113.5', model='mail.mail', **values):
        """Store a message in the same way as the controller, which works as the public user."""
        mail = cls.env['mail.mail'].create({'subject': "Form", 'email_from': 'odoo@example.com'})
        Message = cls.Message.with_user(user or cls.env.ref('base.public_user')).sudo()
        return Message._store_submission(
            cls.website, model, mail.id, cls._params(**values),
            page_url='https://www.example.com' + PATH if page_url is None else page_url,
            host='www.example.com', address=address)

    def _get_notices(self, message):
        return self.env['mail.message'].search([
            ('model', '=', message._name), ('res_id', '=', message.id), ('message_type', '=', 'user_notification')])

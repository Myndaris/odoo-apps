import io

from PIL import Image

from odoo import fields

TEXT = "We were unhappy with our old garden. They listened to us, made a clear plan and finished on time. Thank you!"


class TestimonialMixin:
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Testimonial = cls.env['myndaris.testimonial']
        cls.Request = cls.env['myndaris.testimonial.request']
        cls.website = cls.env['website'].search([], limit=1, order='id')
        cls.company = cls.website.company_id
        cls.company.email = "info@garden.example.com"
        cls.Testimonial.search([]).unlink()
        cls.Request.search([]).unlink()
        cls.website.write({
            'myndaris_testimonial_open_form': True,
            'myndaris_testimonial_user_id': cls.env.ref('base.user_admin').id,
        })
        cls.partner = cls.env['res.partner'].create({
            'name': "Jane Doe", 'email': "Jane@Example.com", 'lang': 'en_US', 'function': "Owner"})
        cls.tag = cls.env['myndaris.testimonial.tag'].create({'name': "Garden design"})
        cls.user, cls.manager, cls.employee = (cls._create_user(login, groups) for login, groups in (
            ('testimonial_user', ['base.group_user', 'myndaris_testimonials.group_testimonial_user']),
            ('testimonial_manager', ['base.group_user', 'myndaris_testimonials.group_testimonial_manager']),
            ('testimonial_employee', ['base.group_user'])))

    @classmethod
    def _create_user(cls, login, groups):
        return cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': login,
            'login': login,
            'password': login,
            'email': f'{login}@garden.example.com',
            'group_ids': [(6, 0, [cls.env.ref(group).id for group in groups])],
        })

    def _open_window(self, partners=None, user=None, **values):
        """ Open the window to ask for testimonials from the contacts. """
        return self.env['myndaris.testimonial.ask'].with_user(user or self.user).with_context(
            active_model='res.partner', active_ids=(partners or self.partner).ids).create(values)

    def _ask(self, partners=None, **values):
        before = self.Request.search([])
        self._open_window(partners, **values).action_send()
        return self.Request.search([]) - before

    def _get_form(self, **values):
        return {'name': "Jane Doe", 'role': "Owner", 'organization': "Blue Door", 'text': TEXT, 'rating': '5',
                'can_publish': True, 'can_use_photo': False, 'permission_text': "I agree.", **values}

    def _create_testimonial(self, publish=True, **values):
        """ Testimonial of the open form. """
        testimonial = self.Testimonial._create_from_person(self._get_form(**values), self.website)
        if publish:
            testimonial.action_publish()
        return testimonial

    def _create_invited(self, partner=None, publish=True, rating='5', **values):
        """ Testimonial of a private request. """
        testimonial = self.Testimonial._create_from_person(
            self._get_form(rating=rating), self.website, self._ask(partner, **values))
        if publish:
            testimonial.action_publish()
        return testimonial

    def _create_manual(self, **values):
        return self.Testimonial.with_user(self.manager).create({
            'name': "Mary Major", 'text': TEXT, 'can_publish': True, 'source': "A letter", 'date': fields.Date.today(),
            'company_id': self.company.id, **values})

    def _get_mails(self, requests):
        return self.env['mail.mail'].search(
            [('model', '=', requests._name), ('res_id', 'in', requests.ids)], order='id')

    def _create_image(self, width=800, height=400, image_format='JPEG'):
        """ Photo with the place and the camera inside. """
        image = Image.new('RGB', (width, height), '#2F7D5B')
        exif = Image.Exif()
        exif[0x010F] = "SecretCamera"
        output = io.BytesIO()
        image.save(output, image_format, exif=exif)
        return output.getvalue()

import io

from PIL import Image, MpoImagePlugin

from odoo.tests import TransactionCase, new_test_user


def make_photo(size=(800, 600), color='#3366aa', image_format='JPEG', **options):
    output = io.BytesIO()
    Image.new('RGB', size, color).save(output, image_format, **options)
    return output.getvalue()


def make_double_photo():
    """Return a JPEG file with two pictures inside, as some phones write them."""
    output = io.BytesIO()
    Image.new('RGB', (400, 200)).save(
        output, MpoImagePlugin.MpoImageFile.format, save_all=True, append_images=[Image.new('RGB', (40, 20))])
    return output.getvalue()


class QrReportCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.technician = new_test_user(
            cls.env, 'qr_technician', groups='base.group_user', email='technician@example.com',
            notification_type='inbox')
        cls.stranger = new_test_user(cls.env, 'qr_stranger', groups='base.group_user')
        cls.manager = new_test_user(
            cls.env, 'qr_manager', groups='base.group_user,maintenance.group_equipment_manager')
        cls.team = cls.env['maintenance.team'].create({
            'name': "Building team", 'member_ids': [(4, cls.technician.id)]})
        cls.kind = cls.env['myndaris.qr.kind'].create({
            'name': "Test kind",
            'option_ids': [
                (0, 0, {'name': "Does not work", 'priority': '2', 'icon': 'power'}),
                (0, 0, {'name': "Dirty", 'priority': '1', 'icon': 'dirty'}),
            ],
        })
        cls.broken, cls.dirty = cls.kind.option_ids
        cls.equipment = cls.env['maintenance.equipment'].create({
            'name': "Coffee machine", 'serial_no': 'SN-SECRET-77', 'maintenance_team_id': cls.team.id})
        cls.point = cls.env['myndaris.qr.point'].create({
            'name': "Coffee machine, 2nd floor",
            'kind_id': cls.kind.id,
            'equipment_id': cls.equipment.id,
        })

    def report(self, option=None, point=None, **values):
        self.key = getattr(self, 'key', 0) + 1
        return (point or self.point).sudo()._receive_report(
            self.env['myndaris.qr.option'] if option is None else option,
            {'submission_key': f'key-{self.key}', 'lang': 'en_US', **values})

    def finish(self, request):
        """Mark the maintenance request as done, as the team does."""
        request.stage_id = self.env['maintenance.stage'].search([('done', '=', True)], limit=1)

    def scrap(self, request):
        """Finish the maintenance request without repairing the equipment."""
        request.stage_id = self.env.ref('maintenance.stage_4')

    def start(self, request):
        """Move the maintenance request to the second stage."""
        request.stage_id = self.env['maintenance.stage'].search([('done', '=', False)])[1]

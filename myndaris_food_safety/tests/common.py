from odoo.tests import TransactionCase, new_test_user


class FoodSafetyCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = new_test_user(
            cls.env, 'food_manager', groups='myndaris_food_safety.group_food_manager', tz='Europe/Madrid')
        cls.cook = new_test_user(cls.env, 'food_cook', groups='myndaris_food_safety.group_food_user')
        cls.other_cook = new_test_user(cls.env, 'food_other_cook', groups='myndaris_food_safety.group_food_user')
        cls.site = cls.env['myndaris.food.site'].create({
            'name': "Test Bistro", 'responsible_id': cls.manager.id, 'tz': 'Europe/Madrid'})
        cls.fridge = cls.env['myndaris.food.equipment'].create({
            'name': "Test fridge", 'site_id': cls.site.id, 'equipment_type': 'fridge', 'times_per_day': 2,
            'limit_type': 'between', 'limit_min': 0, 'limit_max': 4, 'start_date': '2026-01-01'})
        cls.area = cls.env['myndaris.food.area'].create({'name': "Test kitchen", 'site_id': cls.site.id})
        cls.task = cls.env['myndaris.food.task'].create({
            'name': "Worktops", 'area_id': cls.area.id, 'start_date': '2026-01-01'})
        cls.staff = cls.env['myndaris.food.staff'].create({'name': "Alex Romero"})
        cls.supplier = cls.env['res.partner'].create({'name': "Green Farm"})
        cls.goods_type = cls.env['myndaris.food.goods.type'].create({
            'name': "Poultry", 'limit_type': 'max', 'limit_max': 4})

    def _read(self, value, user=None, **vals):
        """Register a temperature of the fridge as the cook."""
        return self.env['myndaris.food.reading'].with_user(user or self.cook).create({
            'equipment_id': self.fridge.id, 'value': value, **vals})

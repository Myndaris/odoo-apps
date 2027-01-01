def get_parameter(env, key):
    return env['ir.config_parameter'].sudo().get_param(key) or ''


def set_parameter(env, key, value):
    """Save a system parameter; without a value, it is deleted."""
    env['ir.config_parameter'].sudo().set_param(key, value or False)

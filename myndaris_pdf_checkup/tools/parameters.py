def get_parameter(env, key):
    return env['ir.config_parameter'].sudo().get_str(key)


def set_parameter(env, key, value):
    """Save a system parameter; without a value, it is left empty."""
    env['ir.config_parameter'].sudo().set_str(key, value or None)

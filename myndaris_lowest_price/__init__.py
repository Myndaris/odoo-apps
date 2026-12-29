from . import models


def post_init_hook(env):
    """Take the first picture of the prices: the history starts at installation."""
    env['myndaris.price.history']._record_all()

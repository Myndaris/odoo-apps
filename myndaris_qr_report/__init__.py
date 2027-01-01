from . import controllers
from . import models
from . import wizard


def _prepare_scrap_stage(env):
    """What ends in the Scrap stage of Odoo has not been repaired: do not tell people that it is solved."""
    stage = env.ref('maintenance.stage_4', raise_if_not_found=False)
    if stage:
        stage.myndaris_qr_result = 'closed'

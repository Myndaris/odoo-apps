"""Where an automatic email comes from, carried in the context while Odoo prepares it."""

from odoo import models

KEY = 'myndaris_email_origin'


class Origin(str):
    """Name of the process that sends an email and, if there is one, its template.

    It is a class of its own and not a plain text so that a browser cannot send it: a context that travels
    to the client and comes back only has plain texts, and those are ignored.

    Two origins are only equal if their templates are too, and none is equal to a plain text. Odoo reuses an
    environment when its context is equal to another one, so anything else would mix one email with the next.
    """
    __slots__ = ('name', 'template_id')

    def __new__(cls, name, template_id=False):
        origin = super().__new__(cls, name)
        origin.name = str(name)
        origin.template_id = template_id
        return origin

    def __eq__(self, other):
        return isinstance(other, Origin) and self.name == other.name and self.template_id == other.template_id

    def __ne__(self, other):
        return not self == other

    def __hash__(self):
        return hash((self.name, self.template_id))


PERSON = Origin('person')


def get_origin(env):
    origin = env.context.get(KEY)
    return origin if isinstance(origin, Origin) else None


def mark(records, name, template_id=False):
    """Return the records with the origin in their context. An origin that is already there wins."""
    current = get_origin(records.env)
    if current is not None:
        name = current.name
        template_id = template_id or current.template_id
    return records.with_context(**{KEY: Origin(name, template_id)})


def replace(records, name, template_id=False):
    """Return the records with this origin, whatever was there before."""
    return records.with_context(**{KEY: Origin(name, template_id)})


def replace_in(value, name, template_id=False):
    """Do the same with a value that a method receives: records, or a dictionary with records as keys."""
    if isinstance(value, models.BaseModel):
        return replace(value, name, template_id)
    if isinstance(value, dict):
        return {replace_in(key, name, template_id): item for key, item in value.items()}
    return value


def unmark(result, env):
    """Take the origin out of what a method returns, so that it does not reach later messages."""
    if isinstance(result, tuple):
        return tuple(unmark(value, env) for value in result)
    if isinstance(result, models.BaseModel) and KEY in result.env.context and KEY not in env.context:
        context = dict(result.env.context)
        del context[KEY]
        return result.with_context(context)
    return result

import ipaddress
import time

from odoo import api, fields, models
from odoo.tools import SQL, email_normalize, hmac

MAX_BY_VISITOR_HOUR = 10
MAX_BY_VISITOR_DAY = 30
# If Odoo is behind a proxy and is not told so, all the visitors seem to have the same internal address.
PROXY_FACTOR = 30
# With IPv6, one person can have up to 65,536 of the networks that a home needs. The block that contains them has
# its own limit, higher because a whole company can share it.
BLOCK_FACTOR = 10
# After these searches without result with the same email in one day, from anybody, that email is not accepted:
# who knows the email of a person cannot try order numbers until finding what that person has bought.
MAX_BY_EMAIL_DAY = 30
# The same for the postcodes written with an order number: there are few in a city and they could be guessed.
MAX_POSTCODES_BY_ORDER_DAY = 10
HOURS_KEPT = 24


class MyndarisTrackingAttempt(models.Model):
    """Searches without result of the public page, to limit them.

    Each search writes one row for the network of the visitor and another one for the email or the order number.
    None of them is stored: only a signature that cannot be read back, deleted after two days at most.
    """
    _name = 'myndaris.tracking.attempt'
    _description = "Order Tracking Attempts"
    _log_access = False

    key = fields.Char(required=True, readonly=True, index=True)
    hour = fields.Integer(required=True, readonly=True)

    @api.model
    def _get_key(self, *values):
        return hmac(self.sudo().env, 'myndaris_order_tracking_attempt', values)

    @api.model
    def _get_hour(self):
        return int(time.time() // 3600)

    @api.model
    def _get_networks(self, address):
        """ Return the networks of a visitor, and how many times the normal limit each of them has. """
        try:
            address = ipaddress.ip_address(address or '')
        except ValueError:
            return [(None, PROXY_FACTOR)]
        address = getattr(address, 'ipv4_mapped', None) or address
        if not address.is_global:
            return [(address, PROXY_FACTOR)]
        if address.version == 4:
            return [(address, 1)]
        return [
            (ipaddress.ip_network((address, 64), strict=False), 1),
            (ipaddress.ip_network((address, 48), strict=False), BLOCK_FACTOR),
        ]

    @api.model
    def _get_limits(self, website, number, proof, visitor):
        """ Return the limits of a search: tuples with a name, a key, a number of hours and the maximum in them. """
        limits = []
        for network, factor in self._get_networks(visitor):
            key = self._get_key('visitor', str(network))
            limits += [
                ('visitor', key, 1, MAX_BY_VISITOR_HOUR * factor),
                ('visitor', key, HOURS_KEPT, MAX_BY_VISITOR_DAY * factor),
            ]
        if '@' in proof:
            key = self._get_key('email', email_normalize(proof) or proof)
            limits.append(('email', key, HOURS_KEPT, MAX_BY_EMAIL_DAY))
        else:
            key = self._get_key('order', website.id, number.upper())
            limits.append(('order', key, HOURS_KEPT, MAX_POSTCODES_BY_ORDER_DAY))
        return limits

    @api.model
    def _get_limit_reached(self, limits, margin=0):
        """ Return the name of the first limit that has been reached, or False. """
        for name, key, hours, maximum in limits:
            rows = self.env.execute_query(SQL(
                "SELECT COUNT(*) FROM %s WHERE key = %s AND hour > %s",
                SQL.identifier(self._table), key, self._get_hour() - hours))
            if rows[0][0] >= maximum + margin:
                return name
        return False

    @api.model
    def _start_search(self, limits):
        """ Count a search before doing it.

        It has a transaction of its own: the count stays although the request fails later, and no visitor waits for
        another one. The limits are looked at again once the search is saved, so nobody can pass them with many
        searches at the same time.

        :return: the name of the limit reached or False, and the rows written, for `_forget_search`
        """
        rows = []
        with self.env.registry.cursor() as cr:
            attempts = self.with_env(self.env(cr=cr))
            reached = attempts._get_limit_reached(limits)
            if not reached:
                for key in dict.fromkeys(key for _name, key, _hours, _maximum in limits):
                    cr.execute(SQL(
                        "INSERT INTO %s (key, hour) VALUES (%s, %s) RETURNING id",
                        SQL.identifier(self._table), key, self._get_hour()))
                    rows.append(cr.fetchone()[0])
                cr.commit()
                reached = attempts._get_limit_reached(limits, margin=1)
        return reached, rows

    @api.model
    def _forget_search(self, rows):
        """ Discount a search that has found its order. """
        with self.env.registry.cursor() as cr:
            cr.execute(SQL("DELETE FROM %s WHERE id IN %s", SQL.identifier(self._table), tuple(rows)))

    @api.autovacuum
    def _gc_attempts(self):
        self.env.cr.execute(SQL(
            "DELETE FROM %s WHERE hour <= %s", SQL.identifier(self._table), self._get_hour() - HOURS_KEPT))

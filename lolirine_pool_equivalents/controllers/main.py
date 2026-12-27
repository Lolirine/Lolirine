# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request


class PoolEquivalent(http.Controller):

    @staticmethod
    def _entier(val):
        try:
            return int(val)
        except (TypeError, ValueError):
            return 0

    @http.route('/shop/cart/equivalent', type='http', auth='public', methods=['POST'], website=True, sitemap=False)
    def equivalent(self, line_id=None, equivalence_id=None, choix=None, **post):
        """Le client accepte ou refuse l'équivalent proposé pour une ligne de SON panier."""
        order = request.cart
        line_id, equivalence_id = self._entier(line_id), self._entier(equivalence_id)
        if order and request.website.id == 6:
            line = order.order_line.filtered(lambda l: l.id == line_id)
            if line and choix == 'refuser':
                line.sudo().pool_equivalence_refusee = True
            elif line and choix == 'accepter':
                order._pool_accepter_equivalent(line_id, equivalence_id)
        return request.redirect('/shop/cart')

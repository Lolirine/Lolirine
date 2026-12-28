# -*- coding: utf-8 -*-
from odoo import models


class ProductFeed(models.Model):
    _inherit = 'product.feed'

    def _prepare_gmc_items(self):
        """Déclare à Google le minimum d'achats (attribut minimum_order_value), obligatoire dans l'Union européenne.

        Deux minimums existent sur le site : celui d'un fournisseur pour ses articles exclusifs, et celui des
        articles d'appoint. Il n'est envoyé que pour les articles dont le prix ne l'atteint pas à lui seul."""
        items = super()._prepare_gmc_items()
        Carrier = self.env['delivery.carrier'].sudo()
        appoint = self.env['sale.order']._pool_appoint_minimum()
        pays = self.website_id.company_id.country_id.code or 'BE'
        for product, item in items.items():
            p = product.sudo()
            minimum = appoint if p.product_tmpl_id.pool_appoint else 0.0
            if not p.pool_autre_fournisseur:
                minimum = max(minimum, Carrier._pool_fournisseur_principal(p).pool_minimum_panier or 0.0)
            if minimum <= p.lst_price:
                continue
            taxes = p.taxes_id.filtered(lambda t: t.company_id == self.website_id.company_id)
            ttc = taxes.compute_all(minimum)['total_included'] if taxes else minimum
            item['minimum_order_value'] = {'country': pays, 'price': '%.2f EUR' % ttc}
        return items

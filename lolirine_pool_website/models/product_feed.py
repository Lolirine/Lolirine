# -*- coding: utf-8 -*-
from odoo import models


class ProductFeed(models.Model):
    _inherit = 'product.feed'

    def _prepare_gmc_items(self):
        """Un identifiant unique par article dans le flux Google Merchant Center.

        Google ne garde qu'un article par identifiant. Quand plusieurs variantes portent la même
        référence interne, la plus ancienne la conserve et les autres reçoivent « référence-id »."""
        items = super()._prepare_gmc_items()
        codes = [p.default_code for p in items if p.default_code]
        if not codes:
            return items
        premiers = {}
        for product in self.env['product.product'].sudo().search(
                [('default_code', 'in', codes), ('is_published', '=', True)], order='id'):
            premiers.setdefault(product.default_code.strip().lower(), product.id)
        for product, item in items.items():
            code = (product.default_code or '').strip()
            if code and premiers.get(code.lower(), product.id) != product.id:
                item['id'] = '%s-%s' % (code[:40], product.id)
        return items

# -*- coding: utf-8 -*-
from odoo import models


class ProductFeed(models.Model):
    _inherit = 'product.feed'

    def _prepare_gmc_items(self):
        """Un identifiant unique par article dans le flux Google Merchant Center.

        Google ne garde qu'un article par identifiant. Quand plusieurs variantes portent la même
        référence interne, la plus ancienne la conserve et les autres reçoivent « référence-id »."""
        items = self._pool_sans_images_3d(super()._prepare_gmc_items())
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

    def _pool_sans_images_3d(self, items):
        """Retire du flux les articles illustrés par une image 3D (avec filigrane), que Google refuse.

        Ces fiches portent l'étiquette dont l'identifiant est dans le paramètre
        « lolirine_pool.etiquette_image_3d ». Quand une vraie photo arrive, il suffit d'enlever l'étiquette."""
        valeur = self.env['ir.config_parameter'].sudo().get_param('lolirine_pool.etiquette_image_3d') or ''
        if not valeur.strip().isdigit():
            return items
        etiquette = int(valeur)
        return {
            product: item for product, item in items.items()
            if etiquette not in product.sudo().product_tmpl_id.product_tag_ids.ids
        }

# -*- coding: utf-8 -*-
from odoo import models


class ProductPublicCategory(models.Model):
    _inherit = 'product.public.category'

    def _compute_parents_and_self(self):
        """Odoo vérifie « a des produits publiés » catégorie par catégorie (près de
        100 requêtes par page de la boutique). On le calcule d'abord en une seule
        fois pour toutes les catégories concernées ; la suite lit le cache."""
        if len(self) > 1:
            self.sudo().search([('id', 'parent_of', self.ids)]).mapped('has_published_products')
        return super()._compute_parents_and_self()

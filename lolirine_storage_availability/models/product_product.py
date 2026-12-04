# -*- coding: utf-8 -*-
from odoo import api, models


class ProductProduct(models.Model):
    _inherit = 'product.product'

    @api.depends('product_tmpl_id')
    def _compute_subscription_rule_ids(self):
        """Correctif de sale_subscription (Odoo 19).

        Sur la variante, le champ calculé « subscription_rule_ids » n'a pas de groupe mais lit
        le champ du modèle, réservé aux vendeurs (groups='sales_team.group_sale_salesman').
        Un visiteur du site qui ouvre la fiche d'un produit abonnement (les box du garde-meuble)
        reçoit alors une erreur 403. On lit donc les règles du modèle en sudo ; seule la liste
        des règles applicables est rangée sur la variante, comme dans le code d'origine.
        """
        for product in self:
            if not product.id:
                product.subscription_rule_ids = False
                continue
            rules = product.product_tmpl_id.sudo().subscription_rule_ids.filtered(
                lambda rule: not rule.product_id or rule.product_id.id == product.id
            )
            product.subscription_rule_ids = rules.with_env(product.env)

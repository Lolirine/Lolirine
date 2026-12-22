# -*- coding: utf-8 -*-
"""Pool Store : une recherche ne parcourt les textes des fiches qu'une seule fois.

Pour construire la page de résultats, Odoo réinjecte le domaine de recherche
(« contient le mot » dans le nom, la référence et les descriptions, toutes langues)
dans plusieurs requêtes : prix mini/maxi, catégories, filtres. Chaque requête
relisait donc les textes de toutes les fiches, soit 3 à 5 s par page.
On exécute ce domaine une fois et on transmet la liste des produits trouvés :
les résultats sont les mêmes.
"""
from odoo.fields import Domain
from odoo.http import request
from odoo.addons.website_sale.controllers.main import WebsiteSale

SITE_POOL_STORE = 6


class WebsiteSaleRechercheUnique(WebsiteSale):

    def _get_shop_domain(self, search, *args, **kwargs):
        domain = super()._get_shop_domain(search, *args, **kwargs)
        if not search or request.website.id != SITE_POOL_STORE:
            return domain
        produits = request.env['product.template'].search(domain, order='id')
        return Domain('id', 'in', produits.ids)

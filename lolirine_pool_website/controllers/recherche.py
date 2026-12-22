# -*- coding: utf-8 -*-
"""Pool Store : une recherche ne parcourt les textes des fiches qu'une seule fois.

Pour construire la page de résultats, Odoo réinjecte le domaine de recherche
(« contient le mot » dans le nom, la référence et les descriptions, toutes langues)
dans plusieurs requêtes : prix mini/maxi, catégories, filtres. Chaque requête
relisait donc les textes de toutes les fiches, soit 3 à 5 s par page.
On transmet à la place la liste des produits déjà trouvés : les résultats sont
les mêmes.
"""
from odoo.fields import Domain
from odoo.http import request
from odoo.addons.website_sale.controllers.main import WebsiteSale

SITE_POOL_STORE = 6


class WebsiteSaleRechercheUnique(WebsiteSale):

    def _shop_lookup_products(self, options, post, search, website):
        resultat = super()._shop_lookup_products(options, post, search, website)
        # Avec un filtre de prix, d'étiquette ou de dates, la liste est plus courte
        # que le domaine de recherche : elle ne peut pas le remplacer.
        restreint = any(options.get(cle) for cle in (
            'min_price', 'max_price', 'tags', 'from_date', 'to_date'))
        request.lp_produits_trouves = None if restreint or not search else resultat[2].ids
        return resultat

    def _get_shop_domain(self, search, *args, **kwargs):
        domain = super()._get_shop_domain(search, *args, **kwargs)
        if not search or request.website.id != SITE_POOL_STORE:
            return domain
        ids = getattr(request, 'lp_produits_trouves', None)
        if ids is None:
            ids = request.env['product.template'].search(domain, order='id').ids
        return Domain('id', 'in', ids)

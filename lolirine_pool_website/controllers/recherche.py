# -*- coding: utf-8 -*-
"""Pool Store : une recherche ne parcourt les textes des fiches qu'une seule fois.

Pour construire la page de résultats, Odoo réinjecte le domaine de recherche
(« contient le mot » dans le nom, la référence et les descriptions, toutes langues)
dans plusieurs requêtes : prix mini/maxi, catégories, filtres. Chaque requête
relisait donc les textes de toutes les fiches, soit 3 à 5 s par page.
On transmet à la place la liste des produits déjà trouvés : les résultats sont
les mêmes.

Les recherches des visiteurs non connectés sont aussi mémorisées 10 minutes (liste
des numéros de produits) : la même recherche, une autre page de résultats ou un
retour en arrière ne relisent plus les textes.
"""
import threading
import time
from collections import OrderedDict

from odoo.fields import Domain
from odoo.http import request
from odoo.addons.website_sale.controllers.main import WebsiteSale

SITE_POOL_STORE = 6
MEMOIRE_DUREE = 600      # secondes
MEMOIRE_TAILLE = 300     # recherches gardées par processus
_memoire = OrderedDict()
_verrou = threading.Lock()


class WebsiteSaleRechercheUnique(WebsiteSale):

    def _shop_lookup_products(self, options, post, search, website):
        resultat = self._recherche_memorisee(options, post, search, website)
        # Avec un filtre de prix, d'étiquette ou de dates, la liste est plus courte
        # que le domaine de recherche : elle ne peut pas le remplacer.
        restreint = any(options.get(cle) for cle in (
            'min_price', 'max_price', 'tags', 'from_date', 'to_date'))
        request.lp_produits_trouves = None if restreint or not search else resultat[2].ids
        return resultat

    def _recherche_memorisee(self, options, post, search, website):
        if (not search or website.id != SITE_POOL_STORE
                or not request.env.user._is_public() or options.get('from_date')):
            return super()._shop_lookup_products(options, post, search, website)
        cle = repr((
            request.env.cr.dbname, request.env.lang, search.strip().lower(),
            self._get_search_order(post), sorted(options.items(), key=lambda o: o[0]),
        ))
        maintenant = time.monotonic()
        with _verrou:
            connu = _memoire.get(cle)
        if connu and maintenant - connu[0] < MEMOIRE_DUREE:
            # Un produit dépublié entre-temps est écarté par les droits du visiteur.
            Produit = request.env['product.template'].with_context(bin_size=True)
            visibles = set(Produit.search([('id', 'in', connu[2])], order='id').ids)
            ids = [i for i in connu[2] if i in visibles]
            return connu[1], len(ids), Produit.browse(ids)
        resultat = super()._shop_lookup_products(options, post, search, website)
        with _verrou:
            _memoire[cle] = (maintenant, resultat[0], tuple(resultat[2].ids))
            _memoire.move_to_end(cle)
            while len(_memoire) > MEMOIRE_TAILLE:
                _memoire.popitem(last=False)
        return resultat

    def _get_shop_domain(self, search, *args, **kwargs):
        domain = super()._get_shop_domain(search, *args, **kwargs)
        if not search or request.website.id != SITE_POOL_STORE:
            return domain
        ids = getattr(request, 'lp_produits_trouves', None)
        if ids is None:
            ids = request.env['product.template'].search(domain, order='id').ids
        return Domain('id', 'in', ids)

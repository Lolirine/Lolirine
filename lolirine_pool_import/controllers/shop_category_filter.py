# -*- coding: utf-8 -*-
"""
Filtre les attributs du shop par catégorie ET par website.
- Dans une catégorie : seuls les attributs des produits de cette catégorie
- Sans catégorie : seuls les attributs des produits publiés sur CE website

Protège aussi la recherche de la boutique contre les robots : les visiteurs
non connectés ne peuvent lancer qu'un petit nombre de recherches à la fois,
les autres reçoivent tout de suite une réponse « réessayez » (code 429).
"""
import logging
import time

import psycopg2

from odoo.addons.website_sale.controllers.main import WebsiteSale
from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)

# Attributs utilisés par (base, site, catégorie) : gardés 15 minutes en mémoire
# au lieu de recharger toutes les fiches publiées à chaque page de la boutique.
_ATTRIBUTS = {}
_ATTRIBUTS_DUREE = 900

# Clé des verrous consultatifs PostgreSQL servant de « places » de recherche.
_VERROU_RECHERCHE = 760431

_MESSAGES = {
    'fr': ("Recherche momentanément saturée",
           "Beaucoup de recherches sont en cours. Merci de réessayer dans quelques secondes.",
           "Réessayer"),
    'nl': ("Zoekfunctie tijdelijk overbelast",
           "Er lopen momenteel veel zoekopdrachten. Probeer het over enkele seconden opnieuw.",
           "Opnieuw proberen"),
    'en': ("Search is busy right now",
           "Many searches are running. Please try again in a few seconds.",
           "Try again"),
}


# Cookie posé par le JavaScript du navigateur (static/src/js/visiteur.js et page
# de vérification ci-dessous). Le cookie de langue ne suffit pas à reconnaître un
# visiteur : Odoo le donne aussi aux robots dès la redirection vers /en ou /nl_BE.
_COOKIE_VISITEUR = 'lp_visiteur'
_SITE_POOL_STORE = 6
# Adresses calculées à la demande, interdites aux robots dans robots.txt.
_PARAMS_LOURDS = {'search', 'order', 'attrib', 'attribute_values', 'tags',
                  'min_price', 'max_price', 'ppg'}

_VERIFICATION = {
    'fr': ("Un instant…", "Nous préparons votre page.",
           "Si rien ne se passe, activez JavaScript et les cookies, ou",
           "ouvrez la page sans filtre"),
    'nl': ("Een ogenblik…", "Wij bereiden uw pagina voor.",
           "Gebeurt er niets? Activeer JavaScript en cookies, of",
           "open de pagina zonder filter"),
    'en': ("One moment…", "We are preparing your page.",
           "If nothing happens, enable JavaScript and cookies, or",
           "open the page without filters"),
}


class WebsiteSaleCategoryFilter(WebsiteSale):

    # ------------------------------------------------------------------
    # Vérification du visiteur (pages de recherche, de tri et de filtre)
    # ------------------------------------------------------------------
    def _visiteur_a_verifier(self):
        """Vrai si la page demandée est lourde et que le visiteur n'a pas encore
        prouvé qu'il utilise un navigateur. Pool Store, visiteurs non connectés.
        Désactivable : paramètre système lolirine_pool_import.verif_visiteur = 0."""
        if request.website.id != _SITE_POOL_STORE or not request.env.user._is_public():
            return False
        if request.httprequest.cookies.get(_COOKIE_VISITEUR):
            return False
        if not _PARAMS_LOURDS.intersection(request.httprequest.args):
            return False
        return request.env['ir.config_parameter'].sudo().get_param(
            'lolirine_pool_import.verif_visiteur', '1') != '0'

    def _page_verification(self):
        """Petite page sans calcul : le navigateur pose le cookie puis recharge la
        même adresse. Un robot sans JavaScript s'arrête ici."""
        titre, texte, aide, lien = _VERIFICATION.get(
            (request.env.lang or 'fr')[:2], _VERIFICATION['fr'])
        html = (
            '<!DOCTYPE html><html><head><meta charset="utf-8"/>'
            '<meta name="robots" content="noindex,nofollow"/>'
            '<meta name="viewport" content="width=device-width, initial-scale=1"/>'
            '<title>Lolirine Pool Store</title><script>'
            '(function(){var c="%(cookie)s=1";'
            'if(document.cookie.indexOf(c)!==-1){return;}'
            'document.cookie=c+";path=/;max-age=31536000;SameSite=Lax";'
            'if(document.cookie.indexOf(c)!==-1){location.reload();}})();'
            '</script></head>'
            '<body style="font-family:sans-serif;max-width:520px;margin:15vh auto;padding:0 16px;text-align:center">'
            '<h1 style="font-size:1.4rem">%(titre)s</h1><p>%(texte)s</p>'
            '<p style="color:#555;font-size:.9rem">%(aide)s <a rel="nofollow" href="?">%(lien)s</a>.</p>'
            '</body></html>'
        ) % {'cookie': _COOKIE_VISITEUR, 'titre': titre, 'texte': texte,
             'aide': aide, 'lien': lien}
        return request.make_response(html, headers=[
            ('Content-Type', 'text/html; charset=utf-8'),
            ('Cache-Control', 'no-store'),
        ], status=403)

    # ------------------------------------------------------------------
    # Protection de la recherche
    # ------------------------------------------------------------------
    def _recherche_reponse_attente(self, code=429):
        langue = (request.env.lang or 'fr')[:2]
        titre, texte, bouton = _MESSAGES.get(langue, _MESSAGES['fr'])
        html = (
            '<!DOCTYPE html><html><head><meta charset="utf-8"/>'
            '<meta name="robots" content="noindex"/>'
            '<meta name="viewport" content="width=device-width, initial-scale=1"/>'
            '<title>%s</title></head>'
            '<body style="font-family:sans-serif;max-width:520px;margin:15vh auto;padding:0 16px;text-align:center">'
            '<h1 style="font-size:1.4rem">%s</h1><p>%s</p>'
            '<p><a href="" style="display:inline-block;padding:10px 18px;background:#0b6fa4;color:#fff;'
            'border-radius:6px;text-decoration:none">%s</a></p></body></html>'
        ) % (titre, titre, texte, bouton)
        return request.make_response(html, headers=[
            ('Content-Type', 'text/html; charset=utf-8'),
            ('Retry-After', '20'),
            ('Cache-Control', 'no-store'),
        ], status=code)

    def _recherche_garde(self, search):
        """Retourne (réponse de refus ou None, recherche surveillée ?)."""
        if not search or not request.env.user._is_public():
            return None, False
        icp = request.env['ir.config_parameter'].sudo()
        try:
            places = int(icp.get_param('lolirine_pool_import.recherche_max_public', 3))
            delai = int(icp.get_param('lolirine_pool_import.recherche_delai_s', 20))
        except (TypeError, ValueError):
            places, delai = 3, 20
        if places <= 0:
            return None, False
        # Un visiteur qui a déjà vu une page du site porte le cookie visiteur.
        # Sans ce cookie (robots, pour la plupart) : une seule place commune.
        connu = bool(request.httprequest.cookies.get(_COOKIE_VISITEUR))
        numeros = range(1, places + 1) if connu else (0,)
        cr = request.env.cr
        for numero in numeros:
            cr.execute("SELECT pg_try_advisory_xact_lock(%s, %s)", (_VERROU_RECHERCHE, numero))
            if cr.fetchone()[0]:
                break
        else:
            return self._recherche_reponse_attente(429), False
        if delai > 0:
            cr.execute("SET LOCAL statement_timeout = %s", (delai * 1000,))
        return None, True

    @http.route()
    def shop(self, page=0, category=None, search='', min_price=0.0, max_price=0.0, ppg=False, **post):
        if self._visiteur_a_verifier():
            return self._page_verification()
        refus, surveillee = self._recherche_garde(search)
        if refus is not None:
            return refus
        try:
            response = super().shop(
                page=page, category=category, search=search,
                min_price=min_price, max_price=max_price, ppg=ppg, **post
            )
        except psycopg2.errors.QueryCanceled:
            if not surveillee:
                raise
            request.env.cr.rollback()
            _logger.warning("Recherche boutique interrompue (trop longue) : %r", search)
            return self._recherche_reponse_attente(503)

        if hasattr(response, 'qcontext') and 'attributes' in response.qcontext:
            try:
                cat_obj = response.qcontext.get('category')
                cat_id = cat_obj.id if cat_obj and hasattr(cat_obj, 'id') else 0
                self._filter_attributes_for_context(response, cat_id)
            except Exception:
                pass  # En cas d'erreur, on laisse les filtres par défaut

        return response

    # ------------------------------------------------------------------
    # Attributs affichés dans les filtres
    # ------------------------------------------------------------------
    def _attributs_utilises(self, category_id):
        """Identifiants des attributs portés par les fiches publiées du site
        (et de la catégorie), calculés par une seule requête et mis en mémoire."""
        cle = (request.db, request.website.id, category_id or 0)
        maintenant = time.monotonic()
        connu = _ATTRIBUTS.get(cle)
        if connu and connu[0] > maintenant:
            return connu[1]

        base_domain = request.website.sale_product_domain()
        if category_id:
            child_cats = request.env['product.public.category'].sudo().search([
                ('id', 'child_of', [category_id])
            ])
            base_domain += [('public_categ_ids', 'in', child_cats.ids)]

        Fiche = request.env['product.template'].sudo()
        try:
            with request.env.cr.savepoint():
                fiches = Fiche._search(base_domain)
                groupes = request.env['product.template.attribute.line'].sudo()._read_group(
                    [('product_tmpl_id', 'in', fiches)], ['attribute_id'])
                ids = frozenset(attribut.id for (attribut,) in groupes)
        except psycopg2.errors.QueryCanceled:
            raise
        except Exception:
            _logger.warning("Filtres boutique : calcul rapide impossible, méthode complète", exc_info=True)
            ids = frozenset(Fiche.search(base_domain).mapped('attribute_line_ids.attribute_id').ids)

        if len(_ATTRIBUTS) > 3000:
            _ATTRIBUTS.clear()
        _ATTRIBUTS[cle] = (maintenant + _ATTRIBUTS_DUREE, ids)
        return ids

    def _filter_attributes_for_context(self, response, category_id):
        """Filtre les attributs selon la catégorie et le website courant."""
        used_attribute_ids = self._attributs_utilises(category_id)
        original_attrs = response.qcontext['attributes']
        if not used_attribute_ids:
            response.qcontext['attributes'] = original_attrs.browse([])
            return
        response.qcontext['attributes'] = original_attrs.filtered(
            lambda a: a.id in used_attribute_ids
        )

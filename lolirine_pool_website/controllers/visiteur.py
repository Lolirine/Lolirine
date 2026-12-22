# -*- coding: utf-8 -*-
"""Pool Store : pages de recherche, de tri et de filtre réservées aux navigateurs.

Des robots répartis sur des milliers d'adresses IP parcourent ces pages, que le
serveur calcule à la demande, et saturent Odoo.sh. Ils ignorent robots.txt.
"""
from odoo import http
from odoo.http import request
from odoo.addons.website_sale.controllers.main import WebsiteSale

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


class WebsiteSaleVisiteur(WebsiteSale):

    # ------------------------------------------------------------------
    # Vérification du visiteur (pages de recherche, de tri et de filtre)
    # ------------------------------------------------------------------
    def _visiteur_a_verifier(self):
        """Vrai si la page demandée est lourde et que le visiteur n'a pas encore
        prouvé qu'il utilise un navigateur. Pool Store, visiteurs non connectés.
        Désactivable : paramètre système lolirine_pool_website.verif_visiteur = 0."""
        if request.website.id != _SITE_POOL_STORE or not request.env.user._is_public():
            return False
        if request.httprequest.cookies.get(_COOKIE_VISITEUR):
            return False
        if not _PARAMS_LOURDS.intersection(request.httprequest.args):
            return False
        return request.env['ir.config_parameter'].sudo().get_param(
            'lolirine_pool_website.verif_visiteur', '1') != '0'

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

    @http.route()
    def shop(self, *args, **kwargs):
        if self._visiteur_a_verifier():
            return self._page_verification()
        return super().shop(*args, **kwargs)

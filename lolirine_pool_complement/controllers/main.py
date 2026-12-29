# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import http
from odoo.http import request
from odoo.tools import email_normalize

TEXTES = {
    'fr': {
        'titre': "Demander un devis",
        'intro': "Laissez-nous vos coordonnées : nous vous répondons par e-mail avec le prix total, livraison comprise.",
        'articles': "Articles demandés", 'nom': "Nom et prénom", 'email': "E-mail", 'tel': "Téléphone (facultatif)",
        'cp': "Code postal et localité de livraison", 'message': "Précisions, quantités (facultatif)",
        'envoyer': "Envoyer ma demande", 'erreur': "Indiquez votre nom, une adresse e-mail valide et le lieu de livraison.",
        'merci': "Merci, votre demande est envoyée",
        'suite': "Nous préparons votre devis et vous l'envoyons par e-mail.", 'retour': "Retour à la boutique",
    },
    'nl': {
        'titre': "Offerte aanvragen",
        'intro': "Laat uw gegevens achter: wij antwoorden per e-mail met de totaalprijs, levering inbegrepen.",
        'articles': "Gevraagde artikelen", 'nom': "Voor- en achternaam", 'email': "E-mail", 'tel': "Telefoon (optioneel)",
        'cp': "Postcode en plaats van levering", 'message': "Toelichting, aantallen (optioneel)",
        'envoyer': "Mijn aanvraag versturen", 'erreur': "Vul uw naam, een geldig e-mailadres en de plaats van levering in.",
        'merci': "Bedankt, uw aanvraag is verzonden",
        'suite': "Wij maken uw offerte klaar en sturen ze per e-mail.", 'retour': "Terug naar de winkel",
    },
    'en': {
        'titre': "Request a quote",
        'intro': "Leave us your details: we will reply by e-mail with the total price, delivery included.",
        'articles': "Requested items", 'nom': "Full name", 'email': "E-mail", 'tel': "Phone (optional)",
        'cp': "Delivery postcode and town", 'message': "Details, quantities (optional)",
        'envoyer': "Send my request", 'erreur': "Please enter your name, a valid e-mail address and the delivery town.",
        'merci': "Thank you, your request has been sent",
        'suite': "We are preparing your quote and will send it by e-mail.", 'retour': "Back to the shop",
    },
}


class PoolComplement(http.Controller):

    def _valeurs(self, post):
        """Articles concernés : la fiche d'où vient le client, sinon son panier."""
        articles, order, fiche = [], request.cart, request.env['product.template']
        try:
            fiche = fiche.browse(int(post.get('article') or 0)).exists().filtered(
                lambda t: t.sudo().website_published and t.sudo().sale_ok)
        except (TypeError, ValueError):
            pass
        if fiche:
            articles = [(1, fiche.sudo().with_context(lang=request.env.lang).name)]
        elif order:
            articles = [(l.product_uom_qty, l.sudo().product_id.display_name) for l in order.order_line
                        if not l.is_delivery and not l.display_type and l.product_id]
        langue = (request.env.lang or 'fr')[:2]
        return {
            't': TEXTES.get(langue, TEXTES['fr']), 'articles': articles, 'fiche': fiche,
            'order': order if not fiche else None, 'post': post,
            'client': request.env.user.partner_id if not request.env.user._is_public() else None,
        }

    @http.route('/shop/devis-articles', type='http', auth='public', website=True, sitemap=False,
                methods=['GET', 'POST'])
    def devis_articles(self, **post):
        valeurs = self._valeurs(post)
        if request.httprequest.method == 'GET':
            return request.render('lolirine_pool_complement.page_devis_articles', valeurs)
        if post.get('site_web'):        # champ piège, invisible pour un humain
            return request.render('lolirine_pool_complement.page_devis_articles', dict(valeurs, envoye=True))
        nom, lieu = (post.get('nom') or '').strip()[:120], (post.get('lieu') or '').strip()[:120]
        email = email_normalize(post.get('email') or '')
        if not (nom and email and lieu):
            return request.render('lolirine_pool_complement.page_devis_articles', dict(valeurs, erreur=True))
        env = request.env(su=True)
        lignes = Markup('').join(Markup("<li>%g × %s</li>") % (q, n) for q, n in valeurs['articles'])
        corps = Markup("<p><b>Demande de devis – articles vendus en complément</b></p><ul>%s</ul>"
                       "<p>Livraison : %s</p><p>%s</p>") % (
            lignes, lieu, (post.get('message') or '').strip()[:3000])
        if valeurs['order']:
            corps += Markup("<p>Panier du site : %s</p>") % valeurs['order'].name
        team = env['crm.team'].search([('name', '=', 'Pool Store')], limit=1) or request.website.crm_default_team_id
        vals = {
            'name': "[Pool Store] Demande devis - %s" % nom, 'type': 'opportunity', 'contact_name': nom,
            'email_from': email, 'phone': (post.get('telephone') or '').strip()[:40], 'description': corps,
            'team_id': team.id, 'user_id': (team.user_id or request.website.crm_default_user_id).id,
        }
        tag = env['crm.tag'].search([('name', '=', 'Pool Store')], limit=1)
        if tag:
            vals['tag_ids'] = [(4, tag.id)]
        env['crm.lead'].with_context(lolirine_notify_lead=True).create(vals)
        return request.render('lolirine_pool_complement.page_devis_articles', dict(valeurs, envoye=True))

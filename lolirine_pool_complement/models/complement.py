# -*- coding: utf-8 -*-
"""Articles vendus en complément d'une commande.

Un article marqué « Vendu en complément » (barres, sacs, produits chimiques) ne peut être payé en ligne que
si les articles du même fournisseur présents dans le panier couvrent son port réel et gardent la marge
minimale. Sinon le client complète son panier ou demande un devis : aucun montant de port ne lui est montré.
"""
import math

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.http import request

# Tarifs SCP Benelux 2026 (page 434) des familles expédiées à part : (BE, LUX-NL, pièces par envoi)
FAMILLES = {
    'fagot': (56.0, 56.0, 10),
    'palette': (55.0, 74.0, 40),
}
# Coût moyen de 1 € d'article ajouté au panier, selon le fournisseur (remises de 38 % et 35 %)
COUT_MOYEN = {'scp': 0.62}
COUT_MOYEN_DEFAUT = 0.65
QUANTITE_MAX = 60


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    pool_complement = fields.Boolean(
        "Vendu en complément",
        help="Commandable en ligne seulement si les articles du même fournisseur présents dans le panier couvrent "
             "le transport et la marge minimale. Sinon, le client est invité à compléter son panier ou à demander un devis.")
    pool_famille_port = fields.Selection(
        [('fagot', "Fagot de barres (8 à 10 pièces)"), ('palette', "Sacs sur palette"),
         ('colis', "Un colis par pièce (sac de 20 à 30 kg)")],
        string="Port à part (fournisseur)",
        help="Famille facturée à part par le fournisseur, en plus du port du colis : 56 € par fagot, "
             "55 € par palette (74 € aux Pays-Bas et au Luxembourg). Allforpools : un colis bpost par pièce, "
             "car un colis est limité à 30 kg.")

    def _pool_complement_fiche(self):
        """Mention à afficher sur la fiche : False, 'toutes' ou 'certaines' déclinaisons, ou 'plusieurs'
        quand une seule pièce se commande en ligne, mais pas deux."""
        self.ensure_one()
        tmpl = self.sudo()
        if not tmpl.pool_complement:
            return False
        variantes = tmpl.product_variant_ids
        bloquees = variantes.filtered(lambda v: v._pool_complement_quantite() != 1)
        if not bloquees:
            return 'plusieurs' if any(v._pool_complement_quantite(2) != 2 for v in variantes) else False
        return 'toutes' if len(bloquees) == len(variantes) else 'certaines'

    def _pool_minimum_fiche(self):
        """Une seule mention par fiche : « en complément » remplace le minimum du fournisseur."""
        if self._pool_complement_fiche() in ('toutes', 'certaines'):
            return 0.0, False
        return super()._pool_minimum_fiche()


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def _pool_complement_quantite(self, minimum=1):
        """Plus petite quantité de cet article, à partir de `minimum`, qui se commande seule en Belgique (0 = jamais)."""
        self.ensure_one()
        Carrier = self.env['delivery.carrier'].sudo()
        article = self.sudo()
        partner = Carrier._pool_fournisseur_principal(article)
        if not partner.pool_bareme_port:
            return minimum
        carrier = Carrier._pool_mode_standard('BE')
        for quantite in range(minimum, QUANTITE_MAX + 1):
            vente, cout = article.lst_price * quantite, article.standard_price * quantite
            frais = Carrier.with_context(pool_quantite=quantite)._pool_frais_fournisseur(
                partner.pool_bareme_port, cout, self.env['sale.order.line'],
                tmpls=article.product_tmpl_id, pays='BE')
            if carrier._pool_complement_deficit(partner, vente, cout, frais, carrier._pool_prix_tranche(vente)) <= 0:
                return quantite
        return 0


class DeliveryCarrier(models.Model):
    _inherit = 'delivery.carrier'

    @api.model
    def _pool_mode_standard(self, pays):
        """Mode de livraison à domicile du site pour ce pays."""
        modes = self.sudo().search([
            ('delivery_type', '=', 'base_on_rule'), ('is_published', '=', True)], order='sequence, id')
        du_pays = modes.filtered(lambda c: pays in c.country_ids.mapped('code'))
        return (du_pays or modes.filtered(lambda c: not c.country_ids) or modes)[:1]

    def _pool_prix_tranche(self, vente_ht):
        """Livraison facturée au client pour ce montant (les tranches sont exprimées TVA comprise)."""
        if not self:
            return 0.0
        try:
            return self._get_price_from_picking(vente_ht * 1.21, 0.0, 0.0, 1.0)
        except UserError:
            return 0.0

    def _pool_complement_deficit(self, partner, vente, cout, frais, livraison):
        """Montant HT qui manque pour garder la marge minimale, une fois le complément de livraison compté."""
        taux = min(max(partner.pool_marge_min_livraison or 20.0, 0.0), 90.0) / 100.0
        manque = (cout + frais) / (1.0 - taux) - vente - livraison
        plafond = self.pool_marge_plafond if self.pool_marge_min_active else 0.0
        if self.pool_marge_min_active and not plafond:
            return 0.0
        return max(0.0, round(manque - plafond, 2))

    @api.model
    def _pool_frais_fournisseur(self, bareme, net, lines, tmpls=None, pays=None):
        frais = super()._pool_frais_fournisseur(bareme, net, lines, tmpls=tmpls, pays=pays)
        if bareme not in ('scp', 'afp'):
            return frais
        quantites, autres_articles = {}, False
        if tmpls is None:
            pays = pays or lines[:1].order_id.partner_shipping_id.country_id.code
            for line in lines:
                famille = line.product_id.product_tmpl_id.pool_famille_port
                if famille:
                    quantites[famille] = quantites.get(famille, 0.0) + line.product_uom_qty
                else:
                    autres_articles = True
        else:
            for tmpl in tmpls:
                if tmpl.pool_famille_port:
                    quantites[tmpl.pool_famille_port] = quantites.get(
                        tmpl.pool_famille_port, 0.0) + self.env.context.get('pool_quantite', 1)
                else:
                    autres_articles = True
        if bareme == 'afp':
            # Un colis par sac ; les autres articles partent ensemble dans un colis de plus
            colis = math.ceil(quantites.get('colis', 0.0)) + (1 if autres_articles else 0)
            return frais * max(1, colis)
        for famille, quantite in quantites.items():
            if famille not in FAMILLES:
                continue
            belgique, autres, pieces = FAMILLES[famille]
            frais += (autres if pays in ('NL', 'LU') else belgique) * math.ceil(quantite / pieces)
        return frais

    def rate_shipment(self, order):
        res = super().rate_shipment(order)
        if res.get('success') and order and request and getattr(request, 'is_frontend', False) \
                and order._pool_complements_manquants():
            return dict(res, success=False, price=0.0, warning_message=False, error_message=_(
                "Votre panier contient un article vendu en complément : ajoutez d'autres articles ou demandez un devis."))
        return res


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _pool_complements_manquants(self):
        """Groupes d'articles « en complément » dont le panier ne couvre pas le transport."""
        self.ensure_one()
        order = self.sudo()
        if not order.website_id:
            return []
        lignes = order.order_line.filtered(
            lambda l: not l.is_delivery and not l.display_type and l.product_id
            and l.product_id.type != 'service' and l.product_uom_qty > 0)
        if not any(lignes.mapped('product_id.product_tmpl_id.pool_complement')):
            return []
        Carrier = self.env['delivery.carrier'].sudo()
        groupes = {}
        for line in lignes:
            partner = Carrier._pool_fournisseur_principal(line.product_id)
            groupes.setdefault(partner, self.env['sale.order.line'].sudo())
            groupes[partner] |= line
        pays = order.partner_shipping_id.country_id.code or 'BE'
        carrier = order.carrier_id if order.carrier_id.delivery_type == 'base_on_rule' \
            else Carrier._pool_mode_standard(pays)
        vente_totale = sum(lignes.mapped('price_subtotal'))
        livraison = carrier._pool_prix_tranche(vente_totale)
        res = []
        for partner, lines in groupes.items():
            complements = lines.filtered('product_id.product_tmpl_id.pool_complement')
            if not complements or not partner.pool_bareme_port:
                continue
            vente = sum(lines.mapped('price_subtotal'))
            if vente < partner.pool_minimum_panier and not all(
                    complements.mapped('product_id.pool_autre_fournisseur')):
                continue            # le minimum du fournisseur bloque déjà le panier et l'explique au client
            cout = sum(l.product_id.standard_price * l.product_uom_qty for l in lines)
            frais = Carrier._pool_frais_fournisseur(partner.pool_bareme_port, cout, lines, pays=pays)
            deficit = carrier._pool_complement_deficit(
                partner, vente, cout, frais, livraison * vente / (vente_totale or 1.0))
            if deficit > 0:
                taux = min(max(partner.pool_marge_min_livraison or 20.0, 0.0), 90.0) / 100.0
                gain = max(0.1, 1.0 - COUT_MOYEN.get(partner.pool_bareme_port, COUT_MOYEN_DEFAUT) / (1.0 - taux))
                res.append({
                    'articles': complements.product_id.product_tmpl_id.with_context(lang=self.env.lang).mapped('name'),
                    'environ': int(math.ceil(deficit / gain / 10.0) * 10),
                    'marques': partner.pool_minimum_marques or '',
                })
        return res

    def _is_cart_ready(self):
        ready = super()._is_cart_ready()
        if ready and len(self) == 1 and self._pool_complements_manquants():
            return False
        return ready


class ProductFeed(models.Model):
    _inherit = 'product.feed'

    def _prepare_gmc_items(self):
        """Google : minimum d'achats déclaré, ou article retiré du flux s'il ne se vend jamais seul."""
        items = super()._prepare_gmc_items()
        for product in list(items):
            article = product.sudo()
            if not article.product_tmpl_id.pool_complement:
                continue
            quantite = article._pool_complement_quantite()
            if not quantite:
                del items[product]
            elif quantite > 1:
                ttc = article.lst_price * quantite * 1.21
                items[product]['minimum_order_value'] = {
                    'country': self.website_id.company_id.country_id.code or 'BE', 'price': '%.2f EUR' % ttc}
        return items

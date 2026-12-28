# -*- coding: utf-8 -*-
"""Supplément transport fournisseur ajouté à la livraison du panier.

1. Ancienne règle (conservée pour les fournisseurs sans barème) : Fluidra facture un
   transport (95 € HT) pour les colis lourds ; quand le panier contient un article
   marqué « Supplément transport », le montant fixe du mode de livraison est ajouté.

2. Règle de marge minimale (18/11/2026) : chaque fournisseur peut porter un barème de
   frais de port (Fluidra, SCP, Allforpools). Le panier est découpé par fournisseur
   principal ; pour chaque groupe, on estime ce que coûtera réellement l'envoi direct
   au client (port + suppléments) et, si la vente du groupe (articles + part de la
   livraison facturée) ne laisse pas la marge minimale du fournisseur (20 % par
   défaut), la différence est ajoutée aux frais de livraison du panier.
"""
from odoo import _, api, fields, models
from odoo.http import request

BAREMES = [
    ('fluidra', 'Fluidra Benelux 2026'),
    ('scp', 'SCP Benelux 2026'),
    ('afp', 'Allforpools (bpost 24h)'),
    ('boospa', 'Boospa'),
    ('poolcomet', 'Poolcomet'),
]

# SCP Benelux 2026 (BE), page 434 du catalogue en ligne relue le 23/11/2026 :
# forfait par tranche de marchandises HT, franco dès 1200 €
SCP_TRANCHES = [(200, 8.40), (400, 13.50), (600, 16.80), (800, 22.40), (1000, 28.0), (1200, 39.20)]
SCP_ADRESSE_PRIVEE = 19.10      # livraison adresse privée (envoi direct au client)
SCP_ENERGIE = 4.50              # surcharge énergétique par livraison sortante (depuis le 01/08/2026)
SCP_GESTION_ADR = 22.50         # frais de gestion et logistique, uniquement s'il y a de l'ADR

# Allforpools (Quentin) : bpost Domestic 24h Pro en Belgique, 23 € par envoi aux Pays-Bas
AFP_PORT = 18.0
AFP_PORT_PAYS = {'NL': 23.0}

# Boospa : livraison standard vers la Belgique relevée sur le compte pro (décembre 2026)
BOOSPA_PORT = 12.0

# Poolcomet : port d'un colis standard vers la Belgique, 15 € TVAC sur le site, soit 12,40 € HT
# (décembre 2026). Gratuit sur certains articles ; les pompes à chaleur coûtent 136,36 € HT.
POOLCOMET_PORT = 12.40


class ProductTemplateSupplementTransport(models.Model):
    _inherit = 'product.template'

    pool_supplement_transport = fields.Boolean(
        "Supplément transport", help="Colis lourd livré par le transporteur du fournisseur : le supplément "
                                     "transport du mode de livraison est ajouté au panier qui contient cet article.")
    pool_adr = fields.Boolean(
        "Marchandise dangereuse (ADR)",
        help="Article marqué « LQ ADR » au catalogue fournisseur : supplément matières dangereuses "
             "facturé par le fournisseur (Fluidra : 35 € HT par envoi ; SCP : 22,50 € HT par commande).")
    pool_appoint = fields.Boolean(
        "Article d'appoint",
        help="Petit article dont le port fournisseur dépasse la marge quand il est commandé seul : "
             "la livraison à domicile n'est proposée qu'à partir du minimum d'achats du mode de livraison.")


    def _pool_minimum_fiche(self):
        """Minimum d'achats HT du fournisseur à annoncer sur la fiche : (montant, toutes les variantes)."""
        self.ensure_one()
        tmpl = self.sudo()
        variantes = tmpl.product_variant_ids
        Carrier = self.env['delivery.carrier'].sudo()
        concernees = variantes.filtered(
            lambda v: not v.pool_autre_fournisseur
            and Carrier._pool_fournisseur_principal(v).pool_minimum_panier > v.lst_price)
        if not concernees:
            return 0.0, False
        minimum = Carrier._pool_fournisseur_principal(concernees[0]).pool_minimum_panier
        return minimum, len(concernees) == len(variantes)


class ProductProductAutreFournisseur(models.Model):
    _inherit = 'product.product'

    pool_autre_fournisseur = fields.Boolean(
        "Trouvable chez un autre fournisseur",
        help="Un article équivalent existe chez un autre fournisseur : le minimum d'achats du fournisseur "
             "principal ne s'applique pas à cet article.")


class ResPartnerBaremePort(models.Model):
    _inherit = 'res.partner'

    pool_bareme_port = fields.Selection(
        BAREMES, string="Barème de port (dropship)",
        help="Barème utilisé pour estimer le coût réel d'un envoi direct au client et garantir la marge "
             "minimale sur les petites commandes.")
    pool_marge_min_livraison = fields.Float(
        "Marge minimale port compris (%)", default=20.0,
        help="Marge minimale visée sur la part de la commande servie par ce fournisseur, frais de port inclus.")
    pool_minimum_panier = fields.Float(
        "Minimum d'achats par panier (HT)", default=0.0,
        help="Montant HT d'articles de ce fournisseur à atteindre dans un panier du site quand il contient un "
             "article qu'on ne trouve que chez lui (0 = pas de minimum). Les devis faits à la main ne sont pas concernés.")
    pool_minimum_marques = fields.Char(
        "Marques à citer au client",
        help="Exemples de marques de ce fournisseur, cités au client pour l'aider à compléter son panier.")
    pool_fermeture_debut = fields.Date(
        "Fermé du", help="Premier jour de fermeture (congés, inventaire). Pendant la fermeture, le site compte "
                         "la livraison à partir de la réouverture.")
    pool_fermeture_fin = fields.Date("Fermé jusqu'au", help="Dernier jour de fermeture inclus.")


class SaleOrderAppoint(models.Model):
    _inherit = 'sale.order'

    def _pool_appoint_manque(self, minimum):
        """Montant HT qui manque pour atteindre le minimum d'achats quand le panier contient
        un article d'appoint (0 si le minimum est atteint ou s'il n'y a pas d'article d'appoint)."""
        self.ensure_one()
        if not minimum:
            return 0.0
        articles = self.order_line.filtered(
            lambda l: not l.is_delivery and not l.display_type and l.product_id
            and l.product_uom_qty > 0)
        if not any(articles.mapped('product_id.product_tmpl_id.pool_appoint')):
            return 0.0
        total = sum(articles.mapped('price_subtotal'))
        if self.currency_id.compare_amounts(total, minimum) >= 0:
            return 0.0
        return self.currency_id.round(minimum - total)

    def _pool_appoint_minimum(self):
        """Minimum d'achats HT des articles d'appoint (paramétré sur les modes de livraison)."""
        carrier = self.env['delivery.carrier'].sudo().search(
            [('pool_appoint_minimum', '>', 0)], limit=1)
        return carrier.pool_appoint_minimum or 0.0

    def _pool_lignes_equivalent_en_attente(self):
        """Lignes dont un équivalent attend la réponse du client (complété par le comparateur de fournisseurs)."""
        return self.env['sale.order.line'].sudo()

    def _pool_minimums_manquants(self):
        """Fournisseurs du panier dont le minimum d'achats n'est pas atteint.

        Le minimum ne joue que si le panier contient au moins un article exclusif à ce fournisseur ;
        un article dont le client a refusé l'équivalent proposé, ou n'a pas encore répondu, compte comme exclusif."""
        self.ensure_one()
        order = self.sudo()
        if not order.website_id:
            return []
        Carrier = self.env['delivery.carrier'].sudo()
        groupes = {}
        for line in order.order_line:
            if line.is_delivery or line.display_type or not line.product_id or line.product_uom_qty <= 0 \
                    or line.product_id.type == 'service':
                continue
            partner = Carrier._pool_fournisseur_principal(line.product_id)
            if partner and partner.pool_minimum_panier > 0:
                groupes.setdefault(partner, self.env['sale.order.line'].sudo())
                groupes[partner] |= line
        res = []
        for partner, lines in groupes.items():
            total = sum(lines.mapped('price_subtotal'))
            if order.currency_id.compare_amounts(total, partner.pool_minimum_panier) >= 0:
                continue
            en_attente = lines & order._pool_lignes_equivalent_en_attente()
            exclusives = en_attente | lines.filtered(
                lambda l: not l.product_id.pool_autre_fournisseur
                or ('pool_equivalence_refusee' in l._fields and l.pool_equivalence_refusee))
            if not exclusives:
                continue
            res.append({
                'minimum': partner.pool_minimum_panier,
                'manque': order.currency_id.round(partner.pool_minimum_panier - total),
                'articles': [n for n in lines.product_id.product_tmpl_id.with_context(
                    lang=self.env.lang).mapped('name')],
                'equivalent': bool(en_attente),
                'marques': partner.pool_minimum_marques or '',
            })
        return res

    def _is_cart_ready(self):
        """Sous le minimum d'achats d'un article d'appoint, le panier ne peut pas passer
        à l'étape suivante : le bouton principal du tunnel est grisé (au lieu de laisser le
        client arriver au paiement et buter sur « aucun mode de livraison »)."""
        ready = super()._is_cart_ready()
        if ready and len(self) == 1:
            minimum = self._pool_appoint_minimum()
            if minimum and self.sudo()._pool_appoint_manque(minimum):
                return False
            if self._pool_minimums_manquants():
                return False
        return ready


class DeliveryCarrierSupplementTransport(models.Model):
    _inherit = 'delivery.carrier'

    pool_supplement_transport = fields.Monetary(
        "Supplément transport (HT)", currency_field='currency_id', default=0.0,
        help="Ajouté une fois par commande quand le panier contient un article marqué « Supplément transport » "
             "(part du transport fournisseur supportée par le client), même si la livraison est offerte.")
    pool_marge_min_active = fields.Boolean(
        "Garantir la marge minimale (frais fournisseur)", default=True,
        help="Ajoute aux frais de livraison le complément nécessaire pour que chaque fournisseur du panier "
             "garde sa marge minimale une fois ses frais de port d'envoi direct payés.")
    pool_marge_plafond = fields.Monetary(
        "Plafond du complément (HT)", currency_field='currency_id', default=9.90,
        help="Montant maximum ajouté aux frais de livraison pour garantir la marge (0 = sans plafond). "
             "Le reste est intégré dans le prix des fiches ou accepté.")
    pool_appoint_minimum = fields.Monetary(
        "Minimum d'achats avec article d'appoint (HT)", currency_field='currency_id', default=0.0,
        help="Montant HT d'articles à atteindre pour que ce mode de livraison soit proposé quand le panier "
             "contient un article d'appoint (0 = pas de minimum).")
    currency_id = fields.Many2one(related='company_id.currency_id', readonly=True)

    # ------------------------------------------------------------------
    # Estimation du coût fournisseur
    # ------------------------------------------------------------------
    @api.model
    def _pool_frais_fournisseur(self, bareme, net, lines, tmpls=None, pays=None):
        """Coût HT estimé d'un envoi direct au client pour un groupe d'articles.
        `tmpls` et `pays` permettent de simuler un panier (comparateur de fournisseurs)."""
        if tmpls is None:
            tmpls = lines.mapped('product_id.product_tmpl_id')
        if bareme == 'fluidra':
            if net < 150:
                frais = 30.0
            elif net < 500:
                frais = 18.75
            else:
                frais = 0.0
            frais += 50.0                                   # adresse différente (dropship)
            if any(tmpls.mapped('pool_adr')):
                frais += 35.0                               # matières dangereuses
            if any(tmpls.mapped('pool_supplement_transport')):
                frais += 95.0                               # supplément poids
            return frais
        if bareme == 'scp':
            frais = 0.0
            for seuil, montant in SCP_TRANCHES:
                if net < seuil:
                    frais = montant
                    break
            frais += SCP_ADRESSE_PRIVEE + SCP_ENERGIE
            if any(tmpls.mapped('pool_adr')):
                frais += SCP_GESTION_ADR
            return frais
        if bareme == 'afp':
            pays = pays or lines[:1].order_id.partner_shipping_id.country_id.code
            return AFP_PORT_PAYS.get(pays, AFP_PORT)
        if bareme == 'boospa':
            return BOOSPA_PORT
        if bareme == 'poolcomet':
            return POOLCOMET_PORT
        return 0.0

    @api.model
    def _pool_fournisseur_principal(self, product):
        seller = product.seller_ids.filtered(
            lambda s: not s.product_id or s.product_id == product)[:1]
        return seller.partner_id.commercial_partner_id if seller else self.env['res.partner']

    def _pool_complement_marge(self, order, prix_livraison):
        """Complément HT à ajouter à la livraison pour garantir la marge de chaque fournisseur."""
        lignes = order.order_line.filtered(
            lambda l: not l.is_delivery and not l.display_type and l.product_id
            and l.product_id.type != 'service' and l.product_uom_qty > 0)
        if not lignes:
            return 0.0, []
        groupes = {}
        for line in lignes:
            partner = self._pool_fournisseur_principal(line.product_id)
            groupes.setdefault(partner, self.env['sale.order.line'])
            groupes[partner] |= line
        vente_totale = sum(lignes.mapped('price_subtotal')) or 1.0
        complement, details = 0.0, []
        for partner, lines in groupes.items():
            bareme = partner.pool_bareme_port if partner else False
            if not bareme:
                continue
            cout = sum(l.product_id.standard_price * l.product_uom_qty for l in lines)
            vente = sum(lines.mapped('price_subtotal'))
            part_livraison = prix_livraison * vente / vente_totale
            frais = self._pool_frais_fournisseur(bareme, cout, lines)
            marge = min(max(partner.pool_marge_min_livraison or 20.0, 0.0), 90.0) / 100.0
            requis = (cout + frais) / (1.0 - marge)
            manque = order.currency_id.round(requis - vente - part_livraison)
            if manque > 0:
                complement += manque
                details.append((partner.name, manque))
        return complement, details

    def rate_shipment(self, order):
        res = super().rate_shipment(order)
        if not res.get('success') or not order:
            return res
        # Articles d'appoint : mode proposé seulement à partir d'un minimum d'achats
        if self.pool_appoint_minimum:
            manque = order._pool_appoint_manque(self.pool_appoint_minimum)
            if manque > 0:
                return dict(
                    res, success=False, price=0.0, warning_message=False,
                    error_message=_(
                        "Votre panier contient un article d'appoint : la commande est possible à partir "
                        "de %(minimum)s HTVA d'achats. Il vous manque %(manque)s HTVA.",
                        minimum=('%.2f €' % self.pool_appoint_minimum).replace('.', ','),
                        manque=('%.2f €' % manque).replace('.', ',')))
        # Minimum d'achats d'un fournisseur (articles exclusifs) : tunnel du site uniquement
        if self.delivery_type == 'base_on_rule' and request and getattr(request, 'is_frontend', False):
            manquants = order._pool_minimums_manquants()
            if manquants:
                return dict(
                    res, success=False, price=0.0, warning_message=False,
                    error_message=_(
                        "Certains articles du panier sont expédiés à partir de %(minimum)s HTVA d'achats. "
                        "Il vous manque %(manque)s HTVA.",
                        minimum=('%.2f €' % manquants[0]['minimum']).replace('.', ','),
                        manque=('%.2f €' % manquants[0]['manque']).replace('.', ',')))
        notes = []
        # Règle de marge minimale par fournisseur
        fournisseurs_bareme = set()
        if self.pool_marge_min_active:
            prix = res.get('price') or 0.0
            complement, details = self._pool_complement_marge(order, prix)
            fournisseurs_bareme = {
                self._pool_fournisseur_principal(l.product_id)
                for l in order.order_line if l.product_id and not l.is_delivery
            }
            fournisseurs_bareme = {p for p in fournisseurs_bareme if p and p.pool_bareme_port}
            if self.pool_marge_plafond and complement > self.pool_marge_plafond:
                complement = self.pool_marge_plafond
            if complement > 0:
                # Intégré discrètement aux frais de livraison, sans mention de frais fournisseur
                res['price'] = prix + complement
                if 'carrier_price' in res:
                    res['carrier_price'] = (res.get('carrier_price') or 0.0) + complement
        # Ancienne règle colis lourd, seulement pour les articles sans barème fournisseur
        if self.pool_supplement_transport:
            lourds = order.order_line.filtered(
                lambda l: not l.is_delivery and l.product_id.product_tmpl_id.pool_supplement_transport
                and self._pool_fournisseur_principal(l.product_id) not in fournisseurs_bareme)
            if lourds:
                supplement = order.currency_id.round(self.pool_supplement_transport)
                res['price'] = (res.get('price') or 0.0) + supplement
                if 'carrier_price' in res:
                    res['carrier_price'] = (res.get('carrier_price') or 0.0) + supplement
                notes.append(_("Comprend un supplément transport de %s HT pour colis lourd.") % (
                    ('%.2f €' % supplement).replace('.', ',')))
        if notes:
            res['warning_message'] = ((res.get('warning_message') or '') + ' ' + ' '.join(notes)).strip()
        return res

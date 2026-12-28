# -*- coding: utf-8 -*-
import logging

from markupsafe import Markup

from odoo import fields, models

_logger = logging.getLogger(__name__)

TEXTES = {
    'fr': {
        'titre': "Un article équivalent est disponible",
        'intro': "Pour « %s », nous vous proposons ce modèle équivalent :",
        'communs': "Points communs",
        'differences': "Différences",
        'meme_prix': "Même prix que votre article",
        'moins': "%s de moins par pièce",
        'plus': "%s de plus par pièce",
        'accepter': "Choisir cet article",
        'refuser': "Garder mon article",
        'fiche': "Voir la fiche",
        'piece': "TVAC / pièce",
    },
    'nl': {
        'titre': "Er is een gelijkwaardig artikel beschikbaar",
        'intro': "Voor \"%s\" stellen wij dit gelijkwaardige model voor:",
        'communs': "Overeenkomsten",
        'differences': "Verschillen",
        'meme_prix': "Zelfde prijs als uw artikel",
        'moins': "%s goedkoper per stuk",
        'plus': "%s duurder per stuk",
        'accepter': "Dit artikel kiezen",
        'refuser': "Mijn artikel behouden",
        'fiche': "Bekijk het artikel",
        'piece': "incl. btw / stuk",
    },
    'en': {
        'titre': "An equivalent item is available",
        'intro': "Instead of \"%s\", we suggest this equivalent model:",
        'communs': "In common",
        'differences': "Differences",
        'meme_prix': "Same price as your item",
        'moins': "%s less per item",
        'plus': "%s more per item",
        'accepter': "Choose this item",
        'refuser': "Keep my item",
        'fiche': "View the item",
        'piece': "incl. VAT / item",
    },
}


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    pool_equivalence_id = fields.Many2one('pool.equivalence', "Équivalence choisie", copy=False, ondelete='set null')
    pool_equivalence_refusee = fields.Boolean("Équivalent refusé par le client", copy=False)


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    # ------------------------------------------------------------------
    # Calcul de marge
    # ------------------------------------------------------------------
    def _pool_parametre(self, cle, defaut):
        val = self.env['ir.config_parameter'].sudo().get_param('lolirine_pool_equivalents.' + cle)
        try:
            return float(val) if val not in (None, False, '') else defaut
        except ValueError:
            return defaut

    def _pool_gain_minimum(self):
        return self._pool_parametre('gain_minimum', 5.0)

    def _pool_lignes_articles(self):
        return self.order_line.filtered(
            lambda l: not l.display_type and not l.is_delivery and l.product_id
            and l.product_id.type == 'consu' and l.product_uom_qty > 0)

    def _pool_groupes(self, remplacement=None):
        """Panier découpé par fournisseur : {fournisseur: [vente, coût, fiches]}.
        `remplacement` = (ligne, article, prix HT), ou une liste de ces échanges, simule un remplacement."""
        Carrier = self.env['delivery.carrier'].sudo()
        groupes = {}
        if remplacement and not isinstance(remplacement, list):
            remplacement = [remplacement]
        echanges = {r[0]: r for r in remplacement or []}
        for line in self._pool_lignes_articles():
            product, vente = line.product_id, line.price_subtotal
            if line in echanges:
                product, vente = echanges[line][1], echanges[line][2] * line.product_uom_qty
            product = product.sudo()
            partner = Carrier._pool_fournisseur_principal(product)
            g = groupes.setdefault(partner, [0.0, 0.0, self.env['product.template'].sudo()])
            g[0] += vente
            g[1] += product.standard_price * line.product_uom_qty
            g[2] |= product.product_tmpl_id
        return groupes

    def _pool_livraison_estimee(self):
        """Livraison HT payée par le client : ligne de livraison, sinon tarif de base de son pays."""
        self.ensure_one()
        deja = self.order_line.filtered('is_delivery')
        if deja:
            return sum(deja.mapped('price_subtotal'))
        try:
            for carrier in self._get_delivery_methods():
                if carrier.delivery_type == 'base_on_rule':
                    res = carrier.base_on_rule_rate_shipment(self)
                    if res.get('success'):
                        return res.get('price') or 0.0
        except Exception:
            _logger.warning("Livraison estimée impossible pour %s", self.name, exc_info=True)
        return 0.0

    def _pool_marge(self, remplacement=None, livraison=None):
        """(marge HT, % de la vente, tous les barèmes de port connus) port fournisseurs compris."""
        self.ensure_one()
        Carrier = self.env['delivery.carrier'].sudo()
        if livraison is None:
            livraison = self._pool_livraison_estimee()
        pays = self.partner_shipping_id.country_id.code or 'BE'
        vente, cout, connu = livraison, 0.0, True
        for partner, (v, c, tmpls) in self._pool_groupes(remplacement).items():
            vente += v
            cout += c
            bareme = partner.pool_bareme_port if partner else False
            if not bareme or not c:
                connu = False
                continue
            cout += Carrier._pool_frais_fournisseur(
                bareme, c, self.env['sale.order.line'], tmpls=tmpls, pays=pays)
        marge = vente - cout
        return marge, (marge / vente * 100.0 if vente else 0.0), connu

    # ------------------------------------------------------------------
    # Propositions
    # ------------------------------------------------------------------
    def _pool_prix_site(self, product, line):
        """Prix HT de l'article sur la liste de prix de la commande."""
        if self.pricelist_id:
            return self.pricelist_id._get_product_price(
                product, line.product_uom_qty or 1.0, currency=self.currency_id, date=self.date_order)
        return product.lst_price

    def _pool_ttc(self, product, line, prix):
        return line.tax_ids.compute_all(
            prix, currency=self.currency_id, quantity=1.0, product=product, partner=self.partner_id)['total_included']

    def _pool_propositions(self, pour_client=True):
        """Meilleur équivalent validé de chaque ligne, quand il améliore la marge port compris.

        Prix proposé : celui de l'article demandé si la marge minimale du fournisseur est tenue,
        sinon le prix du site de l'équivalent (au plus 25 % ou 2 € au-dessus de l'article demandé).
        Un seul échange ne supprime pas le port du premier fournisseur quand plusieurs articles viennent
        de lui : le gain est alors calculé sur l'ensemble des articles échangeables."""
        self.ensure_one()
        order = self.sudo()
        lignes = order._pool_lignes_articles().filtered(
            lambda l: not l.pool_equivalence_id and not (pour_client and l.pool_equivalence_refusee)
            and not l.combo_item_id and not l.linked_line_id)
        if not lignes:
            return []
        Eq = self.env['pool.equivalence'].sudo()
        eqs = Eq.search([('etat', '=', 'valide'), '|', ('product_id', 'in', lignes.product_id.ids),
                         '&', ('reciproque', '=', True), ('equivalent_id', 'in', lignes.product_id.ids)])
        if not eqs:
            return []
        livraison = order._pool_livraison_estimee()
        gain_min = order._pool_gain_minimum()
        hausse = 1.0 + order._pool_parametre('hausse_max', 25.0) / 100.0
        hausse_eur = order._pool_parametre('hausse_max_euros', 2.0)
        Carrier = self.env['delivery.carrier'].sudo()
        marge_actuelle = order._pool_marge(livraison=livraison)[0]
        propositions = []
        groupes = {}
        for line in lignes:
            prix_actuel = line.price_subtotal / line.product_uom_qty
            meilleur = None
            for eq in eqs:
                if eq.product_id == line.product_id:
                    produit = eq.equivalent_id
                elif eq.reciproque and eq.equivalent_id == line.product_id:
                    produit = eq.product_id
                else:
                    continue
                if not produit.active or not produit.sale_ok or not produit.standard_price \
                        or not produit.product_tmpl_id.is_published:
                    continue
                f_origine = Carrier._pool_fournisseur_principal(line.product_id)
                f_nouveau = Carrier._pool_fournisseur_principal(produit)
                # sans barème de port des deux côtés, la comparaison serait fausse
                if not f_origine.pool_bareme_port or not f_nouveau.pool_bareme_port:
                    continue
                prix_site = order._pool_prix_site(produit, line)
                if prix_site <= 0 or prix_site > max(prix_actuel * hausse, prix_actuel + hausse_eur):
                    continue
                groupes.setdefault((f_origine, f_nouveau), {}).setdefault(line, (eq, produit, prix_actuel, prix_site))
                marge_min = f_nouveau.pool_marge_min_livraison or 20.0
                prix = min(prix_actuel, prix_site)
                marge, pct, _connu = order._pool_marge((line, produit, prix), livraison)
                if pct < marge_min and prix < prix_site:
                    prix = prix_site
                    marge, pct, _connu = order._pool_marge((line, produit, prix), livraison)
                gain = marge - marge_actuelle
                if gain < gain_min:
                    continue
                if not meilleur or gain > meilleur['gain']:
                    meilleur = {
                        'ligne': line, 'equivalence': eq, 'produit': produit, 'prix': prix, 'prix_site': prix_site, 'gain': gain,
                        'marge': marge, 'marge_pct': pct, 'marge_actuelle': marge_actuelle,
                        'fournisseur': f_nouveau,
                    }
            if meilleur:
                propositions.append(meilleur)
        deja = {p['ligne'] for p in propositions}
        for (_f_origine, f_nouveau), articles in sorted(groupes.items(), key=lambda g: -len(g[1])):
            articles = {line: a for line, a in articles.items() if line not in deja}
            if len(articles) < 2:
                continue
            marge_min = f_nouveau.pool_marge_min_livraison or 20.0
            prix = {line: min(a[2], a[3]) for line, a in articles.items()}
            marge, pct, _connu = order._pool_marge([(line, a[1], prix[line]) for line, a in articles.items()], livraison)
            if pct < marge_min:
                prix = {line: a[3] for line, a in articles.items()}
                marge, pct, _connu = order._pool_marge(
                    [(line, a[1], prix[line]) for line, a in articles.items()], livraison)
            if marge - marge_actuelle < gain_min:
                continue
            for line, (eq, produit, _prix_actuel, prix_site) in articles.items():
                deja.add(line)
                propositions.append({
                    'ligne': line, 'equivalence': eq, 'produit': produit, 'prix': prix[line], 'prix_site': prix_site,
                    'gain': (marge - marge_actuelle) / len(articles), 'marge': marge, 'marge_pct': pct,
                    'marge_actuelle': marge_actuelle, 'fournisseur': f_nouveau,
                })
        propositions.sort(key=lambda p: -p['gain'])
        return propositions

    def _pool_lignes_equivalent_en_attente(self):
        """Lignes pour lesquelles un équivalent est proposé au panier et attend la réponse du client."""
        lignes = super()._pool_lignes_equivalent_en_attente()
        if self.state != 'draft':
            return lignes
        try:
            for p in self._pool_propositions():
                lignes |= p['ligne']
        except Exception:
            _logger.exception("Comparateur de fournisseurs : panier %s", self.name)
        return lignes

    def _pool_propositions_client(self):
        """Propositions prêtes pour la page panier : aucun chiffre interne n'est transmis à la vue."""
        self.ensure_one()
        if self.state != 'draft':
            return []
        lg = (self.env.lang or 'fr_BE')[:2]
        t = TEXTES.get(lg, TEXTES['fr'])
        res = []
        try:
            propositions = self._pool_propositions()[:3]
        except Exception:
            # le panier doit toujours s'afficher
            _logger.exception("Comparateur de fournisseurs : panier %s", self.name)
            return []
        for p in propositions:
            line, produit, eq = p['ligne'], p['produit'].with_context(lang=self.env.lang), p['equivalence']
            eq = eq.with_context(lang=self.env.lang)
            ttc = self._pool_ttc(produit, line, p['prix'])
            ecart = self.currency_id.round(
                ttc - self._pool_ttc(line.product_id, line, line.price_subtotal / line.product_uom_qty))
            montant = self.currency_id.format(abs(ecart))
            if self.currency_id.is_zero(ecart):
                comparaison = t['meme_prix']
            else:
                comparaison = (t['plus'] if ecart > 0 else t['moins']) % montant
            res.append({
                'ligne_id': line.id, 'equivalence_id': eq.id, 't': t,
                'intro': t['intro'] % line.product_id.with_context(lang=self.env.lang).name,
                'nom': produit.name, 'url': produit.product_tmpl_id.website_url,
                'image': '/web/image/product.product/%s/image_128' % produit.id,
                'prix': self.currency_id.format(ttc), 'comparaison': comparaison,
                'communs': eq.points_communs, 'differences': eq.differences,
            })
        return res

    def _pool_accepter_equivalent(self, line_id, equivalence_id):
        """Échange demandé par le client : la proposition est recalculée ici, rien ne vient du navigateur
        à part les deux identifiants."""
        self.ensure_one()
        if self.state != 'draft':
            return False
        proposition = next((p for p in self._pool_propositions()
                            if p['ligne'].id == line_id and p['equivalence'].id == equivalence_id), None)
        if not proposition:
            return False
        line, produit = proposition['ligne'], proposition['produit']
        ancien = line.product_id.display_name
        qte = line.product_uom_qty
        line.write({'product_id': produit.id, 'pool_equivalence_id': equivalence_id})
        line.write({'product_uom_qty': qte, 'discount': 0.0})
        # prix convenu : prix technique = prix du site, pour qu'Odoo le garde si la quantité change
        line.write({'price_unit': proposition['prix'], 'technical_price_unit': proposition['prix_site']})
        self.sudo()._verify_cart_after_update()
        self.sudo().message_post(
            body=Markup("<p>Équivalent choisi par le client dans son panier : %s → <b>%s</b> (%s).<br/>"
                        "Gain de marge estimé, port fournisseur compris : <b>%.2f €</b> HTVA.</p>") % (
                ancien, produit.display_name, proposition['fournisseur'].name, proposition['gain']),
            message_type='comment', subtype_xmlid='mail.mt_note', author_id=self.env.ref('base.partner_root').id)
        return True

    # ------------------------------------------------------------------
    # Côté gérant
    # ------------------------------------------------------------------
    def _pool_note_comparaison(self, toujours=False):
        for order in self:
            propositions = order._pool_propositions(pour_client=False)
            if not propositions and not toujours:
                continue
            marge, pct, connu = order.sudo()._pool_marge()
            corps = Markup("<p><b>Comparateur de fournisseurs</b><br/>Marge estimée port fournisseurs compris : "
                           "%.2f € HTVA (%.1f %%)%s</p>") % (
                marge, pct, '' if connu else " – port ou coût inconnu pour une partie des articles")
            if propositions:
                corps += Markup("<ul>")
                for p in propositions:
                    corps += Markup("<li>%s → <b>%s</b> (%s), à %.2f € HTVA : gain %.2f €, marge %.1f %%%s</li>") % (
                        p['ligne'].product_id.display_name, p['produit'].display_name, p['fournisseur'].name,
                        p['prix'], p['gain'], p['marge_pct'],
                        " – refusé par le client au panier" if p['ligne'].pool_equivalence_refusee else '')
                corps += Markup("</ul><p>Accord du client nécessaire avant tout remplacement.</p>")
            else:
                corps += Markup("<p>Aucun équivalent validé plus intéressant pour cette commande.</p>")
            order.sudo().message_post(
                body=corps, message_type='comment', subtype_xmlid='mail.mt_note',
                author_id=self.env.ref('base.partner_root').id)

    def action_pool_comparer(self):
        self._pool_note_comparaison(toujours=True)

    def action_confirm(self):
        res = super().action_confirm()
        for order in self:
            if order.is_dropship_order:
                try:
                    with self.env.cr.savepoint():
                        order._pool_note_comparaison()
                except Exception:
                    _logger.exception("Comparateur de fournisseurs : commande %s", order.name)
        return res

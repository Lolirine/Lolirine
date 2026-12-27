# -*- coding: utf-8 -*-
"""Équivalences d'articles entre fournisseurs.

Une équivalence relie deux articles qui font le même usage avec les mêmes cotes chez deux
fournisseurs différents. Rien n'est montré au client tant que le gérant n'a pas validé la
paire : la recherche automatique ne crée que des propositions « à valider ».
"""
import logging
import re
import unicodedata

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

MOTS_VIDES = {
    'de', 'du', 'des', 'la', 'le', 'les', 'pour', 'avec', 'sans', 'et', 'en', 'a', 'au', 'aux', 'par', 'sur',
    'piscine', 'piscines', 'bassin', 'mm', 'cm', 'm', 'l', 'kg', 'ou', 'un', 'une', 'd', 'x',
}


class PoolEquivalence(models.Model):
    _name = 'pool.equivalence'
    _description = "Équivalence d'articles entre fournisseurs"
    _order = 'etat, gain desc, id desc'

    name = fields.Char("Équivalence", compute='_compute_name')
    product_id = fields.Many2one('product.product', "Article demandé", required=True, ondelete='cascade', index=True)
    equivalent_id = fields.Many2one('product.product', "Article équivalent", required=True, ondelete='cascade', index=True)
    reciproque = fields.Boolean(
        "Dans les deux sens", default=True,
        help="L'article demandé peut aussi être proposé à la place de l'équivalent quand c'est lui le plus intéressant.")
    etat = fields.Selection(
        [('a_valider', "À valider"), ('valide', "Validée"), ('refuse', "Refusée")],
        "État", default='a_valider', required=True, index=True)
    points_communs = fields.Char(
        "Points communs (visible par le client)", translate=True,
        help="Exemple : « pour bassin béton, longueur 300 mm, Ø 50 mm intérieur, filetage 2\" extérieur ».")
    differences = fields.Char("Différences (visible par le client)", translate=True)
    note_interne = fields.Text("Note interne")
    origine = fields.Selection([('manuel', "Manuelle"), ('auto', "Recherche automatique")], default='manuel', readonly=True)
    score = fields.Float("Ressemblance (%)", readonly=True)

    fournisseur_id = fields.Many2one('res.partner', "Fournisseur", compute='_compute_chiffres')
    fournisseur_equivalent_id = fields.Many2one('res.partner', "Fournisseur équivalent", compute='_compute_chiffres')
    marge_article = fields.Float("Marge article seul (€)", compute='_compute_chiffres', digits=(16, 2))
    marge_equivalent = fields.Float("Marge équivalent seul (€)", compute='_compute_chiffres', digits=(16, 2))
    gain = fields.Float("Gain (€)", readonly=True, digits=(16, 2),
                        help="Gain estimé pour une pièce commandée seule en Belgique, port fournisseur compris "
                             "et hors livraison payée par le client.")

    _paire_unique = models.Constraint('UNIQUE(product_id, equivalent_id)', "Cette équivalence existe déjà.")

    @api.depends('product_id', 'equivalent_id')
    def _compute_name(self):
        for rec in self:
            rec.name = '%s ⇄ %s' % (rec.product_id.display_name or '', rec.equivalent_id.display_name or '')

    @api.constrains('product_id', 'equivalent_id')
    def _check_paire(self):
        for rec in self:
            if rec.product_id == rec.equivalent_id:
                raise ValidationError(_("Un article ne peut pas être son propre équivalent."))
            if self.search_count([('product_id', '=', rec.equivalent_id.id), ('equivalent_id', '=', rec.product_id.id)]):
                raise ValidationError(_("Cette équivalence existe déjà dans l'autre sens."))

    @api.model
    def _marge_seule(self, product, prix=None):
        """Marge HT d'une pièce commandée seule en Belgique, port fournisseur déduit
        (None si le fournisseur, son barème de port ou le coût est inconnu)."""
        Carrier = self.env['delivery.carrier'].sudo()
        product = product.sudo()
        partner = Carrier._pool_fournisseur_principal(product)
        cout = product.standard_price
        if not partner or not partner.pool_bareme_port or not cout:
            return None
        frais = Carrier._pool_frais_fournisseur(
            partner.pool_bareme_port, cout, self.env['sale.order.line'],
            tmpls=product.product_tmpl_id, pays='BE')
        return (product.lst_price if prix is None else prix) - cout - frais

    @api.depends('product_id', 'equivalent_id')
    def _compute_chiffres(self):
        Carrier = self.env['delivery.carrier'].sudo()
        for rec in self:
            rec.fournisseur_id = Carrier._pool_fournisseur_principal(rec.product_id.sudo())
            rec.fournisseur_equivalent_id = Carrier._pool_fournisseur_principal(rec.equivalent_id.sudo())
            rec.marge_article = self._marge_seule(rec.product_id) or 0.0
            rec.marge_equivalent = self._marge_seule(rec.equivalent_id) or 0.0

    def _maj_gain(self):
        for rec in self:
            a, b = self._marge_seule(rec.product_id), self._marge_seule(rec.equivalent_id)
            rec.gain = b - a if a is not None and b is not None else 0.0

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        recs._maj_gain()
        return recs

    def action_valider(self):
        self.write({'etat': 'valide'})

    def action_refuser(self):
        self.write({'etat': 'refuse'})

    # ------------------------------------------------------------------
    # Recherche automatique de paires à valider
    # ------------------------------------------------------------------
    @api.model
    def _signature(self, nom):
        """(mots, cotes) d'un nom d'article : les cotes doivent correspondre, les mots se ressembler."""
        txt = unicodedata.normalize('NFKD', (nom or '').lower().replace('½', ' 1/2').replace('¼', ' 1/4').replace('¾', ' 3/4'))
        txt = ''.join(c for c in txt if not unicodedata.combining(c))
        # références fournisseur entre parenthèses : (15658 / 15659), (62370), (SP0714TE)
        txt = re.sub(r'\((?=[^)]*\d{3})[a-z0-9 /\-.]*\)', ' ', txt)
        cotes = {c.replace(',', '.') for c in re.findall(r'\d+(?:[.,/]\d+)?', txt)}
        mots = {m for m in re.findall(r'[a-z]{2,}', txt)} - MOTS_VIDES
        return mots, cotes

    @api.model
    def _ressemblance(self, a, b, marques=frozenset()):
        """Score 0-100 entre deux signatures ; 0 si le type d'article ou les cotes divergent."""
        mots_a, mots_b = a[0] - marques, b[0] - marques
        if not mots_a or not mots_b:
            return 0.0
        if a[1] and b[1]:
            cotes = len(a[1] & b[1]) / len(a[1] | b[1])
            if cotes < 0.5:
                return 0.0
        elif a[1] or b[1]:
            cotes = 0.4
        else:
            cotes = 0.7
        mots = len(mots_a & mots_b) / len(mots_a | mots_b)
        return round(100.0 * (0.65 * mots + 0.35 * cotes), 1)

    @api.model
    def _chercher_equivalences(self, limite=60, score_min=62.0):
        """Crée des équivalences « à valider » pour les articles vendus à perte quand ils partent seuls."""
        Tmpl = self.env['product.template'].sudo().with_context(lang='fr_BE')
        seuil = self.env['sale.order']._pool_gain_minimum()
        domaine = [('is_pool_product', '=', True), ('sale_ok', '=', True), ('is_published', '=', True),
                   ('type', '!=', 'service'), ('standard_price', '>', 0), ('public_categ_ids', '!=', False)]
        par_categ = {}
        marques = set()
        for t in Tmpl.search(domaine):
            if len(t.product_variant_ids) != 1:
                continue
            p = t.product_variant_ids
            marge = self._marge_seule(p)
            if marge is None:
                continue
            partner = self.env['delivery.carrier'].sudo()._pool_fournisseur_principal(p)
            if 'pool_brand_id' in t._fields and t.pool_brand_id:
                marques |= self._signature(t.pool_brand_id.name)[0]
            info = {'p': p, 'marge': marge, 'f': partner.id, 'prix': p.lst_price, 'sig': self._signature(t.name)}
            for c in t.public_categ_ids.ids:
                par_categ.setdefault(c, []).append(info)
        connues = set()
        for e in self.sudo().search([]):
            connues |= {(e.product_id.id, e.equivalent_id.id), (e.equivalent_id.id, e.product_id.id)}
        trouves = {}
        for infos in par_categ.values():
            for a in infos:
                if a['marge'] >= 0:
                    continue
                for b in infos:
                    if a['f'] == b['f'] or b['marge'] - a['marge'] < seuil or b['prix'] > a['prix'] * 1.25:
                        continue
                    cle = (a['p'].id, b['p'].id)
                    if cle in connues or cle in trouves:
                        continue
                    s = self._ressemblance(a['sig'], b['sig'], marques)
                    if s >= score_min:
                        trouves[cle] = (s, b['marge'] - a['marge'])
        # la meilleure proposition par article demandé, les plus ressemblantes d'abord
        meilleurs = {}
        for (pa, pb), (s, g) in trouves.items():
            if pa not in meilleurs or (s, g) > meilleurs[pa][1:]:
                meilleurs[pa] = (pb, s, g)
        retenus = sorted(meilleurs.items(), key=lambda x: -x[1][1])[:limite]
        faits = set()
        vals = []
        for pa, (pb, s, _g) in retenus:
            if frozenset((pa, pb)) in faits:
                continue
            faits.add(frozenset((pa, pb)))
            vals.append({'product_id': pa, 'equivalent_id': pb, 'score': s, 'origine': 'auto'})
        recs = self.sudo().create(vals)
        _logger.info("Comparateur Pool Store : %s équivalence(s) à valider créée(s)", len(recs))
        return recs

    @api.model
    def _cron_chercher(self):
        self.sudo().search([('etat', '!=', 'refuse')])._maj_gain()
        self._chercher_equivalences()

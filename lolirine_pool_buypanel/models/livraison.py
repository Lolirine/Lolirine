"""Promesse de livraison du Pool Store : jours ouvrables belges, heure limite,
délai fournisseur (dropshipping) et seuil de livraison offerte."""
from datetime import date, datetime, timedelta

import logging

import pytz

from odoo import api, models

_logger = logging.getLogger(__name__)
P = 'lolirine_pool_buypanel.'
JOURS = ['lun.', 'mar.', 'mer.', 'jeu.', 'ven.', 'sam.', 'dim.']
MOIS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.']
# Versions néerlandaise et anglaise (site en /nl et /en)
JOURS_LG = {
    'fr': JOURS,
    'nl': ['ma', 'di', 'wo', 'do', 'vr', 'za', 'zo'],
    'en': ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'],
}
MOIS_LG = {
    'fr': MOIS,
    'nl': ['jan.', 'feb.', 'mrt.', 'apr.', 'mei', 'jun.', 'jul.', 'aug.', 'sep.', 'okt.', 'nov.', 'dec.'],
    'en': ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
}


def langue(env):
    """'fr', 'nl' ou 'en' selon la langue du visiteur (contexte de la requête)."""
    lg = (env.lang or env.context.get('lang') or 'fr_BE')[:2]
    return lg if lg in ('nl', 'en') else 'fr'


def tr(lg, fr, nl, en):
    """Petit sélecteur de texte par langue, pour les phrases construites en Python."""
    return {'nl': nl, 'en': en}.get(lg, fr)


def _paques(annee):
    """Dimanche de Pâques (algorithme de Meeus/Jones/Butcher)."""
    a, b, c = annee % 19, annee // 100, annee % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mois = (h + l - 7 * m + 114) // 31
    jour = ((h + l - 7 * m + 114) % 31) + 1
    return date(annee, mois, jour)


def jours_feries_be(annee):
    p = _paques(annee)
    return {
        date(annee, 1, 1), p + timedelta(days=1), date(annee, 5, 1), p + timedelta(days=39),
        p + timedelta(days=50), date(annee, 7, 21), date(annee, 8, 15), date(annee, 11, 1),
        date(annee, 11, 11), date(annee, 12, 25),
    }


def est_ouvrable(d):
    return d.weekday() < 5 and d not in jours_feries_be(d.year)


def ajouter_ouvrables(d, n):
    while n > 0:
        d += timedelta(days=1)
        if est_ouvrable(d):
            n -= 1
    return d


def fmt_jour(d, lg='fr'):
    return '%s %s %s' % (JOURS_LG[lg][d.weekday()], d.day, MOIS_LG[lg][d.month - 1])


class LolirineLivraison(models.AbstractModel):
    _name = 'lolirine.livraison'
    _description = 'Promesse de livraison Pool Store'

    @api.model
    def _param(self, key, default):
        val = self.env['ir.config_parameter'].sudo().get_param(P + key)
        try:
            return type(default)(val) if val not in (None, '', False) else default
        except (TypeError, ValueError):
            return default

    @api.model
    def _fournisseurs_principaux(self, tmpl, product=None):
        """Lignes fournisseur réellement utilisées : la première applicable à la variante,
        ou la première de chaque variante quand aucune n'est choisie."""
        vus, lignes = set(), tmpl.seller_ids.browse()
        for s in tmpl.seller_ids:
            if not s.product_id:
                # valable pour toutes les variantes : les lignes suivantes ne servent plus
                return lignes | s
            if product and s.product_id != product or s.product_id.id in vus:
                continue
            vus.add(s.product_id.id)
            lignes |= s
            if product:
                return lignes
        return lignes

    @api.model
    def _depart(self, maintenant=None):
        """(maintenant à Bruxelles, premier jour de traitement, avant l'heure limite ?)."""
        maintenant = maintenant or datetime.now(pytz.utc).astimezone(pytz.timezone('Europe/Brussels'))
        aujourdhui = maintenant.date()
        avant_limite = est_ouvrable(aujourdhui) and maintenant.hour < self._param('heure_limite', 14)
        return maintenant, aujourdhui if avant_limite else ajouter_ouvrables(aujourdhui, 1), avant_limite

    @api.model
    def attente_fermeture(self, partner, maintenant=None):
        """Jours ouvrables à attendre avant la réouverture du fournisseur (0 s'il est ouvert)."""
        partner = partner.commercial_partner_id
        if 'pool_fermeture_fin' not in partner._fields or not partner.pool_fermeture_fin:
            return 0
        depart = self._depart(maintenant)[1]
        debut, fin = partner.pool_fermeture_debut, partner.pool_fermeture_fin
        if depart > fin or (debut and depart < debut):
            return 0
        reouverture, jours = ajouter_ouvrables(fin, 1), 0
        while depart < reouverture:
            depart = ajouter_ouvrables(depart, 1)
            jours += 1
        return jours

    @api.model
    def fournisseur_ferme(self, tmpl, product=None):
        return any(self.attente_fermeture(s.partner_id) for s in self._fournisseurs_principaux(tmpl, product))

    @api.model
    def delai_fournisseur(self, tmpl, product=None, maintenant=None):
        """Délai (jours ouvrables) du fournisseur qui livre l'article : le premier de la fiche,
        en attendant sa réouverture s'il est fermé.
        Sans variante précise, le délai de la variante la plus lente. Sinon délai par défaut."""
        infos = tmpl.dropship_supplier_ids.filtered(lambda s: s.is_active and (s.delay or 0) > 0) \
            if 'dropship_supplier_ids' in tmpl._fields else []
        delais = []
        for ligne in self._fournisseurs_principaux(tmpl, product):
            propres = [i.delay for i in infos if i.supplier_id == ligne.partner_id]
            delai = min(propres) if propres else (ligne.delay or 0)
            attente = self.attente_fermeture(ligne.partner_id, maintenant)
            if attente and not delai:
                delai = self._param('delai_defaut', 3)
            if delai > 0:
                delais.append(delai + attente)
        if delais:
            return max(delais)
        delais = [i.delay for i in infos] or [s.delay for s in tmpl.seller_ids if (s.delay or 0) > 0]
        return min(delais) if delais else self._param('delai_defaut', 3)

    @api.model
    def promesse(self, delai_min, marge=None, maintenant=None):
        """Dates de livraison et compte à rebours avant l'heure limite (heure de Bruxelles)."""
        marge = self._param('marge_jours', 2) if marge is None else marge
        heure_limite = self._param('heure_limite', 14)
        maintenant, depart, avant_limite = self._depart(maintenant)
        d_min = ajouter_ouvrables(depart, delai_min)
        d_max = ajouter_ouvrables(d_min, marge)
        minutes = 0
        if avant_limite:
            limite = maintenant.replace(hour=heure_limite, minute=0, second=0, microsecond=0)
            minutes = int((limite - maintenant).total_seconds() // 60)
        lg = langue(self.env)
        if d_min == d_max:
            texte = fmt_jour(d_min, lg)
        elif d_min.month == d_max.month:
            texte = tr(lg, 'entre le %s %s et le %s', 'tussen %s %s en %s', 'between %s %s and %s') % (
                JOURS_LG[lg][d_min.weekday()], d_min.day, fmt_jour(d_max, lg))
        else:
            texte = tr(lg, 'entre le %s et le %s', 'tussen %s en %s', 'between %s and %s') % (
                fmt_jour(d_min, lg), fmt_jour(d_max, lg))
        compte = ''
        if minutes > 0:
            h, m = divmod(minutes, 60)
            compte = ('%d h %02d min' % (h, m)) if h else ('%d min' % m)
        return {'min': d_min, 'max': d_max, 'texte': texte, 'compte_a_rebours': compte,
                'expedition': depart}

    @api.model
    def vignette(self, tmpl):
        """Texte court pour les vignettes de la boutique : « 29 oct. – 2 nov. »."""
        try:
            # sudo : le visiteur anonyme n'a pas accès aux fiches fournisseurs
            p = self.promesse(self.delai_fournisseur(tmpl.sudo()))
        except Exception:
            _logger.warning("Délai de livraison de la vignette %s non calculé", tmpl.id, exc_info=True)
            return ''
        d1, d2 = p['min'], p['max']
        mois = MOIS_LG[langue(self.env)]
        if d1 == d2:
            return '%s %s' % (d1.day, mois[d1.month - 1])
        if d1.month == d2.month:
            return '%s – %s %s' % (d1.day, d2.day, mois[d2.month - 1])
        return '%s %s – %s %s' % (d1.day, mois[d1.month - 1], d2.day, mois[d2.month - 1])

    @api.model
    def franco_texte(self, website=None):
        """« 499 € HT » : seuil de livraison offerte, pour les bandeaux."""
        seuil, base = self.seuil_franco(website)
        lg = langue(self.env)
        txt = '%.0f' % seuil if float(seuil).is_integer() else '%.2f' % seuil
        if lg != 'en':
            txt = txt.replace('.', ',')
        if base == 'ht':
            mention = tr(lg, 'HT', 'excl. btw', 'excl. VAT')
        else:
            mention = tr(lg, 'TVAC', 'incl. btw', 'incl. VAT')
        return tr(lg, '%s € %s', '€ %s %s', '€%s %s') % (txt, mention)

    @api.model
    def seuil_franco(self, website=None):
        """(montant, base) : base 'ht' ou 'ttc'. Priorité à la règle « gratuit au-delà de »
        d'un mode de livraison publié du site, sinon le paramètre (HT)."""
        website = website or self.env['website'].get_current_website()
        if 'delivery.carrier' not in self.env:
            return self._param('franco_ht', 499.0), 'ht'
        Carrier = self.env['delivery.carrier'].sudo()
        dom = [('free_over', '=', True), ('amount', '>', 0), ('is_published', '=', True)]
        if 'website_id' in Carrier._fields and website:
            dom += ['|', ('website_id', '=', False), ('website_id', '=', website.id)]
        carrier = Carrier.search(dom, order='amount', limit=1)
        if carrier:
            return carrier.amount, 'ttc'
        return self._param('franco_ht', 499.0), 'ht'

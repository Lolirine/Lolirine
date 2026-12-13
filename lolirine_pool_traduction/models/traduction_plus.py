"""Compléments de la traduction automatique (12/2026).

1. Valeurs d'attribut (les choix cochés sur la fiche : type, dimension, modèle…)
   ``_cron_soumettre_valeurs`` envoie à Claude, par paquets, les valeurs des
   fiches publiées dont l'anglais ou le néerlandais est encore identique au
   français. Chaque valeur n'est envoyée qu'une fois pour un texte français
   donné (suivi dans ``lolirine.trad.valeur``) : une référence ou un nom de
   modèle, qui reste identique dans les trois langues, n'est donc pas renvoyé.

2. Noms de fiches périmés
   Le suivi par fiche retient le nom français qui a servi à la traduction
   (``nom_source``). ``_cron_soumettre_noms`` reprend les fiches déjà traduites
   dont le nom français a changé depuis (ou n'a jamais été retenu) : Claude
   reçoit le nom français et les deux traductions actuelles, garde celles qui
   sont fidèles et refait les autres.

Écriture : toujours par ``update_field_translations`` (fusion des langues dans
la colonne de traduction), qui ne touche pas au texte français.

Paramètres système (préfixe ``lolirine_pool_traduction.``) :
  valeurs_actif = True   active la tâche des valeurs d'attribut
  valeurs_max   = 400    nombre maximum de valeurs par envoi
  noms_actif    = True   active la tâche des noms périmés
  noms_max      = 400    nombre maximum de fiches par envoi
"""
import json
import logging
import re

import requests

from odoo import api, fields, models

from .traduction import SITE, URL_LOTS

_logger = logging.getLogger(__name__)

PAQUET_VALEURS = 50
PAQUET_NOMS = 40
ATTRIBUTS_EXCLUS = ('Marque',)

GLOSSAIRE = """Termes métier : pompe à chaleur = warmtepomp / heat pump ; filtre à sable = zandfilter / sand \
filter ; électrolyseur = zoutelektrolyse / salt chlorinator ; bâche (à bulles) = (bubbel)zeil / (bubble) cover ; \
bâche à barres = stangenafdekking / bar cover ; volet = rolluik / slatted cover ; bonde de fond = bodemafvoer / \
main drain ; buse de refoulement = inlaatmondstuk / return inlet ; prise balai = stofzuigeraansluiting / vacuum \
point ; pièces à sceller = inbouwonderdelen / built-in parts ; hivernage = overwintering / winterising ; \
robot = zwembadrobot / pool robot ; inox = RVS / stainless steel ; béton = beton / concrete ; panneau = paneel / \
panel ; liner = liner / liner ; membrane armée = gewapende folie / reinforced membrane ; à coller = te lijmen / \
solvent-weld ; à visser = te schroeven / screw-in ; fil. int. / filetage intérieur = binnendraad / female thread ; \
fil. ext. / filetage extérieur = buitendraad / male thread ; monophasé = eenfasig / single-phase ; triphasé = \
driefasig / three-phase ; CV = pk / HP ; rouleau = rol / roll ; meurtrière (de skimmer) = opening / opening."""

CONSIGNES_VALEURS = """Tu es traducteur pour Lolirine Pool Store (lolirinepoolstore.be), boutique belge de \
matériel de piscine, spa, wellness et arrosage. Tu reçois en JSON une liste de valeurs d'attribut en français : ce \
sont les choix que le client coche sur une fiche produit (type, dimension, modèle, parfum…). Le champ « attribut » \
donne le contexte.

Traduis chaque « texte » en néerlandais de Belgique et en anglais britannique.

Règles :
- Libellés courts de catalogue : pas de phrase, pas de point final, même niveau de détail que le français.
- Ne traduis jamais : marques, noms de gammes et de modèles, références, codes, nombres, unités, dimensions, \
normes. Garde la ponctuation et les séparateurs (« — », « - », « / », « · », parenthèses).
- Si rien n'est à traduire (référence, nom de modèle, nombre seul), renvoie le texte tel quel dans les deux langues.
- Garde la casse du français (majuscule initiale ou non).
- N'ajoute ni ne retire aucune information.
- """ + GLOSSAIRE + """

Réponds UNIQUEMENT par un objet JSON valide, sans texte autour :
{"traductions": [{"i": 0, "nl": "...", "en": "..."}]}
avec exactement un élément par valeur reçue, repéré par son « i »."""

CONSIGNES_NOMS = """Tu es traducteur pour Lolirine Pool Store (lolirinepoolstore.be), boutique belge de matériel \
de piscine, spa, wellness et arrosage. Tu reçois en JSON une liste de fiches produits : le nom français actuel \
(« fr »), la catégorie, et les noms néerlandais (« nl ») et anglais (« en ») actuellement affichés, qui ont pu être \
traduits à partir d'un ancien nom français.

Pour chaque fiche, donne le nom en néerlandais de Belgique et en anglais britannique :
- si le nom actuel dans une langue est une traduction fidèle et correcte du nom français actuel, renvoie-le tel \
quel, sans le retoucher ;
- sinon (traduction d'un ancien nom, information manquante ou en trop, « nl » ou « en » vide, texte resté en \
français), retraduis à partir du nom français actuel.

Règles :
- Ne traduis jamais : marques, noms de gammes et de modèles, références, codes, nombres, unités, dimensions, normes.
- Même structure et même niveau de détail que le nom français ; n'ajoute ni ne retire aucune information.
- """ + GLOSSAIRE + """

Réponds UNIQUEMENT par un objet JSON valide, sans texte autour :
{"traductions": [{"i": 0, "nl": "...", "en": "..."}]}
avec exactement un élément par fiche reçue, repéré par son « i »."""


def _plausible(source, traduction):
    """Garde-fou : une traduction vide, sur plusieurs lignes ou démesurée est refusée."""
    if not isinstance(traduction, str):
        return False
    t = traduction.strip()
    return bool(t) and '\n' not in t and len(t) <= 3 * len(source) + 25


class LolirineTradValeur(models.Model):
    _name = 'lolirine.trad.valeur'
    _description = "Traduction automatique : suivi par valeur d'attribut"
    _order = 'write_date desc'

    value_id = fields.Many2one('product.attribute.value', 'Valeur', required=True, index=True, ondelete='cascade')
    attribute_id = fields.Many2one(related='value_id.attribute_id', string='Attribut', store=True)
    source = fields.Char('Français envoyé')
    nl = fields.Char('Néerlandais reçu')
    en = fields.Char('Anglais reçu')
    state = fields.Selection([('envoye', 'Envoyée'), ('fait', 'Traduite'), ('erreur', 'Erreur')],
                             'État', default='envoye', index=True)
    essais = fields.Integer(default=0)
    erreur = fields.Char()
    lot_id = fields.Many2one('lolirine.trad.lot', 'Lot', index=True, ondelete='set null')


class LolirineTradFichePlus(models.Model):
    _inherit = 'lolirine.trad.fiche'

    nom_source = fields.Char('Nom français traduit')
    nom_lot_id = fields.Many2one('lolirine.trad.lot', 'Lot de révision du nom', index=True, ondelete='set null')
    nom_essais = fields.Integer(default=0)


class LolirineTradLotPlus(models.Model):
    _inherit = 'lolirine.trad.lot'

    type = fields.Selection([('fiches', 'Fiches'), ('valeurs', "Valeurs d'attribut"), ('noms', 'Noms périmés')],
                            'Type', default='fiches', index=True)
    contenu = fields.Text('Contenu envoyé (JSON)')

    # ── outils communs ────────────────────────────────────────────────────
    def _envoyer(self, type_lot, consignes, paquets, cle_liste):
        """paquets : liste de listes d'éléments (dict avec « texte » ou « fr »). Crée le lot, ou renvoie False."""
        modele = self._param('modele') or self._param_ia('model') or 'claude-sonnet-5-5'
        requetes, contenu = [], {}
        for k, paquet in enumerate(paquets):
            cid = '%s-%d' % (type_lot, k)
            contenu[cid] = paquet
            charge = {cle_liste: [dict({c: v for c, v in el.items() if c not in ('ids', 'suivi', 'modele', 'emp')}, i=i)
                                  for i, el in enumerate(paquet)]}
            requetes.append({
                'custom_id': cid,
                'params': {
                    'model': modele,
                    'max_tokens': 16000,
                    'system': [{'type': 'text', 'text': consignes, 'cache_control': {'type': 'ephemeral'}}],
                    'messages': [{'role': 'user', 'content': json.dumps(charge, ensure_ascii=False)}],
                },
            })
        rep = requests.post(URL_LOTS, headers=self._entetes(), json={'requests': requetes}, timeout=120)
        if rep.status_code >= 300:
            _logger.error("Traduction (%s) : envoi du lot refusé (%s) %s", type_lot, rep.status_code, rep.text[:500])
            return False
        return self.create({'name': rep.json().get('id'), 'type': type_lot,
                            'nb_fiches': sum(len(p) for p in paquets),
                            'contenu': json.dumps(contenu, ensure_ascii=False)})

    # ── 1. valeurs d'attribut ─────────────────────────────────────────────
    @api.model
    def _valeurs_a_traiter(self, limite):
        """[(id, attribut, français)] : valeurs des fiches publiées non traduites en nl ou en."""
        self.env.flush_all()
        self.env.cr.execute("""
            SELECT DISTINCT p.product_attribute_value_id
            FROM product_template_attribute_value p
            JOIN product_template t ON t.id = p.product_tmpl_id
            WHERE t.active AND t.is_published AND t.sale_ok AND (t.website_id IS NULL OR t.website_id = %s)
            ORDER BY 1""", (SITE,))
        ids = [r[0] for r in self.env.cr.fetchall()]
        Val = self.env['product.attribute.value'].sudo()
        fr = {v.id: (v.attribute_id.name, v.name) for v in Val.with_context(lang='fr_BE').browse(ids)}
        nl = {v.id: v.name for v in Val.with_context(lang='nl_BE').browse(ids)}
        en = {v.id: v.name for v in Val.with_context(lang='en_GB').browse(ids)}
        suivis = {s.value_id.id: s for s in self.env['lolirine.trad.valeur'].sudo().search([])}
        res = []
        for vid in ids:
            attribut, texte = fr[vid]
            if attribut in ATTRIBUTS_EXCLUS or not texte or not re.search(r'[A-Za-zÀ-ÿ]{3}', texte):
                continue
            if nl[vid] != texte and en[vid] != texte:
                continue                                   # déjà traduite dans les deux langues
            s = suivis.get(vid)
            if s and s.source == texte and (s.state in ('envoye', 'fait') or s.essais >= 3):
                continue                                   # déjà soumise pour ce texte français
            res.append((vid, attribut, texte))
            if len(res) >= limite:
                break
        return res

    @api.model
    def _cron_soumettre_valeurs(self):
        if self._param('valeurs_actif') != 'True':
            return
        if self.search_count([('state', '=', 'en_cours'), ('type', '=', 'valeurs')]):
            return
        valeurs = self._valeurs_a_traiter(int(self._param('valeurs_max', '400') or 400))
        if not valeurs:
            _logger.info("Traduction des valeurs d'attribut : plus rien à traduire")
            return
        groupes = {}                                       # un même texte n'est envoyé qu'une fois
        for vid, attribut, texte in valeurs:
            groupes.setdefault((attribut, texte), []).append(vid)
        elements = [{'ids': ids, 'attribut': a, 'texte': t} for (a, t), ids in groupes.items()]
        paquets = [elements[i:i + PAQUET_VALEURS] for i in range(0, len(elements), PAQUET_VALEURS)]
        lot = self._envoyer('valeurs', CONSIGNES_VALEURS, paquets, 'valeurs')
        if not lot:
            return
        Suivi = self.env['lolirine.trad.valeur'].sudo()
        existants = {s.value_id.id: s for s in Suivi.search([('value_id', 'in', [v[0] for v in valeurs])])}
        for vid, _attribut, texte in valeurs:
            vals = {'source': texte, 'state': 'envoye', 'lot_id': lot.id, 'erreur': False, 'nl': False, 'en': False}
            if vid in existants:
                existants[vid].write(dict(vals, essais=existants[vid].essais + 1))
            else:
                Suivi.create(dict(vals, value_id=vid, essais=1))
        _logger.info("Traduction : lot %s envoyé (%d valeurs d'attribut)", lot.name, len(valeurs))

    def _appliquer_valeurs(self, elements, par_i):
        Val = self.env['product.attribute.value'].sudo()
        Suivi = self.env['lolirine.trad.valeur'].sudo()
        ok = ko = 0
        for i, el in enumerate(elements):
            t = par_i.get(i) or {}
            suivis = Suivi.search([('value_id', 'in', el['ids'])])
            if not (_plausible(el['texte'], t.get('nl')) and _plausible(el['texte'], t.get('en'))):
                suivis.write({'state': 'erreur', 'erreur': 'traduction absente ou refusée'})
                ko += len(el['ids'])
                continue
            t_nl, t_en = t['nl'].strip(), t['en'].strip()
            for val in Val.browse(el['ids']).exists():
                fr = val.with_context(lang='fr_BE')
                if fr.name != el['texte']:
                    continue                               # le français a changé depuis l'envoi : on ne touche à rien
                maj = {}
                if val.with_context(lang='nl_BE').name in (False, '', fr.name) and t_nl != fr.name:
                    maj['nl_BE'] = t_nl
                if val.with_context(lang='en_GB').name in (False, '', fr.name) and t_en != fr.name:
                    maj['en_GB'] = t_en
                if maj:
                    fr.update_field_translations('name', maj)
                ok += 1
            suivis.write({'state': 'fait', 'erreur': False, 'nl': t_nl, 'en': t_en})
        return ok, ko

    def _echec_valeurs(self, elements, raison):
        ids = [vid for el in elements for vid in el['ids']]
        self.env['lolirine.trad.valeur'].sudo().search([('value_id', 'in', ids)]).write(
            {'state': 'erreur', 'erreur': raison[:250]})
        return len(ids)

    # ── 2. noms de fiches périmés ─────────────────────────────────────────
    @api.model
    def _noms_a_traiter(self, limite):
        """[(id du suivi, id de la fiche)] : fiches traduites dont le nom français a changé depuis."""
        self.env.flush_all()
        self.env.cr.execute("""
            SELECT f.id, t.id
            FROM lolirine_trad_fiche f
            JOIN product_template t ON t.id = f.product_tmpl_id
            WHERE f.state = 'fait' AND COALESCE(f.nom_essais, 0) < 3
              AND t.active AND t.is_published AND t.sale_ok AND (t.website_id IS NULL OR t.website_id = %s)
              AND COALESCE(f.nom_source, '') != COALESCE(t.name->>'fr_BE', t.name->>'en_US', '')
            ORDER BY t.id LIMIT %s""", (SITE, limite))
        return self.env.cr.fetchall()

    @api.model
    def _cron_soumettre_noms(self):
        if self._param('noms_actif') != 'True':
            return
        if self.search_count([('state', '=', 'en_cours'), ('type', '=', 'noms')]):
            return
        lignes = self._noms_a_traiter(int(self._param('noms_max', '400') or 400))
        if not lignes:
            _logger.info("Traduction : aucun nom de fiche à réviser")
            return
        Tmpl = self.env['product.template'].sudo()
        elements = []
        for suivi_id, tid in lignes:
            fr = Tmpl.with_context(lang='fr_BE').browse(tid)
            nl = Tmpl.with_context(lang='nl_BE').browse(tid).name
            en = Tmpl.with_context(lang='en_GB').browse(tid).name
            categ = fr.public_categ_ids.filtered(lambda c: c.website_id.id in (False, SITE))[:1]
            elements.append({'ids': [tid], 'suivi': suivi_id, 'fr': fr.name,
                             'categorie': categ.display_name if categ else '',
                             'nl': '' if nl == fr.name else (nl or ''), 'en': '' if en == fr.name else (en or '')})
        paquets = [elements[i:i + PAQUET_NOMS] for i in range(0, len(elements), PAQUET_NOMS)]
        lot = self._envoyer('noms', CONSIGNES_NOMS, paquets, 'fiches')
        if not lot:
            return
        for suivi in self.env['lolirine.trad.fiche'].sudo().browse([l[0] for l in lignes]):
            suivi.write({'nom_lot_id': lot.id, 'nom_essais': suivi.nom_essais + 1})
        _logger.info("Traduction : lot %s envoyé (%d noms de fiches à réviser)", lot.name, len(lignes))

    def _appliquer_noms(self, elements, par_i):
        Tmpl = self.env['product.template'].sudo()
        Suivi = self.env['lolirine.trad.fiche'].sudo()
        ok = ko = 0
        for i, el in enumerate(elements):
            t = par_i.get(i) or {}
            tmpl = Tmpl.browse(el['ids'][0]).exists()
            if not tmpl:
                continue
            fr = tmpl.with_context(lang='fr_BE')
            if fr.name != el['fr']:
                Suivi.browse(el['suivi']).exists().write({'nom_essais': 0})
                continue                                   # renommée entre-temps : reprise au passage suivant
            if not (_plausible(el['fr'], t.get('nl')) and _plausible(el['fr'], t.get('en'))):
                ko += 1
                continue
            fr.update_field_translations('name', {'nl_BE': t['nl'].strip(), 'en_GB': t['en'].strip()})
            Suivi.browse(el['suivi']).exists().write({'nom_source': el['fr'], 'nom_essais': 0})
            ok += 1
        return ok, ko

    # ── récupération des lots « valeurs » et « noms » ─────────────────────
    def _recuperer_plus(self):
        self.ensure_one()
        entetes = self._entetes()
        rep = requests.get('%s/%s' % (URL_LOTS, self.name), headers=entetes, timeout=60)
        rep.raise_for_status()
        info = rep.json()
        if info.get('processing_status') != 'ended':
            return
        res = requests.get(info['results_url'], headers=entetes, timeout=300)
        res.raise_for_status()
        contenu = json.loads(self.contenu or '{}')
        appliquer = getattr(self, '_appliquer_%s' % self.type)
        ok = ko = t_in = t_out = 0
        for ligne in res.text.splitlines():
            if not ligne.strip():
                continue
            r = json.loads(ligne)
            elements = contenu.get(r.get('custom_id')) or []
            resultat = r.get('result') or {}
            echec = getattr(self, '_echec_%s' % self.type, None)
            if resultat.get('type') != 'succeeded':
                ko += echec(elements, json.dumps(resultat)) if echec else len(elements)
                self.env.cr.commit()
                continue
            message = resultat['message']
            usage = message.get('usage') or {}
            t_in += (usage.get('input_tokens') or 0) + (usage.get('cache_read_input_tokens') or 0) \
                + (usage.get('cache_creation_input_tokens') or 0)
            t_out += usage.get('output_tokens') or 0
            texte = ''.join(b.get('text', '') for b in message.get('content', []) if b.get('type') == 'text')
            try:
                donnees = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', texte.strip()))
                par_i = {int(x['i']): x for x in donnees.get('traductions') or [] if isinstance(x, dict) and 'i' in x}
                n_ok, n_ko = appliquer(elements, par_i)
                ok += n_ok
                ko += n_ko
            except Exception as e:  # noqa: BLE001
                _logger.exception("Traduction : paquet %s du lot %s non appliqué", r.get('custom_id'), self.name)
                self.env.cr.rollback()
                self.env.invalidate_all()
                ko += echec(elements, str(e)) if echec else len(elements)
                # trace pour le diagnostic : motif d'arrêt de la réponse et début du texte reçu
                self.note = ('%s\n%s : %s | arrêt : %s | %s' % (
                    self.note or '', r.get('custom_id'), e, message.get('stop_reason'), texte[:400]))[-3000:]
            self.env.cr.commit()
        self.write({'state': 'termine', 'nb_ok': ok, 'nb_erreurs': ko,
                    'tokens_entree': t_in, 'tokens_sortie': t_out})
        self.env.cr.commit()
        _logger.info("Traduction : lot %s (%s) terminé — %d traduits, %d refusés", self.name, self.type, ok, ko)

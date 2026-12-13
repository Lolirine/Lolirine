"""Traduction du référencement et des textes hors fiches (12/2026).

Constat : sur les versions néerlandaise et anglaise du Pool Store, les titres et
descriptions Google des pages et des catégories étaient restés en français, ainsi
que les menus déroulants et les textes de catégorie. Sur une catégorie, le grand
titre (H1) reprend le titre Google : il était donc en français lui aussi.

1. Titres et descriptions Google (« seo »)
   Pages du site (champs portés par la vue) et catégories de la boutique.
   Suivi dans ``lolirine.trad.texte`` par empreinte du couple titre + description
   français : un texte français modifié plus tard est retraduit. Au premier
   passage, un enregistrement déjà traduit dans les deux langues est accepté tel
   quel (rien n'est envoyé ni remplacé).

2. Textes HTML (« termes »)
   Description et bas de page des catégories, contenu des menus déroulants.
   Traduction phrase par phrase par les « termes » d'Odoo ; une traduction dont
   les balises ne correspondent pas à l'original est refusée. La mémoire de
   traduction sert de suivi : un terme déjà traduit n'est jamais renvoyé.

Écriture : toujours par ``update_field_translations`` ; le français n'est pas modifié.

Paramètres système (préfixe ``lolirine_pool_traduction.``) :
  seo_actif  = True   active la tâche
  seo_max    = 200    titres/descriptions par envoi
  termes_max = 400    termes HTML par envoi
"""
import logging
import re

from odoo import api, fields, models

from .traduction import SITE, LANGUES, _balises, _empreinte, _sans_balises
from .traduction_plus import GLOSSAIRE

_logger = logging.getLogger(__name__)

PAQUET_SEO = 8          # petits paquets : à 20 éléments, la réponse du premier essai a dépassé la limite de longueur
PAQUET_TERMES = 40
CHAMPS_SEO = ('website_meta_title', 'website_meta_description')
CHAMPS_TERMES = (
    ('product.public.category', ('website_description', 'website_footer')),
    ('website.menu', ('mega_menu_content',)),
)

CONSIGNES_SEO = """Tu es rédacteur web et traducteur pour Lolirine Pool Store (lolirinepoolstore.be), boutique \
belge de matériel de piscine, spa, wellness et arrosage. Tu reçois en JSON une liste de pages ou de catégories de \
la boutique avec leur titre Google (« titre ») et leur description Google (« description ») en français. « nom » et \
« type » donnent le contexte.

Pour chaque élément, donne le titre et la description en néerlandais de Belgique (vouvoiement « u ») et en anglais \
britannique.

Règles :
- Titre : 60 caractères maximum, espaces compris. S'il se termine par « | Lolirine Pool Store » ou « | Lolirine », \
garde ce suffixe tel quel. La partie avant le suffixe sert aussi de grand titre de la page : elle doit se lire \
naturellement, avec les mots qu'un client tape dans Google dans cette langue (zwembad, warmtepomp, zwembadrobot… ; \
pool, heat pump, pool robot…).
- Description : environ 150 caractères, 160 au maximum, même contenu que le français (produits, avantage, \
livraison ou conseil). N'ajoute aucune promesse, aucun prix ni aucune information absente du français.
- Écris directement le résultat final : aucun raisonnement, aucun comptage de caractères, aucun brouillon, aucune \
variante, aucun commentaire.
- Ne traduis jamais : marques, noms de gammes et de modèles, références, nombres, unités.
- HT = excl. btw / excl. VAT ; TVAC/TTC = incl. btw / incl. VAT.
- Si « titre » ou « description » est vide dans l'entrée, renvoie "" pour ce champ.
- """ + GLOSSAIRE + """

Réponds UNIQUEMENT par un objet JSON valide, sans texte autour :
{"traductions": [{"i": 0, "nl": {"titre": "...", "description": "..."}, "en": {"titre": "...", "description": "..."}}]}
avec exactement un élément par entrée reçue, repéré par son « i »."""

CONSIGNES_TERMES = """Tu es traducteur pour Lolirine Pool Store (lolirinepoolstore.be), boutique belge de matériel \
de piscine, spa, wellness et arrosage. Tu reçois en JSON une liste de fragments de texte du site en français : \
entrées de menus déroulants (noms de rayons, « 58 produits »), textes de présentation et conseils des catégories.

Traduis chaque « texte » en néerlandais de Belgique (vouvoiement « u ») et en anglais britannique.

Règles :
- Un fragment peut contenir des balises HTML : garde exactement les mêmes balises, dans le même ordre, avec les \
mêmes attributs ; ne traduis que le texte. Garde les entités HTML (&amp; etc.).
- Ne traduis jamais : marques, noms de gammes et de modèles, références, nombres, unités, normes.
- Garde la casse du français (MAJUSCULES, majuscule initiale).
- N'ajoute ni ne retire aucune information.
- « N produits » = « N producten » / « N products » ; « 1 produit » = « 1 product » / « 1 product ».
- HT = excl. btw / excl. VAT ; TVAC/TTC = incl. btw / incl. VAT.
- """ + GLOSSAIRE + """

Réponds UNIQUEMENT par un objet JSON valide, sans texte autour :
{"traductions": [{"i": 0, "nl": "...", "en": "..."}]}
avec exactement un élément par fragment reçu, repéré par son « i »."""


class LolirineTradMemoireEchecs(models.Model):
    _inherit = 'lolirine.trad.memoire'

    echecs = fields.Integer('Traductions refusées', default=0)


class LolirineTradTexte(models.Model):
    _name = 'lolirine.trad.texte'
    _description = 'Traduction automatique : suivi des titres et descriptions Google'
    _order = 'write_date desc'

    modele = fields.Char('Modèle', required=True, index=True)
    res_id = fields.Integer('Identifiant', required=True, index=True)
    nom = fields.Char('Page ou catégorie')
    empreinte = fields.Char('Empreinte du français')
    state = fields.Selection([('envoye', 'Envoyé'), ('fait', 'Traduit'), ('erreur', 'Erreur')],
                             'État', default='envoye', index=True)
    essais = fields.Integer(default=0)
    erreur = fields.Char()
    lot_id = fields.Many2one('lolirine.trad.lot', 'Lot', index=True, ondelete='set null')


class LolirineTradLotSeo(models.Model):
    _inherit = 'lolirine.trad.lot'

    type = fields.Selection(selection_add=[('seo', 'Titres et descriptions Google'), ('termes', 'Textes HTML')],
                            ondelete={'seo': 'set default', 'termes': 'set default'})

    # ── 1. titres et descriptions Google ──────────────────────────────────
    @api.model
    def _seo_enregistrements(self):
        """[(type lisible, enregistrement)] : vues des pages du site et catégories de la boutique."""
        pages = self.env['website.page'].sudo().search([('website_id', '=', SITE)])
        categs = self.env['product.public.category'].sudo().search([('website_id', 'in', [False, SITE])])
        return [('page', p.view_id.sudo(), p.url) for p in pages if p.view_id] + \
               [('catégorie', c, c.with_context(lang='fr_BE').display_name) for c in categs]

    @api.model
    def _seo_a_traiter(self, limite):
        Suivi = self.env['lolirine.trad.texte'].sudo()
        suivis = {(s.modele, s.res_id): s for s in Suivi.search([])}
        res = []
        for genre, rec, nom in self._seo_enregistrements():
            fr = rec.with_context(lang='fr_BE')
            titre, meta = fr.website_meta_title or '', fr.website_meta_description or ''
            if not titre and not meta:
                continue
            emp = _empreinte(titre + '\n' + meta)
            s = suivis.get((rec._name, rec.id))
            if s and s.empreinte == emp and (
                    s.state == 'fait' or s.essais >= 3
                    or (s.state == 'envoye' and s.lot_id.state == 'en_cours')):
                continue                                   # « envoyé » dans un lot terminé = resté sans réponse : repris
            if not s:
                deja = all(rec.with_context(lang=lang)[c] and rec.with_context(lang=lang)[c] != fr[c]
                           for lang in LANGUES.values() for c in CHAMPS_SEO if fr[c])
                if deja:                                   # déjà traduit à la main : accepté tel quel
                    Suivi.create({'modele': rec._name, 'res_id': rec.id, 'nom': nom, 'empreinte': emp,
                                  'state': 'fait'})
                    continue
            res.append({'ids': [rec.id], 'modele': rec._name, 'emp': emp, 'type': genre, 'nom': nom,
                        'titre': titre, 'description': meta})
            if len(res) >= limite:
                break
        return res

    def _envoyer_seo(self):
        elements = self._seo_a_traiter(int(self._param('seo_max', '200') or 200))
        if not elements:
            return
        paquets = [elements[i:i + PAQUET_SEO] for i in range(0, len(elements), PAQUET_SEO)]
        # « modele » et « emp » servent au retour : ils ne sont pas envoyés à Claude
        lot = self._envoyer('seo', CONSIGNES_SEO, paquets, 'elements')
        if not lot:
            return
        Suivi = self.env['lolirine.trad.texte'].sudo()
        for el in elements:
            s = Suivi.search([('modele', '=', el['modele']), ('res_id', '=', el['ids'][0])], limit=1)
            vals = {'nom': el['nom'], 'empreinte': el['emp'], 'state': 'envoye', 'lot_id': lot.id, 'erreur': False}
            if s:
                s.write(dict(vals, essais=s.essais + 1))
            else:
                Suivi.create(dict(vals, modele=el['modele'], res_id=el['ids'][0], essais=1))
        _logger.info("Traduction : lot %s envoyé (%d titres/descriptions Google)", lot.name, len(elements))

    def _echec_seo(self, elements, raison):
        Suivi = self.env['lolirine.trad.texte'].sudo()
        for el in elements:
            Suivi.search([('modele', '=', el['modele']), ('res_id', '=', el['ids'][0])], limit=1).write(
                {'state': 'erreur', 'erreur': raison[:250]})
        return len(elements)

    def _appliquer_seo(self, elements, par_i):
        Suivi = self.env['lolirine.trad.texte'].sudo()
        ok = ko = 0
        for i, el in enumerate(elements):
            rec = self.env[el['modele']].sudo().browse(el['ids'][0]).exists()
            s = Suivi.search([('modele', '=', el['modele']), ('res_id', '=', el['ids'][0])], limit=1)
            if not rec:
                continue
            fr = rec.with_context(lang='fr_BE')
            titre, meta = fr.website_meta_title or '', fr.website_meta_description or ''
            if _empreinte(titre + '\n' + meta) != el['emp']:
                s.write({'state': 'erreur', 'erreur': 'français modifié depuis l\'envoi', 'essais': 0})
                continue
            t = par_i.get(i) or {}
            t_nl, t_en = t.get('nl') or {}, t.get('en') or {}
            maj_titre, maj_meta, refus = {}, {}, ''
            for lang, tr in (('nl_BE', t_nl), ('en_GB', t_en)):
                v_t = (tr.get('titre') or '').strip() if isinstance(tr, dict) else ''
                v_m = (tr.get('description') or '').strip() if isinstance(tr, dict) else ''
                if titre:
                    if not v_t or '\n' in v_t or len(v_t) > 75:
                        refus = 'titre %s absent ou trop long' % lang
                    maj_titre[lang] = v_t
                if meta:
                    if not v_m or len(v_m) > 220:
                        refus = 'description %s absente ou trop longue' % lang
                    maj_meta[lang] = v_m
            if refus:
                s.write({'state': 'erreur', 'erreur': refus})
                ko += 1
                continue
            if maj_titre:
                fr.update_field_translations('website_meta_title', maj_titre)
            if maj_meta:
                fr.update_field_translations('website_meta_description', maj_meta)
            s.write({'state': 'fait', 'erreur': False})
            ok += 1
        return ok, ko

    # ── 2. textes HTML (termes) ───────────────────────────────────────────
    @api.model
    def _termes_enregistrements(self):
        res = []
        for modele, champs in CHAMPS_TERMES:
            dom = [('website_id', '=', SITE)] if modele == 'website.menu' else [('website_id', 'in', [False, SITE])]
            for rec in self.env[modele].sudo().search(dom):
                for champ in champs:
                    if champ in rec._fields and rec.with_context(lang='fr_BE')[champ]:
                        res.append((rec, champ))
        return res

    @api.model
    def _termes_manquants_champ(self, rec, champ):
        """Termes source du champ non traduits en nl ou en."""
        lst, _ctx = rec.with_context(lang='fr_BE').get_field_translations(champ, langs=list(LANGUES.values()))
        manque = []
        for t in lst:
            src = t['source']
            if not re.search(r'[A-Za-zÀ-ÿ]{2}', _sans_balises(src)):
                continue
            if (not t['value'] or t['value'] == src) and src not in manque:
                manque.append(src)
        return manque

    @api.model
    def _appliquer_memoire_termes(self):
        """Pose sur les champs HTML les traductions déjà en mémoire. Renvoie le nombre de champs mis à jour."""
        memoire = self.env['lolirine.trad.memoire'].sudo()
        n = 0
        for rec, champ in self._termes_enregistrements():
            manque = self._termes_manquants_champ(rec, champ)
            connus = memoire.chercher(manque)
            if not connus:
                continue
            fr = rec.with_context(lang='fr_BE')
            lst, _ctx = fr.get_field_translations(champ, langs=list(LANGUES.values()))
            actuel = {(t['lang'], t['source']): t['value'] for t in lst}
            maj = {'nl_BE': {}, 'en_GB': {}}
            for src, (t_nl, t_en) in connus.items():
                for lang, v in (('nl_BE', t_nl), ('en_GB', t_en)):
                    a = actuel.get((lang, src))
                    if (not a or a == src) and v != src:
                        maj[lang][src] = v
            maj = {k: v for k, v in maj.items() if v}
            if maj:
                fr.update_field_translations(champ, maj)
                n += 1
        return n

    def _envoyer_termes(self):
        memoire = self.env['lolirine.trad.memoire'].sudo()
        tous = []
        for rec, champ in self._termes_enregistrements():
            for src in self._termes_manquants_champ(rec, champ):
                if src not in tous:
                    tous.append(src)
        if not tous:
            return
        vus = {m.empreinte: m for m in memoire.search([('empreinte', 'in', [_empreinte(t) for t in tous])])}
        a_envoyer = []
        for t in tous:
            m = vus.get(_empreinte(t))
            if m and ((m.nl and m.en) or m.echecs >= 2):
                continue                                   # déjà traduit, ou refusé deux fois : on n'insiste pas
            a_envoyer.append(t)
        a_envoyer = a_envoyer[:int(self._param('termes_max', '400') or 400)]
        if not a_envoyer:
            return
        elements = [{'ids': [], 'texte': t} for t in a_envoyer]
        paquets = [elements[i:i + PAQUET_TERMES] for i in range(0, len(elements), PAQUET_TERMES)]
        lot = self._envoyer('termes', CONSIGNES_TERMES, paquets, 'fragments')
        if lot:
            _logger.info("Traduction : lot %s envoyé (%d termes HTML)", lot.name, len(a_envoyer))

    def _appliquer_termes(self, elements, par_i):
        memoire = self.env['lolirine.trad.memoire'].sudo()
        bons, ok, ko = {}, 0, 0
        for i, el in enumerate(elements):
            src = el['texte']
            t = par_i.get(i) or {}
            t_nl, t_en = t.get('nl'), t.get('en')
            ref = _balises(src)
            if (isinstance(t_nl, str) and isinstance(t_en, str) and t_nl.strip() and t_en.strip()
                    and ref is not None and _balises(t_nl) == ref and _balises(t_en) == ref
                    and max(len(t_nl), len(t_en)) <= 3 * len(src) + 40):
                bons[src] = (t_nl, t_en)
                ok += 1
            else:
                m = memoire.search([('empreinte', '=', _empreinte(src))], limit=1)
                if m:
                    m.echecs += 1
                else:
                    memoire.create({'empreinte': _empreinte(src), 'source': src, 'echecs': 1})
                ko += 1
        if bons:
            anciens = memoire.search([('empreinte', 'in', [_empreinte(s) for s in bons]), ('nl', '=', False)])
            for m in anciens:                              # terme d'abord refusé, maintenant accepté
                m.write({'nl': bons[m.source][0], 'en': bons[m.source][1]})
            memoire.retenir(bons)
        self._appliquer_memoire_termes()
        return ok, ko

    # ── tâche planifiée ───────────────────────────────────────────────────
    @api.model
    def _cron_soumettre_seo(self):
        if self._param('seo_actif') != 'True':
            return
        if not self.search_count([('state', '=', 'en_cours'), ('type', '=', 'seo')]):
            self._envoyer_seo()
            self.env.cr.commit()
        if not self.search_count([('state', '=', 'en_cours'), ('type', '=', 'termes')]):
            self._appliquer_memoire_termes()
            self._envoyer_termes()

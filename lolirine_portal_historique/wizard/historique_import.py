# -*- coding: utf-8 -*-
"""Import de l'historique du garde-meuble depuis une sauvegarde SQL de www.lolirine.be.

La sauvegarde (fichier .sql ou .sql.gz du dossier « backups » du site) est lue directement :
seules les tables clients, contrats, contrat_boxes, factures et facture_lignes sont utilisées,
et seules les colonnes utiles sont reprises (aucune donnée d'identité : pas de numéro de carte
ni de registre national). Les factures reprises sont celles émises par l'ancienne plateforme,
avant le 01/01/2026 ; celles de 2026 viennent d'Odoo et y sont déjà.

L'import est rejouable : chaque passage remplace l'historique importé précédemment.
"""
import base64
import gzip
import re
import unicodedata
from collections import defaultdict
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import UserError

TABLES = ('clients', 'contrats', 'contrat_boxes', 'factures', 'facture_lignes')
DATE_LIMITE = '2026-01-01'
MOTS_CIVILITE = {'monsieur', 'madame', 'mademoiselle', 'melle', 'mlle', 'mme', 'mr', 'm', 'mrs', 'ms',
                 'docteur', 'dr', 'maitre', 'me', 'famille', 'et'}
FORMES_SOCIETE = {'srl', 'sprl', 'sa', 'scrl', 'sc', 'asbl', 'bv', 'bvba', 'nv', 'sas', 'sarl', 'sca', 'snc', 'comm', 'v'}


# ------------------------------------------------------------------ lecture du fichier SQL
def _colonnes(sql, table):
    m = re.search(r"CREATE TABLE `%s` \((.*?)\n\) ENGINE" % table, sql, re.S)
    if not m:
        return None
    return re.findall(r"^\s*`(\w+)`", m.group(1), re.M)


def _valeurs(s):
    """Découpe le VALUES (...),(...) d'un INSERT MySQL en listes de valeurs."""
    lignes, i, n = [], 0, len(s)
    echappements = {'n': '\n', 'r': '\r', 't': '\t', '0': '\0'}
    while i < n:
        if s[i] != '(':
            i += 1
            continue
        ligne, i = [], i + 1
        while True:
            while s[i] == ' ':
                i += 1
            if s[i] == "'":
                i += 1
                morceaux = []
                while True:
                    c = s[i]
                    if c == '\\':
                        morceaux.append(echappements.get(s[i + 1], s[i + 1]))
                        i += 2
                    elif c == "'":
                        if s[i + 1] == "'":
                            morceaux.append("'")
                            i += 2
                        else:
                            i += 1
                            break
                    else:
                        morceaux.append(c)
                        i += 1
                ligne.append(''.join(morceaux))
            else:
                j = i
                while s[j] not in ',)':
                    j += 1
                v = s[i:j].strip()
                i = j
                ligne.append(None if v == 'NULL' else v)
            if s[i] == ',':
                i += 1
                continue
            i += 1  # ')'
            break
        lignes.append(ligne)
    return lignes


def lire_sauvegarde(contenu):
    """{table: [dict, ...]} pour les tables utiles d'une sauvegarde SQL (texte)."""
    donnees = {}
    for table in TABLES:
        cols = _colonnes(contenu, table)
        if not cols:
            raise UserError(_("La table « %s » est absente du fichier : ce n'est pas une sauvegarde de www.lolirine.be.") % table)
        lignes = []
        motif = re.compile(r"INSERT INTO `%s` (?:\([^)]*\) )?VALUES (.*?);\n" % table, re.S)
        for m in motif.finditer(contenu):
            for v in _valeurs(m.group(1)):
                lignes.append(dict(zip(cols, v)))
        donnees[table] = lignes
    return donnees


# ------------------------------------------------------------------ rapprochement des clients
def _sans_accents(s):
    return ''.join(c for c in unicodedata.normalize('NFKD', s or '') if not unicodedata.combining(c))


def cle_nom(s, retirer=MOTS_CIVILITE):
    mots = re.findall(r"[a-z0-9]+", _sans_accents(s).lower())
    mots = [m for m in mots if m not in retirer]
    return ' '.join(sorted(mots))


def _date(v):
    if not v or v.startswith('0000'):
        return False
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        return False


def _nombre(v, defaut=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return defaut


class HistoriqueImport(models.TransientModel):
    _name = 'lolirine.historique.import'
    _description = "Importer l'historique de www.lolirine.be"

    fichier = fields.Binary('Sauvegarde SQL de lolirine.be', required=True,
                            help="Fichier .sql ou .sql.gz du dossier « backups » du site (le plus récent).")
    nom_fichier = fields.Char('Nom du fichier')
    resultat = fields.Text('Résultat', readonly=True)
    etat = fields.Selection([('choix', 'Choix'), ('fait', 'Fait')], default='choix')

    # ------------------------------------------------------------------
    def _index_partenaires(self):
        Partner = self.env['res.partner'].with_context(active_test=False)
        partenaires = Partner.search([])
        par_email, par_nom, par_societe = defaultdict(list), defaultdict(list), defaultdict(list)
        for p in partenaires:
            if p.email:
                for e in re.split(r'[;,\s]+', p.email.lower()):
                    if e:
                        par_email[e].append(p)
            if p.name:
                par_nom[cle_nom(p.name)].append(p)
                if p.is_company:
                    par_societe[cle_nom(p.name, FORMES_SOCIETE)].append(p)
        return par_email, par_nom, par_societe

    @staticmethod
    def _meilleur(candidats):
        """Parmi plusieurs fiches, la fiche « principale » : sans parent, active, la plus ancienne."""
        if not candidats:
            return None
        return sorted(candidats, key=lambda p: (bool(p.parent_id), not p.active, p.id))[0].commercial_partner_id

    def _trouver_partenaire(self, client, index):
        par_email, par_nom, par_societe = index
        email = (client.get('email') or '').strip().lower()
        if email and par_email.get(email):
            return self._meilleur(par_email[email]), 'e-mail'
        societe = (client.get('societe') or '').strip()
        if societe:
            cle = cle_nom(societe, FORMES_SOCIETE)
            if cle and par_societe.get(cle):
                return self._meilleur(par_societe[cle]), 'société'
        nom = ' '.join(filter(None, [client.get('civilite'), client.get('nom')])).strip()
        cle = cle_nom(nom)
        if cle and len(cle.split()) >= 2 and len(par_nom.get(cle, [])) >= 1:
            candidats = par_nom[cle]
            if len({c.commercial_partner_id.id for c in candidats}) == 1:
                return self._meilleur(candidats), 'nom'
        return None, None

    # ------------------------------------------------------------------
    def action_importer(self):
        self.ensure_one()
        brut = base64.b64decode(self.fichier or b'')
        if brut[:2] == b'\x1f\x8b':
            brut = gzip.decompress(brut)
        donnees = lire_sauvegarde(brut.decode('utf-8', errors='replace'))

        societe = self.env['website'].sudo().browse(1).exists().company_id or self.env.company
        index = self._index_partenaires()

        clients = {c['id']: c for c in donnees['clients']}
        lien, non_trouves, modes = {}, [], defaultdict(int)
        factures_par_client = defaultdict(int)
        for f in donnees['factures']:
            if f.get('statut') == 'validee' and (f.get('date_facture') or '') < DATE_LIMITE:
                factures_par_client[f.get('client_id')] += 1
        for cid, c in clients.items():
            partenaire, mode = self._trouver_partenaire(c, index)
            if partenaire:
                lien[cid] = partenaire.id
                modes[mode] += 1
            elif factures_par_client.get(cid):
                nom = ' '.join(filter(None, [c.get('societe'), c.get('civilite'), c.get('nom')])).strip()
                non_trouves.append('%s — %s (%s) : %s facture(s)' % (
                    c.get('code'), nom or '?', c.get('email') or 'sans e-mail', factures_par_client[cid]))

        # on repart de zéro : l'import remplace le précédent
        Ctr = self.env['lolirine.historique.contrat'].sudo()
        Fac = self.env['lolirine.historique.facture'].sudo()
        Fac.search([]).unlink()
        Ctr.search([]).unlink()

        boxes = defaultdict(list)
        for b in donnees['contrat_boxes']:
            boxes[b['contrat_id']].append(b)
        contrats_vals, ordre_contrats = [], []
        for c in donnees['contrats']:
            pid = lien.get(c.get('client_id'))
            # « ODO/… » : copies des abonnements Odoo faites par la synchronisation Odoo -> lolirine.be
            if not pid or (c.get('numero') or '').startswith('ODO/'):
                continue
            bx = boxes.get(c['id'], [])
            contrats_vals.append({
                'partner_id': pid, 'company_id': societe.id, 'numero': c.get('numero') or '?',
                'date_debut': _date(c.get('date_debut')), 'date_cloture': _date(c.get('date_cloture')),
                'statut': c.get('statut') if c.get('statut') in ('actif', 'cloture', 'archive') else False,
                'boxes': ', '.join('%s (%s m³)' % (b.get('box_code'), (b.get('volume_m3') or '').rstrip('0').rstrip('.'))
                                   if _nombre(b.get('volume_m3')) else (b.get('box_code') or '') for b in bx),
                'loyer_mensuel': sum(_nombre(b.get('prix_mensuel')) for b in bx),
                'source_id': int(c['id']),
            })
            ordre_contrats.append(c['id'])
        contrats = Ctr.create(contrats_vals)
        contrat_id = {src: rec.id for src, rec in zip(ordre_contrats, contrats)}

        lignes = defaultdict(list)
        for l in donnees['facture_lignes']:
            lignes[l['facture_id']].append(l)
        factures_vals = []
        for f in donnees['factures']:
            if f.get('statut') != 'validee' or not f.get('date_facture') or f['date_facture'] >= DATE_LIMITE:
                continue
            pid = lien.get(f.get('client_id'))
            if not pid:
                continue
            factures_vals.append({
                'partner_id': pid, 'company_id': societe.id, 'numero': f.get('numero') or '?',
                'contrat_id': contrat_id.get(f.get('contrat_id')) or False,
                'date_facture': _date(f.get('date_facture')), 'date_paiement': _date(f.get('date_paiement')),
                'source_id': int(f['id']),
                'ligne_ids': [(0, 0, {
                    'intitule': l.get('intitule') or '',
                    'quantite': _nombre(l.get('quantite'), 1.0),
                    'prix_unitaire_tvac': _nombre(l.get('prix_unitaire_tvac')),
                    'taux_tva': _nombre(l.get('taux_tva'), 21.0),
                }) for l in lignes.get(f['id'], [])],
            })
        for i in range(0, len(factures_vals), 500):
            Fac.create(factures_vals[i:i + 500])

        nb_clients = len(set(lien.values()))
        rapport = [
            "Historique importé depuis %s." % (self.nom_fichier or 'la sauvegarde'),
            "%s contrats et %s factures (antérieures au 01/01/2026) rattachés à %s fiches clients." % (
                len(contrats_vals), len(factures_vals), nb_clients),
            "Rapprochement des clients : %s" % ', '.join('%s par %s' % (n, m) for m, n in sorted(modes.items())),
        ]
        if non_trouves:
            rapport.append('')
            rapport.append("%s ancien(s) client(s) avec des factures sans fiche correspondante dans Odoo "
                           "(non importés) :" % len(non_trouves))
            rapport.extend('  • ' + x for x in sorted(non_trouves))
        self.write({'resultat': '\n'.join(rapport), 'etat': 'fait', 'fichier': False})
        return {
            'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
            'view_mode': 'form', 'target': 'new', 'name': _("Historique lolirine.be"),
        }

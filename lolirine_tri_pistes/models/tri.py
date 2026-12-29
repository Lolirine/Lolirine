"""Décide si un courriel entrant est une publicité ou un rapport automatique.

Principe : on n'écarte que sur preuve d'envoi automatique. Tout ce qui peut venir d'un client,
même de loin, reste dans les pistes. (Sans dépendance à Odoo, testable seul.)
"""
import re
import unicodedata

BOITES_PERSONNELLES = {
    'gmail.com', 'googlemail.com', 'hotmail.com', 'hotmail.be', 'hotmail.fr', 'outlook.com', 'outlook.be', 'outlook.fr',
    'live.be', 'live.com', 'live.fr', 'live.nl', 'yahoo.com', 'yahoo.fr', 'yahoo.be', 'icloud.com', 'me.com', 'mac.com',
    'skynet.be', 'proximus.be', 'telenet.be', 'voo.be', 'scarlet.be', 'msn.com', 'orange.fr', 'free.fr', 'wanadoo.fr',
    'laposte.net', 'sfr.fr', 'ziggo.nl', 'kpnmail.nl', 'hetnet.nl', 'planet.nl', 'gmx.com', 'gmx.net', 'gmx.de',
    'protonmail.com', 'proton.me', 'pt.lu', 'belgacom.net', 'brutele.be', 'base.be',
}
# Fournisseurs et partenaires : leurs envois, même groupés, restent visibles
PARTENAIRES = (
    'scppool.com', 'poolcorp.com', 'fluidra.com', 'fluidra.be', 'allforpools.be', 'boospa.net', 'poolcomet.com',
    'ondaflo.com', 'solennesystems.com', 'nextpool.com', 'albiges.com', 'gls-group.eu', 'bpost.be', 'dpd.be',
)
RE_DMARC = re.compile(r'report domain\s*:.*submitter\s*:')
# Un de ces mots dans l'objet : peut concerner un client, une commande ou une plateforme de demandes
RE_IMPORTANT = re.compile(
    r'\b(demandes?|devis|clients?|lead|messages?|question|rendez.?vous|afspraak|aanvraag|offerte|vraag|klant|bericht|'
    r'quote|inquiry|enquiry|request|customer|commandes?|orders?|bestelling|livraisons?|livre|colis|parcel|levering|'
    r'pakket|suivi|tracking|factures?|factuur|invoice|paiement|betaling|payment|remboursement|refund|retour|dossier|'
    r'reclamation|plainte|litige|reservation|location|box|compte|account|securite|security|pool 20\d\d)\b')
RE_REFERENCE = re.compile(r'\b(pool|ctr|gm)[- /]20\d\d[- /]\d{3,}', re.I)
RE_DEMARCHAGE = re.compile(
    r'\b(web ?design|graphic design|design proposal|ui ux|seo|referencement|backlinks?|visibilite google|google visibility|'
    r'google ranking|wholesale|transactiekosten|lead generation)\b')


def normaliser(texte):
    texte = unicodedata.normalize('NFKD', texte or '')
    texte = ''.join(c for c in texte if not unicodedata.combining(c)).lower()
    return re.sub(r'[\s_\-/]+', ' ', texte)


def _dans(domaine, liste):
    return any(domaine == d or domaine.endswith('.' + d) for d in liste)


def examiner(email, sujet, corps, entetes, connu=False, ecartes=()):
    """:param entetes: dict en minuscules des en-têtes du message
    :param connu: l'adresse a déjà une demande, un devis, une commande ou une facture chez Lolirine
    :param ecartes: adresses ou domaines que Lolirine a déclarés publicitaires
    :return: (decision, raison) avec decision parmi 'garder', 'signaler', 'ecarter'"""
    email = (email or '').strip().lower()
    domaine = email.rpartition('@')[2]
    s = normaliser(sujet)

    # 1. Rapports techniques DMARC : format imposé, jamais écrit par une personne
    if RE_DMARC.search(s):
        return 'ecarter', "rapport technique DMARC"

    # 2. Protections : au moindre signe d'un client ou d'un partenaire, on garde
    if not email or connu:
        return 'garder', "expéditeur déjà connu de Lolirine" if connu else "expéditeur illisible"
    if RE_REFERENCE.search(sujet or '') or RE_REFERENCE.search(corps or ''):
        return 'garder', "cite une référence Lolirine"
    fil = '%s %s' % (entetes.get('in-reply-to', ''), entetes.get('references', ''))
    if 'odoo' in fil.lower() or 'lolirine' in fil.lower():
        return 'garder', "réponse à un message de Lolirine"
    if _dans(domaine, PARTENAIRES):
        return 'garder', "fournisseur ou transporteur"

    demarchage = bool(RE_DEMARCHAGE.search(s))
    if domaine in BOITES_PERSONNELLES:
        return ('signaler', "démarchage probable") if demarchage else ('garder', "boîte personnelle")

    important = RE_IMPORTANT.search(s)
    if important:
        return ('signaler', "démarchage probable") if demarchage else ('garder', "l'objet contient « %s »" % important.group(0))

    # 3. Preuves d'envoi publicitaire
    if email in ecartes or _dans(domaine, [e for e in ecartes if '@' not in e and e not in BOITES_PERSONNELLES]):
        return 'ecarter', "expéditeur publicitaire connu"
    if entetes.get('list-unsubscribe') or entetes.get('precedence', '').lower() in ('bulk', 'list', 'junk'):
        return 'ecarter', "envoi en masse (lien de désinscription)"
    return ('signaler', "démarchage probable") if demarchage else ('garder', "aucune preuve de publicité")

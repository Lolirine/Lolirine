"""Règles de tri : ce courriel contient-il une facture ? (sans dépendance à Odoo, testable seul)"""
import io
import logging
import re
import unicodedata

_logger = logging.getLogger(__name__)

EXT_IMAGES = ('.jpg', '.jpeg', '.png', '.heic', '.webp', '.tif', '.tiff')
RE_XML_FACTURE = re.compile(
    rb'<(?:[\w.-]+:)?(?:Invoice|CreditNote|CrossIndustryInvoice|CrossIndustryDocument|StandardBusinessDocument)[\s>]')
# Mots qui désignent une facture ou un justificatif d'achat (texte sans accents, en minuscules)
RE_FACTURE = re.compile(
    r'\b(factures?|facturen?|factuur|f a c t u r e|invoices?|rechnung(?:en)?|notes? de credit|credit ?notes?|'
    r'creditnotas?|avoir n|receipts?|recu de (?:paiement|caisse)|tickets? de caisse|kassaticket|kasticket|'
    r'note de frais|note d.?honoraires|decompte (?:final|annuel)|avis d.?echeance|avertissement extrait de role|'
    r'ticket client|preuve d.?achat)\b')
# Mots courants : leur absence trahit un PDF dont le texte est codé et donc illisible
RE_COURANT = re.compile(r'\b(de|la|le|du|des|het|een|van|the|of|and|der|die|und|total|tva|btw|vat|date|datum)\b')
# En tête d'un document : il s'agit d'autre chose qu'une facture
RE_TITRE_AUTRE = re.compile(
    r'\b(etats? des lieux|devis|offre|offerte|quotation|newsletter|catalogue|bon de livraison|leveringsbon|'
    r'confirmation de commande|order confirmation|orderbevestiging|mise en demeure|contrat|convention)\b')
RE_FACTURE_STRICT = re.compile(r'\b(factures?|facturen?|factuur|invoices?|receipts?|credit ?notes?|note de credit)\b')
RE_MONTANT = re.compile(
    r'\b(total|montant|a payer|te betalen|bedrag|amount|balance due|betrag|solde|net a payer|paid|paye|betaald)\b')
RE_CHIFFRE = re.compile(r'\d{1,3}(?:[ .]\d{3})*[.,]\d{2}\b')
RE_TAXE = re.compile(r'\b(tva|btw|vat|ust|mwst|iban|tvac|htva)\b')
# Objets ou noms de fichier qui annoncent autre chose qu'une facture
RE_AUTRE = re.compile(
    r'\b(etats? des lieux|devis|offre|offerte|quotation|newsletter|promo\w*|catalogue|folder|'
    r'conditions generales|contrat|convention|bail|mise en demeure|plainte|jugement|conclusions?|'
    r'curriculum|cv|proces.?verbal|rendez.?vous|invitation|bon de livraison|leveringsbon|'
    r'confirmation de commande|order confirmation|orderbevestiging)\b')


def normaliser(texte):
    texte = unicodedata.normalize('NFKD', texte or '')
    texte = ''.join(c for c in texte if not unicodedata.combining(c)).lower()
    return re.sub(r'[\s_\-/]+', ' ', texte)


def en_octets(contenu):
    if isinstance(contenu, bytes):
        return contenu
    return (contenu or '').encode('utf-8', 'ignore')


def texte_pdf(contenu, pages=4):
    """Texte des premières pages ; chaîne vide pour un document scanné ou illisible."""
    try:
        import fitz  # noqa: PLC0415 (PyMuPDF, déclaré dans requirements.txt)
        with fitz.open(stream=contenu, filetype='pdf') as doc:
            return '\n'.join(doc[i].get_text() for i in range(min(pages, doc.page_count)))
    except Exception:  # noqa: BLE001
        pass
    try:
        logging.getLogger('pdfminer').setLevel(logging.CRITICAL)
        from pdfminer.high_level import extract_text  # noqa: PLC0415
        return extract_text(io.BytesIO(contenu), maxpages=pages) or ''
    except Exception:  # noqa: BLE001
        return ''


def lisible(texte):
    return len(texte.strip()) >= 40 and len(RE_COURANT.findall(normaliser(texte))) >= 2


def texte_est_facture(texte, annonce=False):
    """Une facture se nomme (ou le courriel l'annonce), chiffre un total et parle de TVA ou de compte bancaire."""
    t = normaliser(texte)
    if RE_TITRE_AUTRE.search(t[:600]) and not RE_FACTURE_STRICT.search(t[:1500]):
        return False
    if not (annonce or RE_FACTURE.search(t)) or not RE_CHIFFRE.search(t):
        return False
    return bool(RE_MONTANT.search(t) or RE_TAXE.search(t))


def examiner(sujet, pieces, expediteur_interne=False, fournisseur_connu=False):
    """:param pieces: liste de (nom, contenu, est_image_integree)
    :return: (est_facture, raison)"""
    s = normaliser(sujet)
    annonce, autre_sujet = bool(RE_FACTURE.search(s)), bool(RE_AUTRE.search(s))
    documents = []
    for nom, contenu, integree in pieces:
        octets, bas = en_octets(contenu), (nom or '').lower()
        if bas.endswith(('.xml', '.ubl')) or octets.lstrip()[:5] == b'<?xml':
            if RE_XML_FACTURE.search(octets[:20000]):
                return True, "facture électronique jointe (%s)" % nom
        elif octets[:1024].lstrip()[:4] == b'%PDF' or bas.endswith('.pdf'):
            documents.append((nom, octets, 'pdf'))
        elif bas.endswith(EXT_IMAGES) and not integree and len(octets) > 40000:
            documents.append((nom, octets, 'image'))
    if not documents:
        return False, "aucun document joint (PDF, photo ou facture électronique)"

    candidats = 0
    for nom, octets, genre in documents:
        n = normaliser(re.sub(r'\.\w+$', '', nom or ''))
        nomme = bool(RE_FACTURE.search(n))
        if RE_AUTRE.search(n) and not nomme:
            continue
        texte = texte_pdf(octets) if genre == 'pdf' else ''
        if lisible(texte):
            if texte_est_facture(texte, annonce or nomme):
                return True, "le document « %s » est une facture" % nom
            candidats += 1 if expediteur_interne else 0
        elif nomme:
            return True, "le fichier « %s » s'annonce comme une facture" % nom
        else:
            candidats += 1

    # Scans, photos et envois internes : on se fie à l'objet et à l'expéditeur
    if candidats:
        if annonce:
            return True, "l'objet annonce une facture et le document est un scan"
        if expediteur_interne and not autre_sujet:
            return True, "document envoyé par Lolirine"
        if fournisseur_connu and not autre_sujet:
            return True, "scan envoyé par un fournisseur déjà connu"
    return False, "aucun des %d document(s) joints ne ressemble à une facture" % len(documents)

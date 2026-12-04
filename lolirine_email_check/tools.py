# -*- coding: utf-8 -*-
"""Vérification d'une adresse e-mail encodée par un visiteur.

Utilisé par l'inscription à l'espace client et par les formulaires du site
(lolirine_contact_form, storage_plan_module).
"""
import re

MOTIF_EMAIL = re.compile(
    r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
    r"@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}$"
)

# Fautes de frappe fréquentes sur les grands fournisseurs -> domaine correct
FAUTES_DOMAINE = {
    'gmial.com': 'gmail.com', 'gmai.com': 'gmail.com', 'gamil.com': 'gmail.com',
    'gmal.com': 'gmail.com', 'gnail.com': 'gmail.com', 'gmaill.com': 'gmail.com',
    'gmail.co': 'gmail.com', 'gmail.cm': 'gmail.com', 'gmail.be': 'gmail.com',
    'gmail.om': 'gmail.com', 'gmail.comm': 'gmail.com', 'gmaul.com': 'gmail.com',
    'hotmial.com': 'hotmail.com', 'hotmal.com': 'hotmail.com', 'hotmai.com': 'hotmail.com',
    'hotmil.com': 'hotmail.com', 'hotamil.com': 'hotmail.com', 'hotmail.co': 'hotmail.com',
    'hotmial.be': 'hotmail.be', 'hotmal.be': 'hotmail.be', 'hotmai.be': 'hotmail.be',
    'hotmial.fr': 'hotmail.fr', 'hotmal.fr': 'hotmail.fr',
    'outlok.com': 'outlook.com', 'outloo.com': 'outlook.com', 'outlook.co': 'outlook.com',
    'outlok.be': 'outlook.be', 'outlok.fr': 'outlook.fr',
    'yaho.fr': 'yahoo.fr', 'yahou.fr': 'yahoo.fr', 'yaho.com': 'yahoo.com', 'yahooo.fr': 'yahoo.fr',
    'iclod.com': 'icloud.com', 'icoud.com': 'icloud.com', 'icloud.co': 'icloud.com',
    'skynet.bee': 'skynet.be', 'skynett.be': 'skynet.be', 'telenet.bee': 'telenet.be',
    'proximus.bee': 'proximus.be', 'voo.bee': 'voo.be',
}
# Extensions qui sont presque toujours une faute de frappe -> extension correcte
FAUTES_EXTENSION = {'con': 'com', 'cmo': 'com', 'ocm': 'com', 'comm': 'com', 'vom': 'com',
                    'xom': 'com', 'coml': 'com', 'bee': 'be', 'frr': 'fr'}


def suggestion_email(email):
    """Adresse corrigée si le domaine ressemble à une faute de frappe connue, sinon None."""
    if not email or email.count('@') != 1:
        return None
    local, domaine = email.rsplit('@', 1)
    domaine = domaine.lower()
    if domaine in FAUTES_DOMAINE:
        return '%s@%s' % (local, FAUTES_DOMAINE[domaine])
    racine, _point, extension = domaine.rpartition('.')
    if racine and extension in FAUTES_EXTENSION:
        return '%s@%s.%s' % (local, racine, FAUTES_EXTENSION[extension])
    return None


def verifier_email(valeur):
    """Retourne (adresse nettoyée, None) si l'adresse est correcte, (None, message d'erreur) sinon."""
    email = (valeur or '').strip()
    if not email:
        return None, "Veuillez indiquer votre adresse e-mail."
    if email.count('@') != 1 or '..' in email or not MOTIF_EMAIL.match(email):
        return None, ("L'adresse e-mail « %s » n'est pas valide. Vérifiez-la : une seule @, pas d'espace "
                      "ni d'accent, par exemple jean.dupont@gmail.com." % email)
    correction = suggestion_email(email)
    if correction:
        return None, ("L'adresse « %s » semble contenir une faute de frappe. Vouliez-vous dire %s ? "
                      "Corrigez-la puis renvoyez le formulaire." % (email, correction))
    local, domaine = email.rsplit('@', 1)
    return '%s@%s' % (local, domaine.lower()), None

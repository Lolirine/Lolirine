# -*- coding: utf-8 -*-
{
    'name': "Lolirine - Historique des locations (lolirine.be) dans l'espace client",
    'version': '19.0.1.0.0',
    'category': 'Website',
    'summary': "Anciens contrats et factures du garde-meuble (avant 2026) en lecture seule, côté client et côté gestion",
    'description': """
        Les contrats et factures émis par l'ancienne plateforme www.lolirine.be (avant le passage à Odoo
        en janvier 2026) sont importés depuis une sauvegarde SQL du site, rattachés aux fiches clients,
        et consultables :
        - dans l'espace client (page « Historique de vos locations », PDF de chaque ancienne facture) ;
        - sur la fiche contact (bouton « Historique lolirine.be »).
        Aucune écriture comptable n'est créée : c'est un historique de consultation.
    """,
    'author': 'Lolirine SRL',
    'license': 'LGPL-3',
    'depends': ['portal', 'website', 'contacts', 'storage_plan_module'],
    'data': [
        'security/ir.model.access.csv',
        'security/historique_rules.xml',
        'report/historique_facture_report.xml',
        'views/historique_views.xml',
        'wizard/historique_import_views.xml',
        'views/portal_templates.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}

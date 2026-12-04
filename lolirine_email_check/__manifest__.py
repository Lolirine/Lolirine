# -*- coding: utf-8 -*-
{
    'name': "Lolirine - Vérification des adresses e-mail",
    'version': '19.0.1.0.0',
    'category': 'Website',
    'summary': "Contrôle des adresses e-mail encodées sur le site (inscription espace client, formulaires)",
    'description': """
        - Refuse les adresses mal formées (double @, espace, domaine sans extension...)
        - Détecte les fautes de frappe courantes (gmial.com, hotmail.con...) et propose la correction
        - Demande de confirmer l'adresse e-mail à l'inscription à l'espace client
        - Contrôle aussi côté navigateur, avant l'envoi du formulaire
    """,
    'author': 'Lolirine SRL',
    'license': 'LGPL-3',
    'depends': ['auth_signup', 'website'],
    'data': [
        'views/signup_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'lolirine_email_check/static/src/js/email_check.js',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}

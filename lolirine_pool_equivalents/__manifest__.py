# -*- coding: utf-8 -*-
{
    'name': 'Lolirine Pool – Comparateur de fournisseurs',
    'version': '19.0.1.0.0',
    'category': 'Lolirine',
    'summary': "Compare les fournisseurs port compris et propose au client l'article équivalent validé",
    'author': 'Lolirine',
    'license': 'OPL-1',
    'depends': ['website_sale', 'lolirine_pool_dropship', 'lolirine_pool_website'],
    'data': [
        'security/ir.model.access.csv',
        'data/pool_equivalence_data.xml',
        'views/pool_equivalence_views.xml',
        'views/cart_equivalent.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'lolirine_pool_equivalents/static/src/css/equivalent.css',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}

# -*- coding: utf-8 -*-
{
    'name': 'Lolirine Pool – Articles vendus en complément',
    'version': '19.0.1.1.0',
    'category': 'Lolirine',
    'summary': "Articles commandables en ligne seulement si le panier couvre le transport du fournisseur, sinon devis",
    'author': 'Lolirine',
    'license': 'OPL-1',
    'depends': ['website_sale', 'crm', 'lolirine_pool_dropship'],
    'data': ['views/complement_views.xml', 'views/complement_site.xml'],
    'installable': True,
    'application': False,
    'auto_install': False,
}

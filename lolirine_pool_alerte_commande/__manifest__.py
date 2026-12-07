{
    'name': 'Lolirine Pool – Avertissement des commandes payées',
    'version': '19.0.1.2.1',
    'category': 'Sales/Sales',
    'summary': "Prévient le gérant (OdooBot, e-mail avec les bons fournisseurs, Telegram ou WhatsApp "
               "entre 8 h et 20 h) quand un client paie une commande du Pool Store",
    'author': 'Lolirine SRL',
    'website': 'https://lolirinepoolstore.be',
    'license': 'LGPL-3',
    'depends': ['website_sale', 'mail', 'lolirine_pool_dropship', 'sale_crm'],
    'data': [
        'security/ir.model.access.csv',
        'data/cron.xml',
        'data/cron_crm.xml',
        'views/alerte_views.xml',
        'views/retrait_views.xml',
        'reports/bon_retrait_report.xml',
    ],
    'installable': True,
    'application': False,
}

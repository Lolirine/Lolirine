{
    "name": "Lolirine - Tri des pistes reçues par e-mail",
    "version": "19.0.1.0.0",
    "category": "Sales/CRM",
    "summary": "Met de côté les publicités et rapports automatiques, sans jamais toucher à un client",
    "description": """
Un courriel reçu sur info@lolirinepoolstore.be (ou l'alias du garde-meuble) n'est mis de côté que
s'il existe une preuve d'envoi automatique : rapport DMARC, envoi en masse (en-tête List-Unsubscribe)
ou expéditeur publicitaire connu. Dans le doute, il reste dans les pistes. Rien n'est effacé :
CRM > Ventes > Courriels écartés, avec un bouton pour remettre la piste.
    """,
    "author": "Lolirine SRL",
    "license": "LGPL-3",
    "depends": ["crm"],
    "data": ["views/crm_lead_views.xml"],
    "installable": True,
}

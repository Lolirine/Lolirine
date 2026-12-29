{
    "name": "Lolirine - Tri des courriels de factures",
    "version": "19.0.1.0.0",
    "category": "Accounting/Invoicing",
    "summary": "Ne crée une facture fournisseur que si le courriel reçu contient vraiment une facture",
    "description": """
Les courriels envoyés aux adresses de facturation (Achats Garde-meuble, Achats Piscines) sont
examinés avant la création d'une facture fournisseur. Ceux qui ne contiennent pas de facture sont
mis de côté dans Facturation > Fournisseurs > Courriels écartés, d'où un clic suffit pour en faire
une facture si le tri s'est trompé. Les factures reçues par Peppol ne sont pas concernées.
    """,
    "author": "Lolirine SRL",
    "license": "LGPL-3",
    "depends": ["account", "mail"],
    "data": ["security/ir.model.access.csv", "views/courriel_ecarte_views.xml"],
    "installable": True,
}

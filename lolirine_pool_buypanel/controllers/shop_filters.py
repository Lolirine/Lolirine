"""Filtres de la boutique limités aux valeurs réellement présentes.

Odoo n'affiche dans le panneau de filtres que les attributs utilisés par les
produits de la catégorie, mais il liste TOUTES les valeurs de chaque attribut
(plus de 100 marques sur « Chlore stabilisé », des tailles de robots…). On
calcule ici, pour le Pool Store, les valeurs portées par les produits de la
recherche en cours ; les gabarits de filtres (views/shop_filters.xml) n'en
affichent pas d'autres. Une valeur déjà cochée reste toujours visible.

Très grandes listes (« Tous les produits », recherche « pompe ») : 78 filtres et
des milliers de valeurs, écrits deux fois (ordinateur et mobile), pesaient plus de
2 Mo. On n'y garde que les filtres et les valeurs les plus répandus ; tout
réapparaît dès que le visiteur choisit une catégorie ou précise sa recherche.
"""
from collections import defaultdict

from odoo.addons.website_sale.controllers.main import WebsiteSale
from odoo.http import request
from odoo.tools import SQL

SITE_POOL_STORE = 6
GRANDE_LISTE = 300       # nombre de produits à partir duquel on allège
MAX_FILTRES = 12
MAX_VALEURS = 25
ATTRIBUT_MARQUE = 9
MAX_MARQUES = 60


class WebsiteSaleFiltresPresents(WebsiteSale):

    def _get_additional_shop_values(self, values, **kwargs):
        res = super()._get_additional_shop_values(values, **kwargs)
        if request.website.id != SITE_POOL_STORE:
            return res
        produits = values.get('search_product')
        attributs = values.get('attributes')
        if not produits or not attributs:
            return res
        env = request.env
        Ligne = env['product.template.attribute.line']
        rel = Ligne._fields['value_ids']
        env['product.template.attribute.line'].flush_model()
        # Nombre de produits par (attribut, valeur), en une seule requête.
        nombres = defaultdict(dict)
        for attribut_id, valeur_id, nombre in env.execute_query(SQL(
            """SELECT l.attribute_id, r.%(valeur)s, COUNT(DISTINCT l.product_tmpl_id)
                 FROM product_template_attribute_line l
                 JOIN %(rel)s r ON r.%(ligne)s = l.id
                WHERE l.active
                  AND l.product_tmpl_id = ANY(%(produits)s)
                  AND l.attribute_id = ANY(%(attributs)s)
             GROUP BY 1, 2""",
            valeur=SQL.identifier(rel.column2),
            rel=SQL.identifier(rel.relation),
            ligne=SQL.identifier(rel.column1),
            produits=list(produits.ids),
            attributs=list(attributs.ids),
        )):
            nombres[attribut_id][valeur_id] = nombre

        cochees = set(values.get('attrib_set') or ())
        if len(produits) > GRANDE_LISTE:
            utiles = [a.id for a in attributs if len(nombres.get(a.id, ())) > 1]
            gardes = set(sorted(
                utiles, key=lambda a: -sum(nombres[a].values()))[:MAX_FILTRES])
            gardes |= {a for a in nombres if cochees.intersection(nombres[a])}
            attributs = attributs.filtered(lambda a: a.id in gardes)
            res['attributes'] = attributs
            for attribut_id in gardes:
                maximum = MAX_MARQUES if attribut_id == ATTRIBUT_MARQUE else MAX_VALEURS
                compte = nombres[attribut_id]
                nombres[attribut_id] = dict(sorted(
                    compte.items(), key=lambda v: (v[0] not in cochees, -v[1]))[:maximum])

        # Une valeur cochée reste visible même si aucun produit ne la porte plus.
        ids = {v for a in attributs.ids for v in nombres.get(a, ())} | cochees
        lp_vals = {a: env['product.attribute.value'].sudo() for a in attributs.ids}
        groupes = defaultdict(list)
        for valeur in env['product.attribute.value'].sudo().search([('id', 'in', list(ids))]):
            groupes[valeur.attribute_id.id].append(valeur.id)
        for attribut_id in lp_vals:
            lp_vals[attribut_id] = lp_vals[attribut_id].browse(groupes.get(attribut_id, ()))
        res['lp_vals'] = lp_vals
        return res

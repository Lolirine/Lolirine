# -*- coding: utf-8 -*-
"""Données structurées « entreprise locale » (schema.org SelfStorage) du site garde-meuble."""
import json

from markupsafe import Markup

from odoo import models

SITE_GARDE_MEUBLE = 1


class Website(models.Model):
    _inherit = 'website'

    def _lolirine_gm_jsonld(self):
        """Fiche SelfStorage : adresse du hangar, coordonnées, horaires du bureau, accès 24h/24."""
        self.ensure_one()
        base = self.get_base_url().rstrip('/')
        bureau = [
            (['Monday', 'Tuesday', 'Wednesday', 'Thursday'], '09:00', '18:00'),
            (['Friday'], '09:00', '17:00'),
            (['Saturday'], '10:00', '16:00'),
        ]
        donnees = {
            '@context': 'https://schema.org',
            '@type': 'SelfStorage',
            '@id': base + '/#garde-meuble',
            'name': 'Lolirine Garde-meubles',
            'description': ("Garde-meuble et self-stockage à Boninne (Namur) : box sécurisés de 10 à 30 m³, "
                            "accès 24h/24 et 7j/7 par badge personnel, prix TVA comprise."),
            'url': base + '/',
            'logo': '%s/web/image/website/%s/logo' % (base, self.id),
            'image': '%s/web/image/website/%s/logo' % (base, self.id),
            'telephone': '+32 497 44 41 46',
            'address': {
                '@type': 'PostalAddress',
                'streetAddress': 'Rue de la Drève Boninas 2',
                'postalCode': '5021',
                'addressLocality': 'Boninne',
                'addressRegion': 'Namur',
                'addressCountry': 'BE',
            },
            'geo': {'@type': 'GeoCoordinates', 'latitude': 50.497796, 'longitude': 4.936111},
            'areaServed': ['Namur', 'Boninne', 'Gelbressée', 'Jambes', 'Bouge', 'Champion', 'Éghezée'],
            'openingHoursSpecification': [
                {'@type': 'OpeningHoursSpecification', 'dayOfWeek': jours, 'opens': ouvre, 'closes': ferme}
                for jours, ouvre, ferme in bureau
            ],
            'amenityFeature': [
                {'@type': 'LocationFeatureSpecification', 'name': 'Accès 24h/24 et 7j/7', 'value': True},
                {'@type': 'LocationFeatureSpecification', 'name': 'Vidéosurveillance', 'value': True},
                {'@type': 'LocationFeatureSpecification', 'name': 'Gerbeur électrique pour l’étage', 'value': True},
                {'@type': 'LocationFeatureSpecification', 'name': 'Parking sur place', 'value': True},
            ],
            'currenciesAccepted': 'EUR',
            'paymentAccepted': 'Virement bancaire',
            'parentOrganization': {'@type': 'Organization', 'name': 'Lolirine SRL', 'vatID': 'BE0650891279'},
        }
        sociaux = [u for u in (self.social_facebook, self.social_instagram, self.social_linkedin,
                               self.social_youtube) if u]
        if sociaux:
            donnees['sameAs'] = sociaux
        # « </ » neutralisé pour ne jamais fermer la balise <script> prématurément
        return Markup(json.dumps(donnees, ensure_ascii=False).replace('</', '<\\/'))

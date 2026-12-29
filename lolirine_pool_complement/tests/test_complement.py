# -*- coding: utf-8 -*-
import re

from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestComplement(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.site = env['website'].browse(6)
        env['delivery.carrier'].search([]).write({'is_published': False})
        svc = env['product.product'].create({'name': 'Livraison', 'type': 'service'})
        cls.mode = env['delivery.carrier'].create({
            'name': 'Std', 'delivery_type': 'base_on_rule', 'product_id': svc.id, 'is_published': True,
            'pool_marge_plafond': 9.9, 'pool_marge_min_active': True, 'price_rule_ids': [
                (0, 0, {'variable': 'price', 'operator': '<', 'max_value': 242, 'list_base_price': 7.5}),
                (0, 0, {'variable': 'price', 'operator': '>=', 'max_value': 242, 'list_base_price': 0})]})
        cls.scp = env['res.partner'].create({
            'name': 'SCPTEST', 'pool_bareme_port': 'scp', 'pool_marge_min_livraison': 15})
        cls.afp = env['res.partner'].create({'name': 'AFPTEST', 'pool_bareme_port': 'afp'})
        cls.rail = cls.article('RAIL TEST', 39.0, 14.82, cls.scp, pool_complement=True, pool_famille_port='fagot')
        cls.colle = cls.article('COLLE TEST', 20.0, 12.4, cls.scp, pool_complement=True, pool_adr=True)
        cls.pompe = cls.article('POMPE TEST', 500.0, 310.0, cls.scp)
        cls.autre = cls.article('AUTRE TEST', 100.0, 70.0, cls.afp)

    @classmethod
    def article(cls, nom, prix, cout, f, **v):
        return cls.env['product.product'].create(dict({
            'name': nom, 'lst_price': prix, 'standard_price': cout, 'type': 'consu', 'is_pool_product': True,
            'is_published': True, 'website_id': False, 'taxes_id': False,
            'seller_ids': [(0, 0, {'partner_id': f.id, 'price': cout})]}, **v))

    def panier(self, *lignes):
        return self.env['sale.order'].create({
            'partner_id': self.env['res.partner'].create({'name': 'C', 'country_id': self.env.ref('base.be').id}).id,
            'website_id': self.site.id,
            'order_line': [(0, 0, {'product_id': p.id, 'product_uom_qty': q}) for p, q in lignes]})

    def test_seul_bloque(self):
        so = self.panier((self.rail, 1))
        m = so._pool_complements_manquants()
        self.assertEqual(m[0]['articles'], ['RAIL TEST'])
        # (14,82 + 32 + 56) / 0,85 - 39 - 7,5 - 9,9 = 64,56 -> 240 EUR d'articles
        self.assertEqual(m[0]['environ'], 240)
        self.assertFalse(so._is_cart_ready())

    def test_complement_accepte(self):
        self.assertFalse(self.panier((self.rail, 1), (self.pompe, 1))._pool_complements_manquants())
        self.assertFalse(self.panier((self.colle, 1), (self.pompe, 1))._pool_complements_manquants())

    def test_sel(self):
        """Un colis bpost par sac : 1 sac seul passe, 2 sacs demandent un complément."""
        sel = self.article('SEL TEST', 19.05, 11.13, self.afp, pool_complement=True, pool_famille_port='colis')
        pro = self.article('ELECTRO TEST', 400.0, 260.0, self.afp)
        C = self.env['delivery.carrier']
        self.assertFalse(self.panier((sel, 1))._pool_complements_manquants())
        self.assertTrue(self.panier((sel, 2))._pool_complements_manquants())
        self.assertFalse(self.panier((sel, 2), (pro, 1))._pool_complements_manquants())
        self.assertEqual(C._pool_frais_fournisseur('afp', 22.26, self.panier((sel, 2)).order_line), 36.0)
        self.assertEqual(C._pool_frais_fournisseur('afp', 282.26, self.panier((sel, 2), (pro, 1)).order_line), 54.0)
        self.assertEqual(C._pool_frais_fournisseur('afp', 260, self.panier((pro, 3)).order_line), 18.0)
        self.assertEqual(sel.product_tmpl_id._pool_complement_fiche(), 'plusieurs')

    def test_fluidra_lourd(self):
        """Avec un minimum fournisseur : un seul encadré à la fois, et 20 % gardés au-delà du minimum."""
        flu = self.env['res.partner'].create({
            'name': 'FLUTEST', 'pool_bareme_port': 'fluidra', 'pool_minimum_panier': 350, 'pool_marge_min_livraison': 20})
        lourd = self.article('LOURD TEST', 180.0, 117.0, flu, pool_complement=True, pool_supplement_transport=True)
        pro = self.article('ROBOT TEST', 1200.0, 780.0, flu)
        self.assertEqual(lourd.product_tmpl_id._pool_minimum_fiche(), (0.0, False))
        so = self.panier((lourd, 1))
        self.assertTrue(so._pool_minimums_manquants())
        self.assertFalse(so._pool_complements_manquants())
        self.assertFalse(so._is_cart_ready())
        so = self.panier((lourd, 2))
        self.assertFalse(so._pool_minimums_manquants())
        self.assertTrue(so._pool_complements_manquants())
        self.assertFalse(so._is_cart_ready())
        self.assertFalse(self.panier((lourd, 1), (pro, 1))._pool_complements_manquants())

    def test_autre_fournisseur_ne_compte_pas(self):
        self.assertTrue(self.panier((self.colle, 1), (self.autre, 5))._pool_complements_manquants())

    def test_devis_manuel_libre(self):
        so = self.panier((self.rail, 1))
        so.website_id = False
        self.assertFalse(so._pool_complements_manquants())

    def test_fagots_et_marge_reelle(self):
        """La quantité annoncée comme suffisante laisse bien 15 % après le port."""
        for p in (self.rail, self.colle):
            q = p._pool_complement_quantite()
            self.assertGreater(q, 1)
            so = self.panier((p, q))
            self.assertFalse(so._pool_complements_manquants())
            self.assertTrue(self.panier((p, q - 1))._pool_complements_manquants())
            C = self.env['delivery.carrier']
            cout = p.standard_price * q
            frais = C._pool_frais_fournisseur('scp', cout, so.order_line)
            prix = self.mode._pool_prix_tranche(p.lst_price * q)
            livraison = prix + self.mode._pool_complement_marge(so, prix)[0]
            vente = p.lst_price * q + min(livraison, prix + 9.9)
            self.assertGreaterEqual(round((vente - cout - frais) / vente, 3), 0.15)

    def test_site(self):
        self.site.domain = self.base_url()
        fiche = self.url_open(self.rail.product_tmpl_id.website_url).text
        self.assertIn('o_pool_complement', fiche)
        self.assertIn('devis-articles?article=%s' % self.rail.product_tmpl_id.id, fiche)
        self.assertNotIn('o_pool_complement', self.url_open(self.pompe.product_tmpl_id.website_url).text)
        self.make_jsonrpc_request('/shop/cart/add', {
            'product_template_id': self.rail.product_tmpl_id.id, 'product_id': self.rail.id, 'quantity': 2})
        html = self.url_open('/shop/cart').text
        self.assertIn('o_pool_complement_alert', html)
        self.assertNotIn('SCPTEST', html)
        page = self.url_open('/shop/devis-articles').text
        self.assertIn('RAIL TEST', page)
        jeton = re.search(r'name="csrf_token" value="([^"]+)"', page[page.index('dv_nom') - 900:]).group(1)
        data = {'csrf_token': jeton, 'nom': 'Client Test', 'email': 'c@exemple.be', 'lieu': '5000 Namur'}
        self.url_open('/shop/devis-articles', data=dict(data, email='faux'))
        self.assertFalse(self.env['crm.lead'].search([('contact_name', '=', 'Client Test')]))
        r = self.url_open('/shop/devis-articles', data=data)
        self.assertEqual(r.status_code, 200)
        self.assertIn('/shop', r.url)
        self.assertNotIn('dv_nom', r.text)
        lead = self.env['crm.lead'].search([('contact_name', '=', 'Client Test')])
        self.assertEqual(len(lead), 1)
        self.assertIn('2 × ', lead.description)
        self.assertIn('RAIL TEST', lead.description)

# -*- coding: utf-8 -*-
from odoo.tests import HttpCase, TransactionCase, tagged


@tagged('post_install', '-at_install', 'pool_equivalents')
class TestEquivalence(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        P = cls.env['res.partner']
        cls.flu = P.create({'name': 'Fluidra', 'pool_bareme_port': 'fluidra', 'pool_marge_min_livraison': 20})
        cls.afp = P.create({'name': 'AFP', 'pool_bareme_port': 'afp', 'pool_marge_min_livraison': 20})
        cls.sans = P.create({'name': 'Sans bareme'})
        cls.taxe = cls.env['account.tax'].create({'name': 'T21', 'amount': 21, 'type_tax_use': 'sale'})

        def article(nom, prix, cout, f):
            return cls.env['product.product'].create({
                'name': nom, 'lst_price': prix, 'standard_price': cout, 'type': 'consu', 'sale_ok': True,
                'is_pool_product': True, 'is_published': True, 'taxes_id': [(6, 0, cls.taxe.ids)],
                'seller_ids': [(0, 0, {'partner_id': f.id, 'price': cout})]})
        cls.astral = article('Astral 2" x 50 mm', 14.90, 9.17, cls.flu)
        cls.weltico = article('Weltico 2" x 50 mm', 17.40, 9.82, cls.afp)
        cls.inconnu = article('Inconnu', 10.0, 1.0, cls.sans)
        cls.client_nl = P.create({'name': 'NL', 'country_id': cls.env.ref('base.nl').id})
        cls.eq = cls.env['pool.equivalence'].create({
            'product_id': cls.astral.id, 'equivalent_id': cls.weltico.id, 'etat': 'valide'})

    def commande(self, product, qte=2, livraison=24.90):
        svc = self.env['product.product'].create({'name': 'Livraison', 'type': 'service'})
        return self.env['sale.order'].create({'partner_id': self.client_nl.id, 'order_line': [
            (0, 0, {'product_id': product.id, 'product_uom_qty': qte}),
            (0, 0, {'product_id': svc.id, 'price_unit': livraison, 'is_delivery': True, 'tax_ids': False})]})

    def test_cas_ninarello(self):
        so = self.commande(self.astral)
        # 29,80 + 24,90 - 18,34 - 80
        self.assertAlmostEqual(so._pool_marge()[0], -43.64, 2)
        p = so._pool_propositions()
        self.assertEqual(len(p), 1)
        self.assertEqual(p[0]['produit'], self.weltico)
        self.assertAlmostEqual(p[0]['prix'], 14.90, 2)            # même prix : 22 % de marge
        self.assertAlmostEqual(p[0]['marge'], 12.06, 2)
        vue = so._pool_propositions_client()[0]
        self.assertFalse({'marge', 'gain', 'fournisseur', 'marge_pct'} & set(vue))
        self.assertTrue(so._pool_accepter_equivalent(p[0]['ligne'].id, self.eq.id))
        l = so.order_line[0]
        self.assertEqual((l.product_id, l.product_uom_qty), (self.weltico, 2))
        self.assertAlmostEqual(l.price_unit, 14.90, 2)
        l.product_uom_qty = 3                                       # le prix convenu tient
        self.assertAlmostEqual(l.price_unit, 14.90, 2)
        self.assertFalse(so._pool_propositions())

    def test_prix_site_si_marge_insuffisante(self):
        so = self.commande(self.astral, livraison=20.0)
        self.assertAlmostEqual(so._pool_propositions()[0]['prix'], 17.40, 2)

    def test_pas_de_proposition(self):
        self.eq.etat = 'a_valider'
        self.assertFalse(self.commande(self.astral)._pool_propositions())
        self.eq.etat = 'valide'
        so = self.commande(self.weltico)                            # déjà le meilleur
        self.assertFalse(so._pool_propositions())
        so = self.commande(self.astral)
        so.order_line[0].pool_equivalence_refusee = True
        self.assertFalse(so._pool_propositions())
        self.assertTrue(so._pool_propositions(pour_client=False))
        self.weltico.product_tmpl_id.is_published = False
        self.assertFalse(so._pool_propositions(pour_client=False))

    def test_fournisseur_sans_bareme(self):
        self.eq.equivalent_id = self.inconnu
        self.assertFalse(self.commande(self.astral)._pool_propositions())

    def test_confirmation_et_bouton(self):
        so = self.commande(self.astral)
        so.action_pool_comparer()
        so.action_confirm()
        self.assertEqual(so.state, 'sale')
        self.assertTrue(so.message_ids.filtered(lambda m: 'Comparateur' in (m.body or '')))

    def test_recherche(self):
        self.env['res.lang']._activate_lang('fr_BE')
        self.eq.unlink()
        cat = self.env['product.public.category'].create({'name': 'Traversees'})
        (self.astral | self.weltico).product_tmpl_id.public_categ_ids = cat
        self.astral.name, self.weltico.name = 'Traversée de paroi béton 2" x 50 mm (15658)', 'Traversée de paroi béton 2" x 50 mm (62370)'
        r = self.env['pool.equivalence']._chercher_equivalences()
        paire = r.filtered(lambda e: e.product_id == self.astral)
        self.assertEqual(paire.equivalent_id, self.weltico)
        self.assertEqual(paire.etat, 'a_valider')
        self.assertFalse(self.env['pool.equivalence']._chercher_equivalences())

    def test_ressemblance_cotes(self):
        E = self.env['pool.equivalence']
        a, b = E._signature('Vanne 6 voies 1½" latérale'), E._signature('Vanne 6 voies 2" latérale')
        self.assertEqual(E._ressemblance(a, E._signature('Vanne 32 mm')), 0)
        self.assertLess(E._ressemblance(a, b), 62)

    def test_textes_client(self):
        """Textes montrés au client : comparaison de prix, aucun nom de fournisseur."""
        so = self.commande(self.astral)
        so.website_id = 6
        vue = so.with_context(lang='en_US')._pool_propositions_client()
        self.assertEqual(vue[0]['comparaison'], 'Same price as your item')
        self.assertNotIn('AFP', str(vue))


@tagged('post_install', '-at_install', 'pool_equivalents')
class TestPagePanier(HttpCase):

    def test_panier_http(self):
        """Parcours réel d'un visiteur : ajout au panier, proposition affichée, puis acceptée."""
        env = self.env
        flu = env['res.partner'].create({'name': 'FLUTEST', 'pool_bareme_port': 'fluidra'})
        afp = env['res.partner'].create({'name': 'AFPTEST', 'pool_bareme_port': 'afp'})
        a, b = [env['product.product'].create({
            'name': n, 'lst_price': p, 'standard_price': c, 'type': 'consu', 'is_pool_product': True,
            'is_published': True, 'website_id': False,
            'seller_ids': [(0, 0, {'partner_id': f.id, 'price': c})]})
            for n, p, c, f in (('ARTICLE ASTRAL', 14.9, 9.17, flu), ('ARTICLE WELTICO', 17.4, 9.82, afp))]
        eq = env['pool.equivalence'].create({'product_id': a.id, 'equivalent_id': b.id, 'etat': 'valide',
                                             'points_communs': 'memes cotes'})
        site = env['website'].browse(6)
        site.domain = self.base_url()
        self.make_jsonrpc_request('/shop/cart/add', {
            'product_template_id': a.product_tmpl_id.id, 'product_id': a.id, 'quantity': 2})
        order = env['sale.order'].search([('website_id', '=', site.id)], order='id desc', limit=1)
        self.assertEqual(order.order_line.product_id, a)
        html = self.url_open('/shop/cart').text
        self.assertIn('ARTICLE WELTICO', html)
        self.assertIn('memes cotes', html)
        self.assertNotIn('AFPTEST', html)
        import re
        jeton = re.search(r'action="/shop/cart/equivalent".*?name="csrf_token" value="([^"]+)"', html, re.S).group(1)
        r = self.url_open('/shop/cart/equivalent', data={
            'csrf_token': jeton, 'line_id': order.order_line.id, 'equivalence_id': eq.id, 'choix': 'accepter'})
        self.assertEqual(r.status_code, 200)
        order.invalidate_recordset()
        self.assertEqual(order.order_line.product_id, b)
        self.assertNotIn('lp-equiv-titre', self.url_open('/shop/cart').text)

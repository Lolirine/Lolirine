from email.message import EmailMessage

from odoo.tests import TransactionCase, tagged

DESINSCRIPTION = {'List-Unsubscribe': '<https://exemple.com/u>'}


@tagged('post_install', '-at_install')
class TestTriPistes(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tag = cls.env['crm.tag'].search([('name', '=', 'Questions et sollicitations')], limit=1) \
            or cls.env['crm.tag'].create({'name': 'Questions et sollicitations'})
        cls.env['ir.config_parameter'].set_param('lolirine_tri_pistes.expediteurs', 'infos@pubconnue.fr, promo.example')
        domaine = cls.env['mail.alias.domain'].search([], limit=1) \
            or cls.env['mail.alias.domain'].create({'name': 'tri.example.com'})
        cls.env.company.alias_domain_id = domaine
        cls.alias = cls.env['mail.alias'].create({
            'alias_name': 'tri-pistes', 'alias_domain_id': domaine.id, 'alias_contact': 'everyone',
            'alias_model_id': cls.env['ir.model']._get_id('crm.lead'), 'alias_defaults': "{'type': 'lead'}"})
        cls.n = 0

    def recevoir(self, de, sujet, corps="Bonjour", entetes=None):
        type(self).n += 1
        m = EmailMessage()
        m['From'], m['To'], m['Subject'] = de, self.alias.alias_full_name, sujet
        m['Message-Id'] = '<piste-%s@test>' % self.n
        for k, v in (entetes or {}).items():
            m[k] = v
        m.set_content(corps)
        ident = self.env['mail.thread'].message_process(False, m.as_bytes())
        return self.env['crm.lead'].with_context(active_test=False).browse(ident)

    def test_ecartes(self):
        for args in (
            ('noreply-dmarc-support@google.com', 'Report domain: lolirinepoolstore.be Submitter: google.com Report-ID: 1'),
            ('otto@pub.example', '17 days left at $999', 'x', DESINSCRIPTION),
            ('infos@pubconnue.fr', 'Stop met hoge kosten'),
            ('newsletter@mail.promo.example', 'Le folder'),
        ):
            piste = self.recevoir(*args)
            self.assertTrue(piste.lolirine_ecartee and not piste.active, args)
            self.assertFalse(piste.message_partner_ids)
            self.assertTrue(piste.message_ids.filtered(lambda x: x.message_type == 'email'), "le courriel est conservé")
        piste.action_lolirine_remettre()
        self.assertTrue(piste.active and not piste.lolirine_ecartee and self.tag not in piste.tag_ids)

    def test_clients_gardes(self):
        for args in (
            ('jean@gmail.com', 'piscine', 'Bonjour, combien pour une pompe ?'),
            ('jean@gmail.com', 'Bonjour', 'x', DESINSCRIPTION),
            ('jean@gmail.com', '(aucun objet)', ''),
            ('secretariat@societe.example', 'Pompe à chaleur', 'Prix pour 75 m³ ?'),
            ('noreply@plateforme.example', 'Nouvelle demande de devis dans votre région', 'x', DESINSCRIPTION),
            ('noreply@google.example', 'You have a new message from a customer', 'x', DESINSCRIPTION),
            ('news@one.fluidra.com', 'Suspension temporaire', 'x', DESINSCRIPTION),
            ('a@societe.example', 'Bonjour', 'Concerne POOL-2026-00099', DESINSCRIPTION),
            ('a@societe.example', 'Re: bonjour', 'ok', {'List-Unsubscribe': '<x>', 'References': '<1-openerp@lolirine-odoo>'}),
        ):
            piste = self.recevoir(*args)
            self.assertTrue(piste.active and not piste.lolirine_ecartee, args)

    def test_client_connu(self):
        self.env['crm.lead'].create({'name': 'Projet', 'type': 'opportunity', 'email_from': 'contact@pubconnu2.example'})
        self.assertTrue(self.recevoir('contact@pubconnu2.example', 'Hello', 'x', DESINSCRIPTION).active)

    def test_demarchage_signale_mais_garde(self):
        piste = self.recevoir('x@outlook.com', 'Web design...')
        self.assertTrue(piste.active and self.tag in piste.tag_ids)

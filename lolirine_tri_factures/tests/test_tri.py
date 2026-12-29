from email.message import EmailMessage

import fitz

from odoo.tests import TransactionCase, tagged


def pdf(texte):
    doc = fitz.open()
    if texte:
        doc.new_page().insert_text((50, 60), texte, fontsize=10)
    else:
        doc.new_page()
    return doc.tobytes()


FACTURE = "SRL Exemple\nFacture n° 2026/145\nDate : 12/12/2026\nTotal TVAC 121,00 EUR\nIBAN et TVA de la societe"
CONSTAT = "Constat de sortie du locataire\nCles manquantes 78,65\nTotal des degats de la maison 609,00 EUR"


@tagged('post_install', '-at_install')
class TestTri(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.journal = cls.env['account.journal'].search([('type', '=', 'purchase')], limit=1) \
            or cls.env['account.journal'].create({'name': 'Achats', 'type': 'purchase', 'code': 'ACHT'})
        domaine = cls.env['mail.alias.domain'].search([], limit=1) \
            or cls.env['mail.alias.domain'].create({'name': 'tri.example.com'})
        cls.env.company.alias_domain_id = domaine
        cls.journal.alias_id.write({'alias_name': 'achats-tri', 'alias_domain_id': domaine.id, 'alias_contact': 'everyone'})
        cls.adresse = cls.journal.alias_id.alias_full_name
        cls.n = 0

    def recevoir(self, sujet, pieces, de='quelquun@exemple-tri.be'):
        type(self).n += 1
        m = EmailMessage()
        m['From'], m['To'], m['Subject'] = de, self.adresse, sujet
        m['Message-Id'] = '<tri-%s@exemple-tri.be>' % self.n
        m.set_content("Bonjour")
        for nom, contenu in pieces:
            m.add_attachment(contenu, maintype='application', subtype='pdf', filename=nom)
        F, E = self.env['account.move'], self.env['lolirine.courriel.ecarte']
        avant = (F.search_count([]), E.search_count([]))
        self.env['mail.thread'].message_process('account.move', m.as_bytes())
        return F.search_count([]) - avant[0], E.search_count([]) - avant[1]

    def test_facture(self):
        self.assertEqual(self.recevoir("Votre document", [('doc.pdf', pdf(FACTURE))]), (1, 0))

    def test_constat_ecarte_puis_repris(self):
        self.assertEqual(self.recevoir("Etat des lieux", [('a.pdf', pdf(CONSTAT)), ('b.pdf', pdf(''))]), (0, 1))
        ecarte = self.env['lolirine.courriel.ecarte'].search([], limit=1)
        self.assertEqual(len(ecarte.attachment_ids), 2)
        self.assertEqual(ecarte.journal_id, self.journal)
        ecarte.action_creer_facture()
        self.assertTrue(ecarte.est_facture and ecarte.move_ids)
        self.assertEqual(ecarte.move_ids.journal_id, self.journal)
        self.assertEqual(len(ecarte.attachment_ids), 2)

    def test_publicite_sans_piece(self):
        self.assertEqual(self.recevoir("Le folder de la semaine", []), (0, 0))

    def test_scan_annonce(self):
        self.assertEqual(self.recevoir("Facture de decembre", [('scan.pdf', pdf(''))]), (1, 0))

    def test_devis(self):
        self.assertEqual(self.recevoir("Votre offre", [('Devis 12.pdf', pdf("Devis 12\nTotal de l'offre 500,00 TVA"))]), (0, 1))

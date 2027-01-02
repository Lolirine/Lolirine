"""Avertissement du gérant quand un client paie une commande du Pool Store.

* À la confirmation d'une commande du site 6 (sur le site, une commande est
  confirmée quand le paiement est accepté), un avertissement est mis en file.
* La tâche planifiée (toutes les 10 min, et tout de suite après le paiement)
  envoie :
    - un message d'OdooBot + une activité « Envoyer les bons fournisseurs » ;
    - un e-mail avec le détail par fournisseur et un PDF par bon de commande
      fournisseur (les articles d'un même fournisseur sont sur le même bon) ;
    - un message de résumé sur le téléphone (Telegram et/ou WhatsApp via
      CallMeBot), seulement entre l'heure de début
      et l'heure de fin (8 h – 20 h par défaut, heure de Bruxelles) ; en
      dehors, il attend le lendemain matin.

Paramètres système (préfixe lolirine_pool_alerte_commande.) :
    email          destinataire(s) de l'e-mail (défaut : info@lolirinepoolstore.be)
    utilisateur    id de l'utilisateur prévenu par OdooBot (défaut : 2)
    telegram_token   jeton du bot Telegram (donné par @BotFather)
    telegram_chat_id identifiant de votre conversation avec le bot
    callmebot_tel    numéro WhatsApp au format +32… (si CallMeBot)
    callmebot_cle    clé fournie par CallMeBot
    heure_debut / heure_fin   plage d'envoi sur le téléphone (défaut 8 et 20)
"""
import base64
import logging
from datetime import datetime, timedelta

import pytz
import requests
from markupsafe import Markup, escape

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

P = 'lolirine_pool_alerte_commande.'
SITE_POOL_STORE = 6
RAPPORT_BC = 'lolirine_pool_dropship.report_dropship_purchase_order_document'


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def action_confirm(self):
        res = super().action_confirm()
        Alerte = self.env['lolirine.alerte.commande'].sudo()
        nouvelles = False
        for order in self:
            if order.website_id.id == SITE_POOL_STORE and not Alerte.search_count([('order_id', '=', order.id)]):
                Alerte.create({'order_id': order.id})
                nouvelles = True
        if nouvelles:
            cron = self.env.ref('lolirine_pool_alerte_commande.cron_alerte_commande', raise_if_not_found=False)
            if cron:
                cron.sudo()._trigger()
        return res


class LolirineAlerteCommande(models.Model):
    _name = 'lolirine.alerte.commande'
    _description = 'Avertissement de commande payée (Pool Store)'
    _order = 'id desc'

    order_id = fields.Many2one('sale.order', 'Commande', required=True, ondelete='cascade', index=True)
    state = fields.Selection([('a_envoyer', 'À envoyer'), ('envoye', 'Envoyé'), ('erreur', 'Erreur')],
                             'E-mail et OdooBot', default='a_envoyer', index=True)
    whatsapp_state = fields.Selection([('attente', 'En attente'), ('envoye', 'Envoyé'),
                                       ('non_configure', 'Non configuré'), ('erreur', 'Erreur')],
                                      'WhatsApp', default='attente', index=True)
    date_envoi = fields.Datetime('Envoyé le')
    whatsapp_date = fields.Datetime('Message téléphone envoyé le')
    note = fields.Text()

    # ── paramètres ────────────────────────────────────────────────────────
    @api.model
    def _param(self, cle, defaut=''):
        # .strip() : un espace collé avec un jeton ou un numéro le rend invalide
        return (self.env['ir.config_parameter'].sudo().get_param(P + cle) or '').strip() or defaut

    @api.model
    def _dans_les_heures(self):
        maintenant = datetime.now(pytz.timezone('Europe/Brussels'))
        debut = int(self._param('heure_debut', '8'))
        fin = int(self._param('heure_fin', '20'))
        return debut <= maintenant.hour < fin

    # ── contenu ───────────────────────────────────────────────────────────
    def _bons_fournisseurs(self):
        return self.env['purchase.order'].sudo().search([('dropship_sale_id', '=', self.order_id.id)])

    def _lignes_sans_fournisseur(self):
        res = self.env['sale.order.line']
        for ligne in self.order_id.order_line:
            if ligne.display_type or not ligne.product_id or ligne.product_id.type == 'service':
                continue
            if 'is_delivery' in ligne._fields and ligne.is_delivery:
                continue
            if 'dropship_supplier_id' in ligne._fields and not ligne.dropship_supplier_id:
                res |= ligne
        return res

    def _lien(self):
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '')
        return '%s/odoo/sales/%s' % (base, self.order_id.id)

    def _montant(self):
        o = self.order_id
        return '%s %s' % (('{:,.2f}'.format(o.amount_total)).replace(',', ' ').replace('.', ','),
                          o.currency_id.symbol or '€')

    def _texte_whatsapp(self):
        o = self.order_id
        lignes = ['🛒 Commande payée %s — %s' % (o.name, self._montant()),
                  '%s · %s' % (o.partner_id.name or '', o.partner_shipping_id.city or '')]
        for po in self._bons_fournisseurs():
            lignes.append('📦 %s : bon %s (%d art.)' % (po.partner_id.name, po.name, len(po.order_line)))
        sans = self._lignes_sans_fournisseur()
        if sans:
            lignes.append('⚠ %d article(s) sans fournisseur : à attribuer' % len(sans))
        lignes.append(self._lien())
        return '\n'.join(lignes)

    def _html_email(self):
        o = self.order_id
        h = [Markup('<p>Le client <b>%s</b> a payé la commande <b>%s</b> (%s).</p>') % (
            o.partner_id.name or '', o.name, self._montant())]
        adr = o.partner_shipping_id
        h.append(Markup('<p>Livraison : %s, %s %s %s</p>') % (
            adr.name or '', adr.street or '', adr.zip or '', adr.city or ''))
        for po in self._bons_fournisseurs():
            h.append(Markup('<h3 style="margin:16px 0 4px">%s — bon %s (%s)</h3><ul>') % (
                po.partner_id.name, po.name, dict(po._fields['state'].selection).get(po.state, po.state)))
            for l in po.order_line:
                ref = l.supplier_product_ref if 'supplier_product_ref' in l._fields else ''
                h.append(Markup('<li>%s × %s%s</li>') % (
                    ('%g' % l.product_qty), l.name or l.product_id.display_name,
                    Markup(' <small>(réf. fournisseur %s)</small>') % ref if ref else ''))
            h.append(Markup('</ul>'))
        sans = self._lignes_sans_fournisseur()
        if sans:
            h.append(Markup('<p style="color:#b91c1c"><b>⚠ Articles sans fournisseur retenu</b> '
                            '(aucun bon créé pour eux) :</p><ul>'))
            for l in sans:
                h.append(Markup('<li style="color:#b91c1c">%s × %s</li>') % ('%g' % l.product_uom_qty,
                                                                          l.product_id.display_name))
            h.append(Markup('</ul>'))
        h.append(Markup('<p>Les bons fournisseurs sont en pièces jointes, en brouillon : vérifiez-les puis '
                        'envoyez-les depuis la commande.</p><p><a href="%s">Ouvrir la commande %s</a></p>') % (
            self._lien(), o.name))
        return Markup('').join(h)

    # ── envois ────────────────────────────────────────────────────────────
    def _envoyer_email_et_odoobot(self):
        self.ensure_one()
        o = self.order_id
        corps = self._html_email()
        # pièces jointes : un PDF par bon fournisseur
        pieces = []
        Rapport = self.env['ir.actions.report'].sudo()
        # le rapport est cherché par son nom technique : passé tel quel, Odoo le prend
        # pour l'identifiant de la vue QWeb et refuse de l'imprimer
        rapport = Rapport.search([('report_name', '=', RAPPORT_BC)], limit=1) \
            or self.env.ref('purchase.action_report_purchase_order', raise_if_not_found=False)
        echecs = []
        for po in self._bons_fournisseurs():
            try:
                pdf, _t = Rapport._render_qweb_pdf(rapport, po.ids)
                pieces.append(self.env['ir.attachment'].sudo().create({
                    'name': 'Bon fournisseur %s - %s.pdf' % (po.name, po.partner_id.name),
                    'datas': base64.b64encode(pdf), 'mimetype': 'application/pdf',
                    'res_model': 'purchase.order', 'res_id': po.id,
                }).id)
            except Exception as e:  # noqa: BLE001
                _logger.exception("Avertissement %s : PDF du bon %s non généré", o.name, po.name)
                echecs.append('PDF %s non généré : %s' % (po.name, str(e)[:200]))
        if echecs:
            self.note = '\n'.join(echecs)
        destinataires = self._param('email', 'info@lolirinepoolstore.be')
        expediteur = self._param('expediteur', 'Lolirine Pool Store <info@lolirinepoolstore.be>')
        mail = self.env['mail.mail'].sudo().create({
            'subject': '🛒 Commande payée %s — %s — bons fournisseurs à envoyer' % (o.name, self._montant()),
            'body_html': corps,
            'email_to': destinataires,
            'email_from': expediteur,
            'attachment_ids': [(6, 0, pieces)],
            'auto_delete': False,
        })
        mail.send()

        # OdooBot + activité pour le gérant
        user = self.env['res.users'].sudo().browse(int(self._param('utilisateur', '2'))).exists()
        if user:
            try:
                odoobot = self.env.ref('base.partner_root')
                canal = self.env['discuss.channel'].with_user(self.env.ref('base.user_root')) \
                    .sudo()._get_or_create_chat([user.partner_id.id])
                canal.sudo().message_post(body=corps, author_id=odoobot.id, message_type='comment',
                                          subtype_xmlid='mail.mt_comment')
            except Exception:  # noqa: BLE001
                _logger.exception("Avertissement %s : message OdooBot non posté", o.name)
            o.sudo().activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary='Envoyer les bons fournisseurs',
                note=Markup('Commande payée : vérifier et envoyer %d bon(s) fournisseur.') % len(
                    self._bons_fournisseurs()))

    def _envoyer_whatsapp(self):
        """Message sur le téléphone : Telegram et/ou WhatsApp (CallMeBot), selon ce qui est configuré."""
        self.ensure_one()
        texte = self._texte_whatsapp()
        envoyes, erreurs = [], []
        token, chat = self._param('telegram_token'), self._param('telegram_chat_id')
        if token and chat:
            rep = requests.post('https://api.telegram.org/bot%s/sendMessage' % token, timeout=30,
                                json={'chat_id': chat, 'text': texte, 'disable_web_page_preview': True})
            (envoyes if rep.status_code == 200 and rep.json().get('ok') else erreurs).append(
                'Telegram' if rep.status_code == 200 else 'Telegram %s : %s' % (rep.status_code, rep.text[:300]))
        tel, cle = self._param('callmebot_tel'), self._param('callmebot_cle')
        if tel and cle:
            rep = requests.get('https://api.callmebot.com/whatsapp.php',
                               params={'phone': tel, 'text': texte, 'apikey': cle}, timeout=30)
            if rep.status_code == 200 and 'error' not in rep.text.lower()[:200]:
                envoyes.append('WhatsApp')
            else:
                erreurs.append('WhatsApp %s : %s' % (rep.status_code, rep.text[:300]))
        if not envoyes and not erreurs:
            self.whatsapp_state = 'non_configure'
        elif envoyes:
            self.write({'whatsapp_state': 'envoye', 'whatsapp_date': fields.Datetime.now(),
                        'note': ('Envoyé par %s. %s' % (', '.join(envoyes), ' '.join(erreurs))).strip()})
        else:
            self.write({'whatsapp_state': 'erreur', 'note': ' '.join(erreurs)[:1000]})

    @api.model
    def _cron_traiter(self):
        for a in self.search([('state', '=', 'a_envoyer')], limit=20):
            try:
                a._envoyer_email_et_odoobot()
                a.write({'state': 'envoye', 'date_envoi': fields.Datetime.now()})
            except Exception as e:  # noqa: BLE001
                self.env.cr.rollback()
                _logger.exception("Avertissement de la commande %s non envoyé", a.order_id.name)
                a.write({'state': 'erreur', 'note': str(e)[:1000]})
            self.env.cr.commit()
        if not self._dans_les_heures():
            return
        for a in self.search([('whatsapp_state', '=', 'attente')], limit=20):
            try:
                a._envoyer_whatsapp()
            except Exception as e:  # noqa: BLE001
                _logger.exception("WhatsApp de la commande %s non envoyé", a.order_id.name)
                a.write({'whatsapp_state': 'erreur', 'note': str(e)[:1000]})
            self.env.cr.commit()

    # ── résumé quotidien sur le téléphone ─────────────────────────────────
    @api.model
    def _euros(self, montant):
        return ('{:,.2f}'.format(montant)).replace(',', ' ').replace('.', ',') + ' €'

    @api.model
    def _texte_resume_quotidien(self):
        """Résumé du matin : commandes, paniers abandonnés, devis en attente, demandes, échéances."""
        env = self.env
        maintenant = fields.Datetime.now()
        hier = maintenant - timedelta(hours=24)
        SO = env['sale.order'].sudo()
        site = env['website'].sudo().browse(SITE_POOL_STORE)
        public = site.user_id.partner_id
        lignes = ['☀️ Pool Store — résumé du %s' % datetime.now(pytz.timezone('Europe/Brussels')).strftime('%d/%m/%Y')]

        payees = SO.search([('website_id', '=', SITE_POOL_STORE), ('state', '=', 'sale'), ('date_order', '>=', hier)])
        lignes.append('')
        lignes.append('🛒 Commandes payées (24 h) : %d%s' % (
            len(payees), (' — ' + self._euros(sum(payees.mapped('amount_total')))) if payees else ''))
        for o in payees[:8]:
            lignes.append('  • %s — %s — %s' % (o.name, o.partner_id.name or '', self._euros(o.amount_total)))

        paniers = SO.search([('website_id', '=', SITE_POOL_STORE), ('state', '=', 'draft'),
                             ('order_line', '!=', False), ('write_date', '>=', hier)], order='amount_total desc')
        connus = paniers.filtered(lambda o: o.partner_id != public)
        anonymes = paniers - connus
        lignes.append('')
        lignes.append('🧺 Paniers non finalisés (24 h) : %d' % len(paniers))
        for o in connus[:8]:
            lignes.append('  • %s — %s — %s — %s' % (
                o.name, o.partner_id.name or '', o.partner_id.email or 'sans e-mail', self._euros(o.amount_total)))
        if anonymes:
            lignes.append('  • %d anonyme(s) — %s' % (len(anonymes), self._euros(sum(anonymes.mapped('amount_total')))))

        devis = SO.search([('website_id', '=', SITE_POOL_STORE), ('state', '=', 'sent')], order='date_order')
        lignes.append('')
        lignes.append('📄 Devis envoyés en attente : %d%s' % (
            len(devis), (' — ' + self._euros(sum(devis.mapped('amount_total')))) if devis else ''))
        aujourdhui = fields.Date.today()
        expires = devis.filtered(lambda o: o.validity_date and o.validity_date < aujourdhui)
        bientot = devis.filtered(lambda o: o.validity_date and aujourdhui <= o.validity_date <= aujourdhui + timedelta(days=7))
        if bientot:
            lignes.append('  ⏳ Expirent sous 7 jours :')
            for o in bientot.sorted('validity_date')[:8]:
                lignes.append('  • %s — %s — %s — valable jusqu\'au %s' % (
                    o.name, o.partner_id.name or '', self._euros(o.amount_total), o.validity_date.strftime('%d/%m')))
        if expires:
            lignes.append('  ⚠️ Expirés sans réponse : %d (%s)' % (
                len(expires), ', '.join('%s %s' % (o.name, o.partner_id.name or '') for o in expires[:6])))
        autres = devis - bientot - expires
        for o in autres[:5]:
            jours = (maintenant - o.date_order).days if o.date_order else 0
            lignes.append('  • %s — %s — %s — envoyé il y a %d j' % (o.name, o.partner_id.name or '', self._euros(o.amount_total), jours))

        if 'crm.lead' in env:
            Lead = env['crm.lead'].sudo()
            domaine = [('create_date', '>=', hier), ('team_id.name', 'ilike', 'Pool')]
            if 'tag_ids' in Lead._fields:
                domaine.append(('tag_ids', '=', False))
            demandes = Lead.search(domaine, order='id desc')
            lignes.append('')
            lignes.append('✉️ Nouvelles demandes (24 h) : %d' % len(demandes))
            for d in demandes[:6]:
                lignes.append('  • %s' % (d.name or '')[:70])

        if 'purchase.order' in env:
            PO = env['purchase.order'].sudo()
            if 'dropship_sale_id' in PO._fields:
                bons = PO.search([('dropship_sale_id', '!=', False), ('state', '=', 'draft')])
                if bons:
                    lignes.append('')
                    lignes.append('📦 Bons fournisseurs non envoyés : %d' % len(bons))
                    for b in bons[:5]:
                        lignes.append('  • %s — %s' % (b.name, b.partner_id.name or ''))

        Move = env['account.move'].sudo()
        limite = fields.Date.today() + timedelta(days=7)
        echeances = Move.search([('move_type', '=', 'in_invoice'), ('state', '=', 'posted'),
                                 ('payment_state', 'in', ('not_paid', 'partial')),
                                 ('invoice_date_due', '<=', limite)], order='invoice_date_due')
        lignes.append('')
        lignes.append('💶 Factures fournisseurs à payer sous 7 jours : %d%s' % (
            len(echeances), (' — ' + self._euros(sum(echeances.mapped('amount_residual')))) if echeances else ''))
        for m in echeances[:6]:
            lignes.append('  • %s — %s — %s' % (
                m.partner_id.name or '', self._euros(m.amount_residual),
                m.invoice_date_due.strftime('%d/%m') if m.invoice_date_due else ''))
        return '\n'.join(lignes)

    @api.model
    def _cron_resume_quotidien(self):
        """Tâche planifiée du matin : envoie le résumé sur Telegram."""
        token, chat = self._param('telegram_token'), self._param('telegram_chat_id')
        if not (token and chat):
            _logger.info("Résumé quotidien Pool Store : Telegram non configuré")
            return False
        texte = self._texte_resume_quotidien()
        for debut in range(0, len(texte), 3900):
            rep = requests.post('https://api.telegram.org/bot%s/sendMessage' % token, timeout=30,
                                json={'chat_id': chat, 'text': texte[debut:debut + 3900],
                                      'disable_web_page_preview': True})
            if rep.status_code != 200:
                _logger.warning("Résumé quotidien Pool Store : Telegram %s %s", rep.status_code, rep.text[:300])
                return False
        return True

    def action_renvoyer(self):
        """Bouton : renvoyer l'avertissement (e-mail, OdooBot, WhatsApp)."""
        self.write({'state': 'a_envoyer', 'whatsapp_state': 'attente', 'note': False})
        self._cron_traiter()

"""Lien entre les commandes du Pool Store et le CRM.

* Une commande passée sur le site Pool Store (site 6) crée, à sa confirmation,
  une opportunité dans l'équipe Pool Store si elle n'en a pas déjà une.
  Elle est placée en « Commande payée » si un paiement en ligne est accepté,
  sinon en « Commande confirmée – à payer ».
* Une tâche planifiée (toutes les 15 min) passe en « Commande payée » les
  opportunités Pool Store en « Commande confirmée – à payer » dont toutes les
  factures client validées sont payées (ou dont la commande du site a un
  paiement en ligne accepté).
"""
import logging

from markupsafe import Markup

from odoo import api, models

_logger = logging.getLogger(__name__)

SITE_POOL_STORE = 6
EQUIPE_POOL_STORE = 4
ETAPE_A_PAYER = 13   # « Commande confirmée – à payer »
ETAPE_PAYEE = 12     # « Commande payée »


def _etape(env, stage_id):
    return env['crm.stage'].sudo().browse(stage_id).exists()


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def action_confirm(self):
        res = super().action_confirm()
        try:
            self._lolirine_creer_opportunite()
        except Exception:  # noqa: BLE001 — ne jamais bloquer une commande pour le CRM
            _logger.exception("Pool Store : opportunité CRM non créée pour %s", self.mapped('name'))
        return res

    def _lolirine_paiement_en_ligne(self):
        self.ensure_one()
        return any(t.state == 'done' for t in self.sudo().transaction_ids)

    def _lolirine_creer_opportunite(self):
        Lead = self.env['crm.lead'].sudo()
        for order in self.sudo():
            if order.website_id.id != SITE_POOL_STORE or order.opportunity_id:
                continue
            etape = _etape(self.env, ETAPE_PAYEE if order._lolirine_paiement_en_ligne() else ETAPE_A_PAYER)
            client = order.partner_id
            vals = {
                'name': '[Pool Store] Commande en ligne %s – %s' % (order.name, client.name or ''),
                'type': 'opportunity',
                'team_id': EQUIPE_POOL_STORE,
                'partner_id': client.id,
                'email_from': client.email,
                'phone': client.phone,
                'expected_revenue': order.amount_untaxed,
                'user_id': order.user_id.id or False,
            }
            if etape:
                vals['stage_id'] = etape.id
            lead = Lead.create(vals)
            order.opportunity_id = lead.id
            lead.message_post(
                body=Markup('<p>Opportunité créée automatiquement pour la commande du site '
                            '<b>%s</b> (%s HTVA).</p>') % (order.name, '%.2f €' % order.amount_untaxed),
                message_type='comment', subtype_xmlid='mail.mt_note')


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    def _lolirine_commande_payee(self):
        """Vrai si toutes les factures client validées des commandes sont payées,
        ou si une commande du site a un paiement en ligne accepté."""
        self.ensure_one()
        commandes = self.sudo().order_ids.filtered(lambda o: o.state == 'sale')
        if not commandes:
            return False
        factures = commandes.invoice_ids.filtered(
            lambda m: m.move_type == 'out_invoice' and m.state == 'posted')
        if factures:
            return all(m.payment_state in ('paid', 'in_payment') for m in factures)
        return any(o.website_id.id == SITE_POOL_STORE and o._lolirine_paiement_en_ligne() for o in commandes)

    @api.model
    def _cron_lolirine_commandes_payees(self):
        a_payer, payee = _etape(self.env, ETAPE_A_PAYER), _etape(self.env, ETAPE_PAYEE)
        if not a_payer or not payee:
            return
        for lead in self.sudo().search([('stage_id', '=', a_payer.id), ('type', '=', 'opportunity')]):
            try:
                if lead._lolirine_commande_payee():
                    lead.stage_id = payee.id
                    lead.message_post(
                        body=Markup('<p>Paiement constaté : opportunité passée automatiquement en '
                                    '« Commande payée ».</p>'),
                        message_type='comment', subtype_xmlid='mail.mt_note')
            except Exception:  # noqa: BLE001
                _logger.exception("Pool Store : étape CRM non mise à jour pour l'opportunité %s", lead.id)

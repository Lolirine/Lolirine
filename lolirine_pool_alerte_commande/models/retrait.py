"""Retrait des commandes à Boninne : bon de retrait signé par le client.

* Une commande dont le mode de livraison est un retrait (« Retrait à Boninne »)
  affiche un onglet « Retrait » : signature du client (sur tablette / téléphone
  via l'application Odoo), nom du signataire, date du retrait.
* Le bouton « Valider le retrait » enregistre la date, joint le bon de retrait
  signé (PDF) au fil de la commande et laisse une note.
* Le bon de retrait s'imprime aussi vierge (menu Imprimer ou bouton « Bon de
  retrait ») pour une signature sur papier.
"""
import base64
import logging

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

RAPPORT_RETRAIT = 'lolirine_pool_alerte_commande.action_report_bon_retrait'


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    lolirine_est_retrait = fields.Boolean(
        "Retrait au dépôt", compute='_compute_lolirine_est_retrait', store=True,
        help="Commande à retirer par le client au dépôt de Boninne.")
    retrait_signature = fields.Binary("Signature du client (retrait)", attachment=True, copy=False)
    retrait_signe_par = fields.Char("Retiré par", copy=False)
    retrait_date = fields.Datetime("Date du retrait", copy=False, readonly=True)

    @api.depends('carrier_id', 'carrier_id.name')
    def _compute_lolirine_est_retrait(self):
        for order in self:
            carrier = order.carrier_id
            order.lolirine_est_retrait = bool(carrier) and (
                getattr(carrier, 'delivery_type', '') == 'in_store'
                or 'retrait' in (carrier.name or '').lower()
            )

    def _lolirine_lignes_retrait(self):
        self.ensure_one()
        return self.order_line.filtered(
            lambda l: not l.display_type and not getattr(l, 'is_delivery', False) and l.product_uom_qty)

    def _lolirine_retrait_paye(self):
        self.ensure_one()
        if any(t.state == 'done' for t in self.sudo().transaction_ids):
            return True
        factures = self.invoice_ids.filtered(lambda f: f.move_type == 'out_invoice' and f.state == 'posted')
        return bool(factures) and all(f.payment_state in ('paid', 'in_payment') for f in factures)

    def action_imprimer_bon_retrait(self):
        """Ouvre le bon dans un nouvel onglet pour vérification (impression ou
        téléchargement ensuite depuis la visionneuse PDF du navigateur)."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': '/report/pdf/lolirine_pool_alerte_commande.report_bon_retrait_document/%s' % self.id,
            'target': 'new',
        }

    def action_valider_retrait(self):
        for order in self:
            if not order.retrait_signature:
                raise UserError(_("Faites d'abord signer le client dans l'onglet « Retrait »."))
            if not order.retrait_signe_par:
                order.retrait_signe_par = order.partner_id.name
            order.retrait_date = fields.Datetime.now()
            attachment_ids = []
            try:
                pdf, _type = self.env['ir.actions.report']._render_qweb_pdf(RAPPORT_RETRAIT, order.ids)
                attachment = self.env['ir.attachment'].create({
                    'name': 'Bon_de_retrait_%s_signe.pdf' % (order.name or '').replace('/', '_'),
                    'type': 'binary',
                    'datas': base64.b64encode(pdf),
                    'res_model': 'sale.order',
                    'res_id': order.id,
                    'mimetype': 'application/pdf',
                })
                attachment_ids = attachment.ids
            except Exception:
                _logger.exception("Bon de retrait : PDF non généré pour %s", order.name)
            order.message_post(
                body=Markup("<p>📦 <strong>Marchandise retirée</strong> au dépôt de Boninne par %s le %s. "
                            "Bon de retrait signé joint.</p>") % (
                    order.retrait_signe_par,
                    fields.Datetime.context_timestamp(order, order.retrait_date).strftime('%d/%m/%Y à %H:%M')),
                message_type='comment', subtype_xmlid='mail.mt_note', attachment_ids=attachment_ids)
        return True

    def action_annuler_retrait(self):
        self.write({'retrait_date': False, 'retrait_signature': False})
        return True

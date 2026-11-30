# -*- coding: utf-8 -*-
"""Facture d'entrée au prorata : ne pas sauter la facture du mois suivant.

Cas Wart (CTR/2026/066, novembre 2026) : la facture d'entrée (prorata du
26 au 31/10) est créée à la main depuis le contrat. A la validation, Odoo
considère la période suivante comme facturée et reporte la prochaine facture
du 20/11 au 20/12 : la facture de novembre n'est jamais émise.

Le wizard de prorata mémorise la prochaine date de facturation du contrat au
moment où il est appliqué. Après validation de la facture, si Odoo a repoussé
cette date alors qu'elle était encore à venir, on la remet à sa valeur.
Une facture d'entrée émise par le cron le jour même de l'échéance (cas
Savigny, 20/07) n'est pas concernée : la date mémorisée n'est pas postérieure
à la date de facture, et l'avancement normal d'Odoo est conservé.
"""
from odoo import _, fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    x_prorata_next_invoice_date = fields.Date(
        "Prochaine facture du contrat (avant prorata)",
        copy=False, readonly=True,
        help="Mémorisée par le wizard de prorata pour rétablir l'échéance du "
             "contrat si la validation de la facture d'entrée la repousse.")

    def _lolirine_prorata_subscriptions(self):
        self.ensure_one()
        orders = self.env['sale.order']
        lines = self.invoice_line_ids
        if 'sale_line_ids' in lines._fields:
            orders = lines.sale_line_ids.order_id
        if not orders and self.invoice_origin:
            orders = self.env['sale.order'].search(
                [('name', '=', self.invoice_origin)], limit=1)
        if 'is_subscription' in orders._fields:
            orders = orders.filtered('is_subscription')
        return orders

    def _post(self, soft=True):
        saved = {m.id: m.x_prorata_next_invoice_date
                 for m in self if m.x_prorata_next_invoice_date}
        posted = super()._post(soft)
        for move in posted.filtered(lambda m: m.id in saved):
            prev = saved[move.id]
            if prev <= (move.invoice_date or fields.Date.context_today(move)):
                continue
            for sub in move._lolirine_prorata_subscriptions():
                if 'next_invoice_date' not in sub._fields:
                    continue
                if sub.next_invoice_date and sub.next_invoice_date > prev:
                    old = sub.next_invoice_date
                    sub.next_invoice_date = prev
                    sub.message_post(body=_(
                        "Facture d'entrée %(inv)s au prorata : prochaine facture "
                        "remise au %(prev)s (Odoo l'avait reportée au %(old)s, ce qui "
                        "aurait sauté la facture du mois suivant).") % {
                            'inv': move.name,
                            'prev': prev.strftime('%d/%m/%Y'),
                            'old': old.strftime('%d/%m/%Y'),
                        })
        return posted

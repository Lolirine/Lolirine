# -*- coding: utf-8 -*-
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    historique_facture_count = fields.Integer('Anciennes factures', compute='_compute_historique_count')
    historique_contrat_count = fields.Integer('Anciens contrats', compute='_compute_historique_count')

    def _compute_historique_count(self):
        Fac = self.env['lolirine.historique.facture']
        Ctr = self.env['lolirine.historique.contrat']
        for p in self:
            dom = [('partner_id', 'child_of', p.commercial_partner_id.id)] if p.id else [('id', '=', 0)]
            p.historique_facture_count = Fac.search_count(dom)
            p.historique_contrat_count = Ctr.search_count(dom)

    def action_voir_historique(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Historique lolirine.be — %s' % self.display_name,
            'res_model': 'lolirine.historique.facture',
            'view_mode': 'list,form',
            'domain': [('partner_id', 'child_of', self.commercial_partner_id.id)],
            'context': {'search_default_groupby_annee': 1, 'create': False},
        }

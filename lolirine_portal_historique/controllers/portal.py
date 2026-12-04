# -*- coding: utf-8 -*-
from collections import OrderedDict

from odoo import http
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal

SITE_POOL_STORE = 6


class HistoriquePortal(CustomerPortal):

    def _hist_domaine(self):
        partner = request.env.user.partner_id
        return [('partner_id', 'child_of', [partner.commercial_partner_id.id])]

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'historique_count' in counters:
            Fac = request.env['lolirine.historique.facture']
            values['historique_count'] = Fac.search_count(self._hist_domaine()) if Fac.has_access('read') else 0
        return values

    @http.route(['/my/historique'], type='http', auth='user', website=True)
    def portal_my_historique(self, **kw):
        dom = self._hist_domaine()
        contrats = request.env['lolirine.historique.contrat'].search(dom)
        factures = request.env['lolirine.historique.facture'].search(dom)
        par_annee = OrderedDict()
        for f in factures:
            par_annee.setdefault(f.annee or '—', []).append(f)
        values = self._prepare_portal_layout_values()
        values.update({
            'contrats': contrats, 'factures': factures, 'par_annee': par_annee,
            'total_tvac': sum(factures.mapped('montant_tvac')),
            'page_name': 'historique', 'default_url': '/my/historique',
        })
        return request.render('lolirine_portal_historique.portal_my_historique', values)

    @http.route(['/my/historique/facture/<int:facture_id>/pdf'], type='http', auth='user', website=True)
    def portal_my_historique_pdf(self, facture_id, download=False, **kw):
        facture = request.env['lolirine.historique.facture'].search(
            self._hist_domaine() + [('id', '=', facture_id)], limit=1)
        if not facture:
            return request.redirect('/my/historique')
        return self._show_report(model=facture, report_type='pdf',
                                 report_ref='lolirine_portal_historique.action_report_hist_facture',
                                 download=bool(download))

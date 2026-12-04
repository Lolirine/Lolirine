# -*- coding: utf-8 -*-
from odoo import api, fields, models

STATUTS_CONTRAT = [('actif', 'En cours'), ('cloture', 'Clôturé'), ('archive', 'Archivé')]


class HistoriqueContrat(models.Model):
    _name = 'lolirine.historique.contrat'
    _description = "Ancien contrat (www.lolirine.be)"
    _order = 'date_debut desc, id desc'
    _rec_name = 'numero'

    partner_id = fields.Many2one('res.partner', string='Client', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one('res.company', string='Société', default=lambda self: self.env.company)
    numero = fields.Char('Numéro', required=True)
    date_debut = fields.Date('Début')
    date_cloture = fields.Date('Fin')
    statut = fields.Selection(STATUTS_CONTRAT, string='Statut')
    boxes = fields.Char('Box(es)')
    loyer_mensuel = fields.Float('Loyer mensuel TVAC', digits=(12, 2))
    facture_ids = fields.One2many('lolirine.historique.facture', 'contrat_id', string='Factures')
    source_id = fields.Integer('ID lolirine.be', index=True, readonly=True)


class HistoriqueFacture(models.Model):
    _name = 'lolirine.historique.facture'
    _description = "Ancienne facture (www.lolirine.be)"
    _order = 'date_facture desc, numero desc'
    _rec_name = 'numero'

    partner_id = fields.Many2one('res.partner', string='Client', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one('res.company', string='Société', default=lambda self: self.env.company)
    contrat_id = fields.Many2one('lolirine.historique.contrat', string='Contrat', ondelete='set null')
    numero = fields.Char('Numéro', required=True)
    date_facture = fields.Date('Date')
    date_paiement = fields.Date('Payée le')
    ligne_ids = fields.One2many('lolirine.historique.facture.ligne', 'facture_id', string='Lignes')
    montant_tvac = fields.Float('Montant TVAC', digits=(12, 2), compute='_compute_montants', store=True)
    montant_htva = fields.Float('Montant HTVA', digits=(12, 2), compute='_compute_montants', store=True)
    annee = fields.Char('Année', compute='_compute_annee', store=True)
    source_id = fields.Integer('ID lolirine.be', index=True, readonly=True)

    @api.depends('ligne_ids.total_tvac', 'ligne_ids.total_htva')
    def _compute_montants(self):
        for f in self:
            f.montant_tvac = sum(f.ligne_ids.mapped('total_tvac'))
            f.montant_htva = sum(f.ligne_ids.mapped('total_htva'))

    @api.depends('date_facture')
    def _compute_annee(self):
        for f in self:
            f.annee = str(f.date_facture.year) if f.date_facture else ''

    def _taux_tva(self):
        """[(taux, base HTVA, TVA)] pour le récapitulatif du PDF."""
        par_taux = {}
        for l in self.ligne_ids:
            base, tva = par_taux.get(l.taux_tva, (0.0, 0.0))
            par_taux[l.taux_tva] = (base + l.total_htva, tva + l.total_tvac - l.total_htva)
        return sorted((t, b, v) for t, (b, v) in par_taux.items())

    def get_portal_pdf_url(self):
        self.ensure_one()
        return '/my/historique/facture/%s/pdf' % self.id


class HistoriqueFactureLigne(models.Model):
    _name = 'lolirine.historique.facture.ligne'
    _description = "Ligne d'ancienne facture (www.lolirine.be)"
    _order = 'id'

    facture_id = fields.Many2one('lolirine.historique.facture', required=True, index=True, ondelete='cascade')
    intitule = fields.Char('Libellé')
    quantite = fields.Float('Quantité', default=1)
    prix_unitaire_tvac = fields.Float('Prix unitaire TVAC', digits=(12, 2))
    taux_tva = fields.Float('TVA %', digits=(5, 2), default=21.0)
    total_tvac = fields.Float('Total TVAC', digits=(12, 2), compute='_compute_totaux', store=True)
    total_htva = fields.Float('Total HTVA', digits=(12, 2), compute='_compute_totaux', store=True)

    @api.depends('quantite', 'prix_unitaire_tvac', 'taux_tva')
    def _compute_totaux(self):
        for l in self:
            l.total_tvac = round(l.quantite * l.prix_unitaire_tvac, 2)
            l.total_htva = round(l.total_tvac / (1 + (l.taux_tva or 0.0) / 100.0), 2)

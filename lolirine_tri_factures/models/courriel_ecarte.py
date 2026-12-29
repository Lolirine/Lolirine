import base64
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import tri

JOURS_CONSERVATION = 90


class CourrielEcarte(models.Model):
    _name = 'lolirine.courriel.ecarte'
    _description = "Courriel écarté des factures fournisseurs"
    _order = 'date desc, id desc'

    name = fields.Char("Objet", required=True)
    email_from = fields.Char("Expéditeur")
    date = fields.Datetime("Reçu le", default=fields.Datetime.now)
    raison = fields.Char("Raison")
    journal_id = fields.Many2one('account.journal', "Journal visé", ondelete='set null')
    message_id = fields.Char("Identifiant du message", index=True)
    attachment_ids = fields.Many2many('ir.attachment', string="Pièces jointes")
    move_ids = fields.Many2many('account.move', string="Factures créées")
    est_facture = fields.Boolean("Repris en facture", readonly=True)

    @api.model
    def _enregistrer(self, message_dict, valeurs, raison, pieces):
        """Garde une trace des courriels qui ont une pièce jointe ; les autres restent dans la boîte mail."""
        utiles = [(nom, contenu) for nom, contenu, integree in pieces if not integree and contenu]
        identifiant = message_dict.get('message_id')
        if not utiles or (identifiant and self.search_count([('message_id', '=', identifiant)], limit=1)):
            return self.browse()
        ecarte = self.create({
            'name': message_dict.get('subject') or _("(sans objet)"),
            'email_from': message_dict.get('email_from') or message_dict.get('from'),
            'date': message_dict.get('date') or fields.Datetime.now(),
            'raison': raison,
            'journal_id': valeurs.get('journal_id'),
            'message_id': identifiant,
        })
        ecarte.attachment_ids = self.env['ir.attachment'].create([{
            'name': nom or 'piece-jointe',
            'datas': base64.b64encode(tri.en_octets(contenu)),
            'res_model': self._name,
            'res_id': ecarte.id,
        } for nom, contenu in utiles])
        return ecarte

    def action_creer_facture(self):
        """Le tri s'est trompé : créer la facture à partir des pièces jointes."""
        self.ensure_one()
        if self.est_facture:
            raise UserError(_("Une facture a déjà été créée à partir de ce courriel."))
        if not self.attachment_ids:
            raise UserError(_("Ce courriel n'a pas de pièce jointe."))
        journal = self.journal_id or self.env['account.journal'].search([('type', '=', 'purchase')], limit=1)
        copies = self.attachment_ids.copy({'res_model': False, 'res_id': 0})
        factures = journal.with_context(default_move_type='in_invoice')._create_document_from_attachment(copies.ids)
        self.write({'est_facture': True, 'move_ids': [(6, 0, factures.ids)]})
        action = {
            'type': 'ir.actions.act_window', 'name': _("Facture créée"), 'res_model': 'account.move',
            'view_mode': 'list,form', 'domain': [('id', 'in', factures.ids)],
        }
        if len(factures) == 1:
            action.update(view_mode='form', res_id=factures.id)
        return action

    @api.autovacuum
    def _gc_courriels_ecartes(self):
        limite = fields.Datetime.now() - timedelta(days=JOURS_CONSERVATION)
        anciens = self.search([('create_date', '<', limite)], limit=500)
        anciens.attachment_ids.filtered(lambda a: a.res_model == self._name).unlink()
        anciens.unlink()

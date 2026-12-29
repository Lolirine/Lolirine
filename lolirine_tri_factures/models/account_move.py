import logging

from odoo import api, models
from odoo.tools import email_normalize

from . import tri

_logger = logging.getLogger(__name__)

DOMAINES_PUBLICS = {
    'gmail.com', 'hotmail.com', 'hotmail.be', 'outlook.com', 'outlook.be', 'live.be', 'live.com', 'yahoo.com',
    'yahoo.fr', 'icloud.com', 'me.com', 'skynet.be', 'proximus.be', 'telenet.be', 'voo.be', 'msn.com',
}


class AccountMove(models.Model):
    _inherit = 'account.move'

    @api.model
    def _routing_check_route(self, message, message_dict, route, raise_exception=True):
        """Un courriel sans facture ne crée plus de facture fournisseur."""
        model, thread_id, valeurs = route[0], route[1], route[2] or {}
        if model == 'account.move' and not thread_id and valeurs.get('move_type') in ('in_invoice', 'in_receipt'):
            try:
                with self.env.cr.savepoint():
                    if self._lolirine_ecarter_courriel(message_dict, valeurs):
                        return ()
            except Exception:  # noqa: BLE001 - dans le doute, on laisse Odoo créer la facture
                _logger.exception("Tri des courriels de factures : examen impossible, courriel accepté")
        return super()._routing_check_route(message, message_dict, route, raise_exception=raise_exception)

    @api.model
    def _lolirine_fournisseur_connu(self, email):
        """Vrai si cette adresse, ou ce domaine d'entreprise, a déjà une facture validée."""
        if not email:
            return False
        base = [('move_type', 'in', ('in_invoice', 'in_refund', 'in_receipt')), ('state', '=', 'posted')]
        domaine = email.rpartition('@')[2]
        cle = email if domaine in DOMAINES_PUBLICS else '@' + domaine
        moves = self.sudo()
        return any(moves.search_count(base + [(champ, 'ilike', cle)], limit=1)
                   for champ in ('invoice_source_email', 'partner_id.email'))

    @api.model
    def _lolirine_ecarter_courriel(self, message_dict, valeurs):
        """Met le courriel de côté s'il ne contient pas de facture. Retourne True s'il est écarté."""
        email = email_normalize(message_dict.get('email_from') or message_dict.get('from') or '') or ''
        internes = self.env['res.users'].sudo().search([('share', '=', False)]).mapped('email_normalized')
        supplement = self.env['ir.config_parameter'].sudo().get_param('lolirine_tri_factures.adresses_internes', '')
        internes = {e for e in internes if e} | {a.strip().lower() for a in supplement.split(',') if a.strip()}
        pieces = []
        for piece in message_dict.get('attachments') or []:
            info = piece[2] if len(piece) > 2 and piece[2] else {}
            pieces.append((piece[0], piece[1], bool(info.get('cid'))))
        facture, raison = tri.examiner(
            message_dict.get('subject'), pieces,
            expediteur_interne=email in internes,
            fournisseur_connu=self._lolirine_fournisseur_connu(email))
        _logger.info("Tri des courriels de factures : %s | %s | %s | %s",
                     'accepté' if facture else 'écarté', email, message_dict.get('subject'), raison)
        if facture:
            return False
        self.env['lolirine.courriel.ecarte'].sudo()._enregistrer(message_dict, valeurs, raison, pieces)
        return True

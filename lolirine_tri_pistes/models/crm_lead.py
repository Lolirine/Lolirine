import logging

from odoo import api, fields, models
from odoo.tools import email_normalize, html2plaintext

from . import tri

_logger = logging.getLogger(__name__)

CLE = '_lolirine_tri'
ETIQUETTE = 'Questions et sollicitations'


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    lolirine_ecartee = fields.Boolean("Écartée par le tri", readonly=True, copy=False, index='btree_not_null')
    lolirine_raison_tri = fields.Char("Raison du tri", readonly=True, copy=False)

    @api.model
    def _routing_check_route(self, message, message_dict, route, raise_exception=True):
        """Seul endroit où les en-têtes du courriel sont disponibles : la décision passe à message_new."""
        route = super()._routing_check_route(message, message_dict, route, raise_exception=raise_exception)
        if not route or route[0] != 'crm.lead' or route[1]:
            return route
        try:
            with self.env.cr.savepoint():
                decision, raison = self._lolirine_trier(message, message_dict)
        except Exception:  # noqa: BLE001 - dans le doute, la piste est gardée
            _logger.exception("Tri des pistes : examen impossible, piste gardée")
            return route
        _logger.info("Tri des pistes : %s | %s | %s | %s",
                     decision, message_dict.get('email_from'), message_dict.get('subject'), raison)
        if decision == 'garder':
            return route
        return (route[0], route[1], dict(route[2] or {}, **{CLE: (decision, raison)}), *route[3:])

    @api.model
    def _lolirine_trier(self, message, message_dict):
        email = email_normalize(message_dict.get('email_from') or message_dict.get('from') or '') or ''
        liste = self.env['ir.config_parameter'].sudo().get_param('lolirine_tri_pistes.expediteurs', '')
        return tri.examiner(
            email, message_dict.get('subject'), html2plaintext(message_dict.get('body') or ''),
            {k.lower(): str(v) for k, v in message.items()},
            connu=self._lolirine_expediteur_connu(email),
            ecartes={e.strip().lower() for e in liste.replace('\n', ',').split(',') if e.strip()})

    @api.model
    def _lolirine_expediteur_connu(self, email):
        """Une demande, une opportunité, un devis, un achat ou une facture existe déjà pour cette adresse."""
        if not email:
            return False
        Lead = self.sudo().with_context(active_test=False)
        if Lead.search_count([('email_normalized', '=', email), ('type', '=', 'opportunity')], limit=1):
            return True
        partenaires = self.env['res.partner'].sudo().with_context(active_test=False).search(
            [('email_normalized', '=', email)])
        if not partenaires:
            return False
        if partenaires.user_ids:
            return True
        tous = (partenaires | partenaires.commercial_partner_id).ids
        return any(
            nom in self.env and self.env[nom].sudo().search_count([('partner_id', 'in', tous)], limit=1)
            for nom in ('sale.order', 'purchase.order', 'account.move'))

    @api.model
    def message_new(self, msg_dict, custom_values=None):
        valeurs = dict(custom_values or {})
        decision, raison = valeurs.pop(CLE, (None, None))
        if not decision:
            return super().message_new(msg_dict, custom_values=valeurs)
        etiquette = self.env['crm.tag'].sudo().search([('name', '=', ETIQUETTE)], limit=1)
        if etiquette:
            valeurs['tag_ids'] = [(4, etiquette.id)]
        valeurs['lolirine_raison_tri'] = raison
        if decision == 'signaler':
            return super().message_new(msg_dict, custom_values=valeurs)
        valeurs.update(active=False, lolirine_ecartee=True)
        piste = super(CrmLead, self.with_context(
            lolirine_piste_ecartee=True, mail_auto_subscribe_no_notify=True, mail_activity_automation_skip=True,
        )).message_new(msg_dict, custom_values=valeurs)
        piste.sudo().message_unsubscribe(piste.sudo().message_partner_ids.ids)
        return piste

    def action_lolirine_remettre(self):
        """Le tri s'est trompé : la piste revient dans la liste, sans étiquette publicitaire."""
        etiquettes = self.env['crm.tag'].search([('name', '=', ETIQUETTE)])
        self.write({'active': True, 'lolirine_ecartee': False, 'tag_ids': [(3, t.id) for t in etiquettes]})
        return True

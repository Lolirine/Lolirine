# -*- coding: utf-8 -*-
"""Liste d'attente du garde-meuble : un visiteur s'inscrit pour une taille de box (ou un box précis)
et reçoit un e-mail automatique dès qu'un box correspondant se libère."""
import logging
import re

from markupsafe import Markup, escape

from odoo import api, fields, models, _

_logger = logging.getLogger(__name__)

TAILLES = [
    ('box_small', 'Petit box (10 à 12,5 m³)'),
    ('box_medium', 'Box moyen (15 à 18,5 m³)'),
    ('box_large', 'Grand box (20 à 25 m³)'),
    ('box_xlarge', 'Très grand box (30 m³)'),
    ('any', 'Peu importe la taille'),
]
STATUTS_LIBRES = ('disponible', 'bientot_dispo')


def taille_du_volume(volume):
    """Catégorie de taille d'un box d'après son volume en m³."""
    if not volume:
        return False
    if volume <= 12.5:
        return 'box_small'
    if volume <= 18.5:
        return 'box_medium'
    if volume <= 25:
        return 'box_large'
    return 'box_xlarge'


class StorageWaitlist(models.Model):
    _name = 'storage.waitlist'
    _description = "Liste d'attente garde-meuble"
    _inherit = ['mail.thread']
    _order = 'create_date asc'

    name = fields.Char(string='Nom', required=True, tracking=True)
    email = fields.Char(string='E-mail', required=True, tracking=True)
    phone = fields.Char(string='Téléphone')
    size_category = fields.Selection(TAILLES, string='Taille souhaitée', required=True, default='any', tracking=True)
    box_id = fields.Many2one('storage.box', string='Box précis', help="Laisser vide : tout box de la taille demandée.")
    message = fields.Text(string='Message')
    state = fields.Selection([
        ('waiting', 'En attente'),
        ('notified', 'Prévenu'),
        ('done', 'Box loué'),
        ('cancelled', 'Annulé'),
    ], string='État', default='waiting', required=True, tracking=True)
    notified_date = fields.Datetime(string='Prévenu le', readonly=True)
    notified_box_id = fields.Many2one('storage.box', string='Box proposé', readonly=True)
    lead_ref = fields.Integer(string='Piste CRM (id)', readonly=True)

    # ------------------------------------------------------------------
    def _correspond(self, box):
        self.ensure_one()
        if self.box_id:
            return self.box_id == box
        return self.size_category in ('any', taille_du_volume(box.volume))

    def _expediteur(self):
        ICP = self.env['ir.config_parameter'].sudo()
        return (ICP.get_param('lolirine_notify.email_garde_meuble_from')
                or self.env.company.email_formatted or ICP.get_param('mail.default.from'))

    def _repondre_a(self):
        ICP = self.env['ir.config_parameter'].sudo()
        return ICP.get_param('lolirine_notify.email_garde_meuble') or self.env.company.email

    def _prevenir(self, box):
        """E-mail au client : un box qui lui convient se libère."""
        self.ensure_one()
        base = (self.env['website'].sudo().browse(1).get_base_url() or '').rstrip('/')
        prix = ('%.0f €' % box.price_monthly) if box.price_monthly else ''
        quand = _("libre dès maintenant") if box.status == 'disponible' else (
            _("libre à partir du %s") % box.date_available.strftime('%d/%m/%Y') if box.date_available
            else _("bientôt libre"))
        corps = Markup(
            '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#222;max-width:640px;">'
            '<h2 style="color:#C91E18;margin:0 0 12px;">Un box se libère pour vous</h2>'
            '<p>Bonjour %s,</p>'
            '<p>Vous êtes inscrit(e) sur notre liste d\'attente. Bonne nouvelle : le box <strong>%s</strong> '
            '(%s m³%s) est <strong>%s</strong>.</p>'
            '<p>Les box partent vite : réservez-le dès maintenant ou demandez votre devis en ligne.</p>'
            '<p style="margin:18px 0;">'
            '<a href="%s/contact-garde-meubles?type=reservation&amp;box=%s" '
            'style="background:#C91E18;color:#fff;padding:10px 18px;border-radius:6px;text-decoration:none;">'
            'Réserver ce box</a> &#160; '
            '<a href="%s/contact-garde-meubles?type=devis&amp;box=%s" style="color:#C91E18;">Demander un devis</a></p>'
            '<p>À bientôt,<br/>Lolirine Garde-meubles<br/>Rue de la Drève Boninas 2, 5021 Boninne<br/>'
            '0497/44.41.46 – 0498/52.11.31</p>'
            '<p style="color:#888;font-size:12px;">Vous ne souhaitez plus être prévenu(e) ? Répondez simplement à cet e-mail.</p>'
            '</div>'
        ) % (escape(self.name), box.name, ('%g' % box.volume).replace('.', ','),
             (', %s TVAC par mois' % prix) if prix else '', quand, base, box.name, base, box.name)
        self.env['mail.mail'].sudo().create({
            'subject': 'Lolirine Garde-meubles — le box %s se libère' % box.name,
            'body_html': corps,
            'email_to': self.email,
            'email_from': self._expediteur(),
            'reply_to': self._repondre_a(),
            'auto_delete': False,
            'model': self._name,
            'res_id': self.id,
        }).send()
        self.write({'state': 'notified', 'notified_date': fields.Datetime.now(), 'notified_box_id': box.id})
        self.message_post(body=_("Prévenu(e) par e-mail : le box %s se libère.") % box.name)

    @api.model
    def _box_libere(self, boxes):
        """Appelé quand des box passent à « Disponible » ou « Bientôt disponible »."""
        attente = self.sudo().search([('state', '=', 'waiting')])
        for box in boxes:
            for inscrit in attente.filtered(lambda w: w.state == 'waiting' and w._correspond(box)):
                try:
                    inscrit._prevenir(box)
                except Exception as e:  # noqa: BLE001
                    _logger.error("Liste d'attente : e-mail non envoyé à %s : %s", inscrit.id, e)


class StorageBox(models.Model):
    _inherit = 'storage.box'

    def write(self, vals):
        avant = {b.id: b.status for b in self} if 'status' in vals else {}
        res = super().write(vals)
        if avant:
            liberes = self.filtered(lambda b: b.status in STATUTS_LIBRES and avant.get(b.id) not in STATUTS_LIBRES)
            if liberes:
                self.env['storage.waitlist']._box_libere(liberes)
        return res

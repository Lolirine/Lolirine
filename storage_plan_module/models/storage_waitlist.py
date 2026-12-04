# -*- coding: utf-8 -*-
"""Liste d'attente du garde-meuble : un visiteur s'inscrit pour une taille de box (ou un box précis),
indique à partir de quand il veut louer, et reçoit un e-mail automatique dès qu'un box correspondant
se libère pour cette date. Côté gestion, chaque inscription a sa piste CRM : quand un box se libère,
les pistes des inscrits qui correspondent reçoivent une note et une activité « à rappeler »."""
import logging
import re
from datetime import timedelta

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
DUREES = [
    ('1_3', '1 à 3 mois'),
    ('3_6', '3 à 6 mois'),
    ('6_12', '6 mois à 1 an'),
    ('plus12', "Plus d'un an"),
    ('indet', 'Je ne sais pas encore'),
]
# un inscrit est prévenu quand sa date souhaitée tombe dans les N jours (ou est déjà passée)
FENETRE_JOURS = 30
TAG_BOX_LIBERE = "GM · Box libéré"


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
    lead_id = fields.Many2one('crm.lead', string='Piste CRM', readonly=True, ondelete='set null')
    date_souhaitee = fields.Date(string='Location souhaitée à partir du', tracking=True,
                                 help="Vide : dès que possible.")
    duree_souhaitee = fields.Selection(DUREES, string='Durée envisagée', tracking=True)
    a_prevenir = fields.Boolean(string='Dans la fenêtre', compute='_compute_a_prevenir',
                                help="La date souhaitée est dans les %s jours (ou passée) : "
                                     "l'inscrit est prévenu dès qu'un box se libère." % FENETRE_JOURS)

    @api.depends('date_souhaitee')
    def _compute_a_prevenir(self):
        limite = fields.Date.context_today(self) + timedelta(days=FENETRE_JOURS)
        for w in self:
            w.a_prevenir = not w.date_souhaitee or w.date_souhaitee <= limite

    def _date_lisible(self):
        self.ensure_one()
        return self.date_souhaitee.strftime('%d/%m/%Y') if self.date_souhaitee else 'dès que possible'

    # ------------------------------------------------------------------
    def _correspond(self, box):
        self.ensure_one()
        if self.box_id:
            return self.box_id == box
        return self.size_category in ('any', taille_du_volume(box.volume))

    def _lead(self):
        self.ensure_one()
        if self.lead_id:
            return self.lead_id.sudo()
        if self.lead_ref and 'crm.lead' in self.env:
            return self.env['crm.lead'].sudo().browse(self.lead_ref).exists()
        return self.env['crm.lead'].sudo()

    def _signaler_crm(self, box, prevenu):
        """Note sur la piste CRM de l'inscrit (+ activité « à rappeler » s'il a été prévenu)."""
        self.ensure_one()
        lead = self._lead()
        if not lead:
            return
        if box.status == 'disponible':
            quand = "libre"
        elif box.date_available:
            quand = "libre le %s" % box.date_available.strftime('%d/%m/%Y')
        else:
            quand = "bientôt libre"
        texte = "Box %s (%s m³) %s — correspond à l'inscription en liste d'attente (souhait : %s%s). %s" % (
            box.name, ('%g' % (box.volume or 0)).replace('.', ','), quand, self._date_lisible(),
            (', %s' % dict(DUREES)[self.duree_souhaitee]) if self.duree_souhaitee else '',
            "Le client a été prévenu par e-mail." if prevenu else
            "Client pas encore prévenu : sa date souhaitée est à plus de %s jours." % FENETRE_JOURS)
        lead.message_post(body=texte, subtype_xmlid='mail.mt_note')
        Tag = self.env['crm.tag'].sudo()
        tag = Tag.search([('name', '=', TAG_BOX_LIBERE)], limit=1) or Tag.create({'name': TAG_BOX_LIBERE})
        lead.write({'tag_ids': [(4, tag.id)], 'waitlist_box_libere_id': box.id})
        if prevenu:
            lead.activity_schedule(
                'mail.mail_activity_data_call', date_deadline=fields.Date.context_today(self),
                summary="Liste d'attente : box %s libéré, rappeler %s" % (box.name, self.name),
                note=texte, user_id=(lead.user_id or self.env.user).id)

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
            '<p>Vous êtes inscrit(e) sur notre liste d\'attente pour une location %s. Bonne nouvelle : '
            'le box <strong>%s</strong> (%s m³%s) est <strong>%s</strong>.</p>'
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
        ) % (escape(self.name),
             ('à partir du %s' % self.date_souhaitee.strftime('%d/%m/%Y')) if self.date_souhaitee else 'dès que possible',
             box.name, ('%g' % box.volume).replace('.', ','),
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
    def _inscrits_actifs(self):
        """Inscriptions encore en cours : en attente, ou déjà prévenues sans avoir loué."""
        return self.sudo().search([('state', 'in', ('waiting', 'notified'))])

    @api.model
    def _box_libere(self, boxes):
        """Appelé quand des box passent à « Disponible » ou « Bientôt disponible ».

        - inscrits dont la date souhaitée est proche (ou sans date) : e-mail + note et activité sur la piste CRM ;
        - inscrits dont la date est plus lointaine : note sur la piste CRM seulement ; ils seront prévenus
          par la tâche quotidienne quand leur date approchera, si un box est encore libre.
        """
        actifs = self._inscrits_actifs()
        for box in boxes:
            for inscrit in actifs.filtered(lambda w: w._correspond(box) and w.notified_box_id != box):
                prevenu = False
                try:
                    if inscrit.a_prevenir:
                        inscrit._prevenir(box)
                        prevenu = True
                    inscrit._signaler_crm(box, prevenu)
                except Exception as e:  # noqa: BLE001
                    _logger.error("Liste d'attente : inscrit %s non traité pour le box %s : %s", inscrit.id, box.name, e)

    @api.model
    def _cron_dates_proches(self):
        """Chaque jour : les inscrits encore en attente dont la date approche sont prévenus
        s'il y a un box libre qui leur convient."""
        libres = self.env['storage.box'].sudo().search([('status', 'in', STATUTS_LIBRES)])
        if not libres:
            return
        for inscrit in self.sudo().search([('state', '=', 'waiting')]).filtered('a_prevenir'):
            box = libres.filtered(inscrit._correspond)[:1]
            if box:
                try:
                    inscrit._prevenir(box)
                    inscrit._signaler_crm(box, True)
                except Exception as e:  # noqa: BLE001
                    _logger.error("Liste d'attente : inscrit %s non prévenu : %s", inscrit.id, e)

    def action_voir_piste(self):
        self.ensure_one()
        lead = self._lead()
        if not lead:
            return False
        return {'type': 'ir.actions.act_window', 'res_model': 'crm.lead', 'res_id': lead.id, 'view_mode': 'form'}


class StorageBox(models.Model):
    _inherit = 'storage.box'

    waitlist_count = fields.Integer(string="Inscrits en liste d'attente", compute='_compute_waitlist_count')

    def _inscrits_correspondants(self):
        self.ensure_one()
        return self.env['storage.waitlist']._inscrits_actifs().filtered(lambda w: w._correspond(self))

    def _compute_waitlist_count(self):
        for box in self:
            box.waitlist_count = len(box._inscrits_correspondants()) if isinstance(box.id, int) else 0

    def action_voir_liste_attente(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': "Liste d'attente — box %s" % self.name,
            'res_model': 'storage.waitlist',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self._inscrits_correspondants().ids)],
        }

    def write(self, vals):
        avant = {b.id: b.status for b in self} if 'status' in vals else {}
        res = super().write(vals)
        if avant:
            liberes = self.filtered(lambda b: b.status in STATUTS_LIBRES and avant.get(b.id) not in STATUTS_LIBRES)
            if liberes:
                self.env['storage.waitlist']._box_libere(liberes)
        return res


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    waitlist_ids = fields.One2many('storage.waitlist', 'lead_id', string="Inscriptions liste d'attente")
    waitlist_date_souhaitee = fields.Date(string='Location souhaitée le', compute='_compute_waitlist_infos', store=True)
    waitlist_taille = fields.Selection(TAILLES, string='Taille souhaitée', compute='_compute_waitlist_infos', store=True)
    waitlist_duree = fields.Selection(DUREES, string='Durée envisagée', compute='_compute_waitlist_infos', store=True)
    waitlist_etat = fields.Selection([
        ('waiting', 'En attente'), ('notified', 'Prévenu'), ('done', 'Box loué'), ('cancelled', 'Annulé'),
    ], string="État liste d'attente", compute='_compute_waitlist_infos', store=True)
    waitlist_box_libere_id = fields.Many2one('storage.box', string='Dernier box libéré correspondant', readonly=True)

    @api.depends('waitlist_ids.date_souhaitee', 'waitlist_ids.size_category', 'waitlist_ids.duree_souhaitee',
                 'waitlist_ids.state')
    def _compute_waitlist_infos(self):
        for lead in self:
            w = lead.waitlist_ids[:1]
            lead.waitlist_date_souhaitee = w.date_souhaitee
            lead.waitlist_taille = w.size_category
            lead.waitlist_duree = w.duree_souhaitee
            lead.waitlist_etat = w.state

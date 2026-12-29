import logging

from markupsafe import Markup, escape

from odoo import models, api, _

_logger = logging.getLogger(__name__)

# E-mail direct au gérant pour chaque nouvelle demande garde-meuble.
# Paramètres système (facultatifs) :
#   lolirine_notify.email_garde_meuble         destinataire(s), séparés par des virgules
#   lolirine_notify.email_garde_meuble_from    expéditeur affiché
EMAIL_GM_DEFAUT = 'gardemeublelolirine@gmail.com'
EXPEDITEUR_GM_DEFAUT = 'Lolirine Garde-meubles <gardemeublelolirine@gmail.com>'

# Champs ajoutés par lolirine_contact_form (présents seulement si ce module est installé)
CHAMPS_GARDE_MEUBLE = [
    ('request_type', "Type de demande"),
    ('quote_box_ids', "Box demandés en devis"),
    ('birth_date', "Date de naissance"),
    ('birth_place', "Lieu de naissance"),
    ('storage_type', "Taille souhaitée"),
    ('storage_duration', "Durée estimée"),
    ('desired_start_date', "Date d'entrée souhaitée"),
    ('storage_content', "Biens à stocker"),
    ('special_requests', "Demandes particulières"),
    ('how_did_you_hear', "Nous a connus par"),
]


class CrmLead(models.Model):
    _name = 'crm.lead'
    _inherit = ['crm.lead', 'lolirine.notify.mixin']

    @api.model
    def message_new(self, msg_dict, custom_values=None):
        """Piste créée par un e-mail reçu (info@ Pool Store, alias garde-meuble) : notifier."""
        return super(CrmLead, self.with_context(lolirine_notify_lead=True)).message_new(
            msg_dict, custom_values=custom_values)

    def _lolirine_prefixe_activite(self):
        """« 🏊 Pool Store » / « 📦 Garde-meuble » selon l'équipe de la piste."""
        nom = self.team_id.name or ''
        if 'pool' in nom.lower():
            return "🏊 Pool Store"
        if nom:
            return "📦 %s" % nom
        return ""

    def _lolirine_est_garde_meuble(self):
        """Piste de l'équipe garde-meuble (toute équipe qui n'est pas celle du Pool Store)."""
        nom = (self.team_id.name or '').lower()
        return bool(nom) and 'pool' not in nom

    # ── e-mail direct au gérant (garde-meuble) ─────────────────────────────
    def _lolirine_valeur_lisible(self, champ):
        """Valeur d'un champ telle qu'un humain la lit (libellé de sélection, date au format belge)."""
        field = self._fields[champ]
        valeur = self[champ]
        if not valeur:
            return ''
        if field.type == 'selection':
            try:
                return dict(field._description_selection(self.env)).get(valeur, valeur)
            except Exception:  # noqa: BLE001
                return valeur
        if field.type == 'date':
            return valeur.strftime('%d/%m/%Y')
        if field.type == 'many2one':
            return valeur.display_name
        if field.type == 'many2many':
            return ', '.join(valeur.mapped('display_name'))
        return str(valeur)

    # ── message Telegram (même bot que les alertes du Pool Store) ─────────
    def _lolirine_telegram_garde_meuble(self):
        """Résumé de la demande sur Telegram. Réglages : lolirine_notify.telegram_token /
        lolirine_notify.telegram_chat_id, sinon ceux des alertes de commande du Pool Store."""
        self.ensure_one()
        import requests  # noqa: PLC0415
        ICP = self.env['ir.config_parameter'].sudo()

        def param(cle):
            return ((ICP.get_param('lolirine_notify.' + cle) or ICP.get_param('lolirine_pool_alerte_commande.' + cle)
                     or '').strip())

        token, chat = param('telegram_token'), param('telegram_chat_id')
        if not (token and chat):
            return False
        base = (self.env['website'].sudo().browse(1).get_base_url() or ICP.get_param('web.base.url') or '').rstrip('/')
        type_demande = self._lolirine_valeur_lisible('request_type') if 'request_type' in self._fields else ''
        lignes = ['📦 Garde-meuble — %s' % (type_demande or 'nouvelle demande'),
                  self.contact_name or self.partner_name or self.name]
        for valeur in (self.phone, self.email_from):
            if valeur:
                lignes.append(valeur)
        if 'quote_box_ids' in self._fields and self.quote_box_ids:
            lignes.append('Box : ' + ', '.join(self.quote_box_ids.mapped('name')))
        for champ, libelle in (('storage_type', 'Taille'), ('desired_start_date', 'Entrée souhaitée')):
            valeur = self._lolirine_valeur_lisible(champ) if champ in self._fields else ''
            if valeur and valeur not in ('Je ne sais pas encore', 'unknown'):
                lignes.append('%s : %s' % (libelle, valeur))
        if self.description:
            lignes.append('Message : ' + (Markup(self.description).striptags() or '')[:300])
        lignes.append('%s/odoo/action-crm.crm_lead_all_leads/%s' % (base, self.id))
        try:
            rep = requests.post('https://api.telegram.org/bot%s/sendMessage' % token, timeout=15,
                                json={'chat_id': chat, 'text': '\n'.join(lignes), 'disable_web_page_preview': True})
            if rep.status_code != 200:
                _logger.warning("Telegram garde-meuble : %s %s", rep.status_code, rep.text[:200])
            return rep.status_code == 200
        except Exception as e:  # noqa: BLE001
            _logger.warning("Telegram garde-meuble non envoyé : %s", e)
            return False

    def _lolirine_html_email_garde_meuble(self, lien):
        self.ensure_one()
        lignes = []

        def ligne(libelle, valeur):
            if valeur in (None, False, ''):
                return
            lignes.append(Markup(
                '<tr><td style="padding:6px 12px 6px 0;color:#555;vertical-align:top;white-space:nowrap;">'
                '%s</td><td style="padding:6px 0;"><strong>%s</strong></td></tr>'
            ) % (libelle, valeur))

        nom = self.contact_name or self.partner_name or self.partner_id.name or _("Inconnu")
        ligne(_("Nom"), nom)
        if 'is_company_contact' in self._fields and self.is_company_contact:
            ligne(_("Société"), self.partner_name or self['company_name_contact'] or '')
            if 'vat_number' in self._fields:
                ligne(_("N° de TVA"), self.vat_number)
        if self.email_from:
            ligne(_("E-mail"), Markup('<a href="mailto:%s">%s</a>') % (self.email_from, self.email_from))
        if self.phone:
            tel = ''.join(c for c in self.phone if c.isdigit() or c == '+')
            ligne(_("Téléphone"), Markup('<a href="tel:%s">%s</a>') % (tel, self.phone))
        if 'contact_street' in self._fields:
            adresse = ' '.join(x for x in (self.contact_street or '', self['contact_street_number'] or '') if x).strip()
            ville = ' '.join(x for x in (self['contact_zip'] or '', self['contact_city'] or '') if x).strip()
            ligne(_("Adresse"), ', '.join(x for x in (adresse, ville) if x))
        for champ, libelle in CHAMPS_GARDE_MEUBLE:
            if champ in self._fields:
                ligne(libelle, self._lolirine_valeur_lisible(champ))
        if 'id_card_recto' in self._fields and self['request_type'] == 'reservation':
            recu = [c for c in ('recto', 'verso') if self['id_card_' + c]]
            ligne(_("Carte d'identité"), _("reçue (recto et verso)") if len(recu) == 2
                  else (_("incomplète : %s seulement") % recu[0] if recu else _("non reçue")))
        ligne(_("Équipe"), self.team_id.name)
        ligne(_("Vendeur"), self.user_id.name)

        message = Markup('')
        if self.description and not self.description.striptags().strip() == '':
            message = Markup(
                '<p style="margin:16px 0 4px;color:#555;">Message du client :</p>'
                '<div style="padding:10px 12px;background:#f6f6f6;border-radius:6px;">%s</div>'
            ) % self.description

        return Markup(
            '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#222;max-width:640px;">'
            '<h2 style="color:#C91E18;margin:0 0 12px;">📦 Nouvelle demande garde-meuble</h2>'
            '<p style="margin:0 0 12px;">%s</p>'
            '<table style="border-collapse:collapse;">%s</table>'
            '%s'
            '<p style="margin:20px 0;">'
            '<a href="%s" style="background:#C91E18;color:#fff;padding:10px 18px;border-radius:6px;'
            'text-decoration:none;font-weight:bold;">Ouvrir la demande dans Odoo</a></p>'
            '<p style="color:#888;font-size:12px;">Répondre à cet e-mail écrit directement au client.</p>'
            '</div>'
        ) % (escape(self.name or ''), Markup('').join(lignes), message, lien)

    def _lolirine_email_garde_meuble(self):
        """Envoie un e-mail direct au gérant (Gmail) pour une nouvelle demande garde-meuble."""
        self.ensure_one()
        ICP = self.env['ir.config_parameter'].sudo()
        destinataires = ICP.get_param('lolirine_notify.email_garde_meuble') or EMAIL_GM_DEFAUT
        expediteur = ICP.get_param('lolirine_notify.email_garde_meuble_from') or EXPEDITEUR_GM_DEFAUT
        base = (ICP.get_param('web.base.url') or '').rstrip('/')
        lien = '%s/odoo/crm/%s' % (base, self.id)
        nom = self.contact_name or self.partner_name or self.partner_id.name or _("Inconnu")
        vals = {
            'subject': '📦 Nouvelle demande garde-meuble — %s' % nom,
            'body_html': self._lolirine_html_email_garde_meuble(lien),
            'email_to': destinataires,
            'email_from': expediteur,
            'auto_delete': False,
            'model': 'crm.lead',
            'res_id': self.id,
        }
        if self.email_from:
            vals['reply_to'] = self.email_from
        mail = self.env['mail.mail'].sudo().create(vals)
        mail.send()

    # ── accusé de réception au client (formulaire du site garde-meuble) ─────
    def _lolirine_accuse_reception_garde_meuble(self):
        """E-mail au client : sa demande est bien reçue, récapitulatif et prochaines étapes."""
        self.ensure_one()
        if not self.email_from:
            return
        ICP = self.env['ir.config_parameter'].sudo()
        expediteur = ICP.get_param('lolirine_notify.email_garde_meuble_from') or EXPEDITEUR_GM_DEFAUT
        repondre_a = ICP.get_param('lolirine_notify.email_garde_meuble') or EMAIL_GM_DEFAUT
        base = (self.env['website'].sudo().browse(1).get_base_url() or ICP.get_param('web.base.url') or '').rstrip('/')
        nom = self.contact_name or self.partner_name or _("Madame, Monsieur")

        resa = 'request_type' in self._fields and self['request_type'] == 'reservation'
        recap = []
        for champ, libelle in CHAMPS_GARDE_MEUBLE:
            if champ in self._fields and champ not in ('how_did_you_hear', 'request_type', 'birth_date', 'birth_place'):
                valeur = self._lolirine_valeur_lisible(champ)
                if valeur and valeur not in ('Je ne sais pas encore', 'unknown'):
                    recap.append(Markup('<li>%s : <strong>%s</strong></li>') % (libelle, valeur))
        bloc_recap = (Markup('<p style="margin:16px 0 4px;">Récapitulatif de votre demande :</p><ul>%s</ul>')
                      % Markup('').join(recap)) if recap else Markup('')

        devis = 'request_type' in self._fields and self['request_type'] == 'devis'
        if devis:
            intro = ("Merci pour votre demande de devis chez Lolirine Garde-meubles. "
                     "Nous préparons votre devis personnalisé et vous l'envoyons très rapidement "
                     "(en général le jour même, sinon le jour ouvrable suivant). Vous pourrez l'accepter "
                     "et le signer en ligne. Si le box choisi est occupé, nous vous indiquerons quand il se libère "
                     "ou vous proposerons un box équivalent.")
        elif resa:
            intro = ("Merci pour votre demande de réservation chez Lolirine Garde-meubles. "
                     "Nous revenons vers vous très rapidement (en général le jour même, sinon le jour ouvrable suivant) "
                     "pour confirmer la disponibilité du box et préparer votre contrat.")
        else:
            intro = ("Merci pour votre message à Lolirine Garde-meubles. "
                     "Nous vous répondons très rapidement (en général le jour même, sinon le jour ouvrable suivant). "
                     "Si vous souhaitez déjà réserver, vous pouvez le faire en ligne via notre formulaire de réservation.")
        corps = Markup(
            '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#222;max-width:640px;">'
            '<h2 style="color:#C91E18;margin:0 0 12px;">Votre demande est bien reçue</h2>'
            '<p>Bonjour %s,</p>'
            '<p>%s</p>'
            '%s'
            '<p style="margin:16px 0 4px;">Bon à savoir :</p>'
            '<ul>'
            '<li>Loyer mensuel TVA comprise, 15 € de frais de dossier uniques, caution de 2 mois de loyer.</li>'
            '<li>Accès à votre box 24h/24 et 7j/7 avec votre code d\'accès personnel.</li>'
            '<li>Préavis de départ : 15 jours avant la fin de la période en cours.</li>'
            '<li>Pensez à vérifier que votre assurance habitation couvre les biens entreposés.</li>'
            '</ul>'
            '<p><a href="%s/storage/plan" style="color:#C91E18;">Voir les box disponibles</a> · '
            '<a href="%s/appointment/2" style="color:#C91E18;">Prendre rendez-vous pour une visite</a></p>'
            '<p style="margin-top:20px;">À bientôt,<br/>Lolirine Garde-meubles<br/>'
            'Rue de la Drève Boninas 2, 5021 Boninne<br/>0497/44.41.46 – 0498/52.11.31<br/>'
            'Bureau : lundi-jeudi 9h-18h, vendredi 9h-17h, samedi 10h-16h</p>'
            '<p style="color:#888;font-size:12px;">Vous pouvez répondre directement à cet e-mail.</p>'
            '</div>'
        ) % (escape(nom), intro, bloc_recap, base, base)

        mail = self.env['mail.mail'].sudo().create({
            'subject': 'Lolirine Garde-meubles — votre %s est bien reçue' % (
                'demande de devis' if devis else 'demande de réservation' if resa else "demande d'informations"),
            'body_html': corps,
            'email_to': self.email_from,
            'email_from': expediteur,
            'reply_to': repondre_a,
            'auto_delete': False,
            'model': 'crm.lead',
            'res_id': self.id,
        })
        mail.send()

    @api.model_create_multi
    def create(self, vals_list):
        """Notifie pour les leads/contacts créés depuis le site web."""
        leads = super().create(vals_list)

        # Publicités et rapports automatiques mis de côté (lolirine_tri_pistes) : aucune alerte
        if self.env.context.get('lolirine_piste_ecartee'):
            return leads

        for lead in leads:
            # On ne notifie que pour les leads venant du site (source website)
            # ou s'il y a un website_id dans le contexte
            is_from_website = (
                self.env.context.get('website_id') or
                self.env.context.get('from_website') or
                (lead.source_id and 'website' in (lead.source_id.name or '').lower()) or
                ('website_id' in lead._fields and lead.website_id)
            )

            if not is_from_website and not self.env.context.get('lolirine_notify_lead'):
                continue

            garde_meuble = lead._lolirine_est_garde_meuble()

            # Garde-meuble : e-mail direct au gérant (indépendant de l'utilisateur connecté)
            if garde_meuble:
                try:
                    lead._lolirine_email_garde_meuble()
                except Exception as e:  # noqa: BLE001
                    _logger.error("E-mail garde-meuble non envoyé pour la piste %s : %s", lead.id, e)
                lead._lolirine_telegram_garde_meuble()
                if self.env.context.get('lolirine_accuse_reception'):
                    try:
                        lead._lolirine_accuse_reception_garde_meuble()
                    except Exception as e:  # noqa: BLE001
                        _logger.error("Accusé de réception non envoyé pour la piste %s : %s", lead.id, e)

            try:
                partner = lead.partner_id
                name = partner.name if partner else (lead.contact_name or lead.partner_name or _("Inconnu"))
                email = lead.email_from or (partner.email if partner else '')

                prefixe = lead._lolirine_prefixe_activite()
                # Garde-meuble : l'e-mail direct remplace l'avis « activité attribuée » d'Odoo (pas de doublon)
                notifier = self.with_context(mail_activity_quick_update=True) if garde_meuble else self
                notifier._lolirine_notify(
                    event_type='contact',
                    title=("%s — " % prefixe if prefixe else "") + _("Nouvelle demande"),
                    message=_(
                        "%(name)s (%(email)s) : « %(subject)s »",
                        name=name,
                        email=email or _("email non renseigné"),
                        subject=lead.name or _("Sans objet"),
                    ),
                    partner=lead,  # activité posée sur la piste elle-même (pastille + lien direct)
                    url=f'/odoo/crm/{lead.id}',
                    activity_summary=("%s : " % prefixe if prefixe else "") + _("Répondre au contact"),
                    activity_note=_(
                        "<p>Nouvelle demande reçue :<br/>"
                        "<strong>%(subject)s</strong><br/>"
                        "De : %(name)s (%(email)s)<br/>"
                        "Téléphone : %(phone)s</p>"
                        "<p>%(description)s</p>",
                        subject=lead.name or _("Sans objet"),
                        name=name,
                        email=email or '',
                        phone=lead.phone or ('mobile' in lead._fields and lead.mobile) or _("non renseigné"),
                        description=lead.description or '',
                    ),
                    activity_deadline_days=1,
                )
            except Exception as e:
                _logger.error("Notification CRM lead failed for lead %s: %s", lead.id, e)

        return leads

# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    # ===== Informations personnelles =====
    is_company_contact = fields.Boolean(
        string="Contact professionnel",
        default=False,
        help="Cocher si le contact représente une entreprise"
    )
    company_name_contact = fields.Char(
        string="Nom commercial",
        help="Nom commercial de l'entreprise"
    )
    legal_name = fields.Char(
        string="Dénomination sociale",
        help="Dénomination sociale complète (avec forme juridique)"
    )
    vat_number = fields.Char(
        string="Numéro de TVA",
        help="Numéro de TVA de l'entreprise"
    )
    
    # ===== Adresse complète =====
    contact_street = fields.Char(string="Rue")
    contact_street_number = fields.Char(string="Numéro")
    contact_street2 = fields.Char(string="Complément d'adresse")
    contact_zip = fields.Char(string="Code postal")
    contact_city = fields.Char(string="Ville")
    contact_country_id = fields.Many2one(
        'res.country', 
        string="Pays",
        default=lambda self: self.env.ref('base.be', raise_if_not_found=False)
    )
    
    # ===== Type de demande et identité (réservation) =====
    request_type = fields.Selection([
        ('info', "Demande d'informations"),
        ('reservation', "Réservation d'un box"),
        ('devis', "Demande de devis"),
    ], string="Type de demande")
    quote_box_ids = fields.Many2many(
        'product.template', 'crm_lead_quote_box_rel', 'lead_id', 'product_tmpl_id',
        string="Box demandés en devis",
        help="Box choisis par le client sur le site (libres ou occupés).")
    contact_title = fields.Selection([
        ('madame', 'Madame'),
        ('monsieur', 'Monsieur'),
    ], string="Civilité")
    birth_date = fields.Date(string="Date de naissance")
    birth_place = fields.Char(string="Lieu de naissance")
    id_card_recto = fields.Binary(string="Carte d'identité (recto)", attachment=True)
    id_card_recto_filename = fields.Char(string="Fichier recto")
    id_card_verso = fields.Binary(string="Carte d'identité (verso)", attachment=True)
    id_card_verso_filename = fields.Char(string="Fichier verso")

    # ===== Informations garde-meubles =====
    storage_type = fields.Selection([
        ('box_small', 'Petit box (10 à 12,5 m³)'),
        ('box_medium', 'Box moyen (15 à 18,5 m³)'),
        ('box_large', 'Grand box (20 à 25 m³)'),
        ('box_xlarge', 'Très grand box (30 m³)'),
        ('unknown', 'Je ne sais pas encore'),
    ], string="Type de box souhaité", default='unknown')
    
    storage_duration = fields.Selection([
        ('short', 'Court terme (< 3 mois)'),
        ('medium', 'Moyen terme (3-12 mois)'),
        ('long', 'Long terme (> 12 mois)'),
        ('unknown', 'Je ne sais pas encore'),
    ], string="Durée estimée", default='unknown')
    
    storage_content = fields.Text(
        string="Contenu à stocker",
        help="Description des biens à stocker"
    )
    
    desired_start_date = fields.Date(
        string="Date de début souhaitée"
    )
    
    how_did_you_hear = fields.Selection([
        ('google', 'Recherche Google'),
        ('facebook', 'Facebook'),
        ('recommendation', 'Recommandation'),
        ('sign', 'Panneau publicitaire'),
        ('other', 'Autre'),
    ], string="Comment nous avez-vous connu ?")
    
    special_requests = fields.Text(
        string="Demandes particulières",
        help="Accès 24h/24, assurance spéciale, etc."
    )
    
    # ===== Champs calculés =====
    full_address = fields.Char(
        string="Adresse complète",
        compute='_compute_full_address',
        store=True
    )
    
    @api.depends('contact_street', 'contact_street_number', 'contact_zip', 'contact_city')
    def _compute_full_address(self):
        for lead in self:
            parts = []
            if lead.contact_street:
                street_full = lead.contact_street
                if lead.contact_street_number:
                    street_full += f", {lead.contact_street_number}"
                parts.append(street_full)
            if lead.contact_zip and lead.contact_city:
                parts.append(f"{lead.contact_zip} {lead.contact_city}")
            lead.full_address = " - ".join(parts) if parts else ""

    # ===== Carte d'identité : de la piste vers la fiche contact =====
    _CHAMPS_IDENTITE = (
        ('birth_date', 'id_card_birthdate'), ('birth_place', 'id_card_birthplace'),
        ('id_card_recto', 'id_card_recto'), ('id_card_recto_filename', 'id_card_recto_filename'),
        ('id_card_verso', 'id_card_verso'), ('id_card_verso_filename', 'id_card_verso_filename'),
    )

    def _lolirine_vals_identite(self):
        """Valeurs à écrire sur le contact (champs du module lolirine_contract, s'il est installé)."""
        self.ensure_one()
        Partner = self.env['res.partner']
        vals = {}
        for champ_piste, champ_client in self._CHAMPS_IDENTITE:
            if champ_client in Partner._fields and self[champ_piste]:
                vals[champ_client] = self[champ_piste]
        if self.contact_title and 'id_card_gender' in Partner._fields:
            vals['id_card_gender'] = 'F' if self.contact_title == 'madame' else 'M'
        return vals

    def _lolirine_copier_identite(self, partner):
        """Copie la carte d'identité sur un contact qui n'en a pas encore (ou sur sa personne de contact)."""
        self.ensure_one()
        vals = self._lolirine_vals_identite()
        if not vals or not partner:
            return
        cible = partner
        if partner.is_company:
            cible = partner.child_ids.filtered(lambda c: c.type == 'contact')[:1]
            if not cible:
                return
        if 'id_card_recto' in cible._fields and cible.id_card_recto:
            return  # ne jamais écraser une carte déjà enregistrée
        cible.sudo().write(vals)

    def _prepare_customer_values(self, partner_name, is_company=False, parent_id=False):
        """Conversion standard de la piste en client : la carte d'identité suit (particulier)."""
        vals = super()._prepare_customer_values(partner_name, is_company=is_company, parent_id=parent_id)
        if not is_company:
            vals.update(self._lolirine_vals_identite())
        return vals

    def write(self, vals):
        res = super().write(vals)
        if vals.get('partner_id'):
            for lead in self.filtered(lambda l: l.request_type == 'reservation' and l.id_card_recto):
                lead._lolirine_copier_identite(lead.partner_id)
        return res

    def _lolirine_creer_partenaire(self):
        """Crée la fiche client à partir des informations de la piste."""
        self.ensure_one()
        # Créer ou récupérer le partenaire
        partner_vals = {
            'name': self.partner_name or self.contact_name,
            'email': self.email_from,
            'phone': self.phone,
            'street': f"{self.contact_street or ''} {self.contact_street_number or ''}".strip(),
            'street2': self.contact_street2,
            'zip': self.contact_zip,
            'city': self.contact_city,
            'country_id': self.contact_country_id.id if self.contact_country_id else False,
            'is_company': self.is_company_contact,
            'vat': self.vat_number,
        }
        
        # Odoo 19 : « mobile » n'existe plus sur la piste ni sur le contact
        if 'mobile' in self._fields and 'mobile' in self.env['res.partner']._fields:
            partner_vals['mobile'] = self.mobile

        if self.is_company_contact and self.company_name_contact:
            partner_vals['name'] = self.company_name_contact
            # Créer aussi le contact
            partner_vals['child_ids'] = [(0, 0, {
                'name': self.contact_name or self.partner_name,
                'email': self.email_from,
                'phone': self.phone,
                'type': 'contact',
            })]
        
        # Identité fournie à la réservation : sur la fiche du client (particulier)
        # ou sur la personne de contact (entreprise), onglet « Carte d'identité »
        id_vals = self._lolirine_vals_identite()
        if id_vals:
            if partner_vals.get('child_ids'):
                partner_vals['child_ids'][0][2].update(id_vals)
            else:
                partner_vals.update(id_vals)

        return self.env['res.partner'].create(partner_vals)
        

    def _lolirine_creer_devis(self):
        """Demande de devis du site : client (existant ou nouveau) + devis « Devis box » en brouillon,
        rattaché à l'opportunité, avec les box choisis (même occupés)."""
        self.ensure_one()
        if not self.quote_box_ids or 'storage.quote.wizard' not in self.env:
            return self.env['sale.order']
        partner = self.partner_id
        if not partner and self.email_from:
            partner = self.env['res.partner'].search(
                [('email', '=ilike', self.email_from.strip())], order='id desc', limit=1)
        if not partner:
            partner = self._lolirine_creer_partenaire()
        self.partner_id = partner
        if self.type == 'lead':
            self.convert_opportunity(partner)
        assistant = self.env['storage.quote.wizard'].create({
            'partner_id': partner.commercial_partner_id.id,
            'box_product_ids': [(6, 0, self.quote_box_ids.ids)],
        })
        devis = assistant._create_quote()
        vals = {'origin': self.name}
        if 'opportunity_id' in devis._fields:
            vals['opportunity_id'] = self.id
        if self.team_id and 'team_id' in devis._fields:
            vals['team_id'] = self.team_id.id
        if self.user_id:
            vals['user_id'] = self.user_id.id
        devis.write(vals)
        self.message_post(body=_("Devis %s créé en brouillon depuis la demande du site (à vérifier puis envoyer).") % devis.name)
        return devis

    def action_create_partner_and_subscription(self):
        """Créer un contact et un abonnement à partir du lead"""
        self.ensure_one()
        
        # Vérifier les informations requises
        if not self.contact_name and not self.partner_name:
            raise UserError(_("Le nom du contact est requis pour créer un client."))
        
        partner = self._lolirine_creer_partenaire()

        # Lier le lead au partenaire
        self.write({
            'partner_id': partner.id,
        })
        
        # Convertir en opportunité si c'est un lead
        if self.type == 'lead':
            self.convert_opportunity(partner)  # Odoo 19 : attend le contact, pas son id
        
        # Ouvrir le formulaire de création d'abonnement pré-rempli
        return {
            'name': _('Créer un abonnement'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'view_mode': 'form',
            'context': {
                'default_partner_id': partner.id,
                'default_is_subscription': True,
                'default_origin': self.name,
                'default_note': f"""
Demande via formulaire de contact:
- Type de box souhaité: {dict(self._fields['storage_type'].selection).get(self.storage_type, 'Non spécifié')}
- Durée estimée: {dict(self._fields['storage_duration'].selection).get(self.storage_duration, 'Non spécifié')}
- Contenu à stocker: {self.storage_content or 'Non spécifié'}
- Date de début souhaitée: {self.desired_start_date or 'Non spécifié'}
- Demandes particulières: {self.special_requests or 'Aucune'}
                """.strip(),
            },
            'target': 'current',
        }

    def action_view_partner(self):
        """Voir la fiche du partenaire"""
        self.ensure_one()
        if not self.partner_id:
            raise UserError(_("Aucun client lié à cette opportunité."))
        return {
            'name': _('Client'),
            'type': 'ir.actions.act_window',
            'res_model': 'res.partner',
            'res_id': self.partner_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

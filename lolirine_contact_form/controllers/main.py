# -*- coding: utf-8 -*-
import base64
import re

from odoo import fields, http, _
from odoo.http import request
import json
import logging

_logger = logging.getLogger(__name__)
SITE_POOL_STORE = 6  # le formulaire garde-meuble ne s'affiche pas sur le site piscine


def sitemap_garde_meuble(env, rule, qs):
    """Sitemap : le formulaire garde-meuble n'est liste que hors du site Pool Store."""
    if env['website'].get_current_website().id == SITE_POOL_STORE:
        return
    loc = '/contact-garde-meubles'
    if not qs or qs.lower() in loc:
        yield {'loc': loc}


class LolirineContactForm(http.Controller):

    @staticmethod
    def _site_pool_store():
        """Le site Pool Store (website 6) a son propre formulaire : /pool/contact."""
        return request.website and request.website.id == SITE_POOL_STORE

    @staticmethod
    def _vers_contact_pool():
        # garde la langue du visiteur (/nl/pool/contact, /en/pool/contact)
        return request.redirect(request.env['ir.http']._url_for('/pool/contact'), code=302)

    # --- Anciennes adresses de www.lolirine.be (site PHP) -------------------
    # Les simples correspondances page → page sont des website.rewrite (301) ;
    # ici ce qui sort du site garde-meuble ou couvre un dossier entier.
    @http.route(['/piscine.php', '/piscine-image.php'], type='http', auth='public',
                website=True, sitemap=False)
    def ancien_php_piscine(self, **kwargs):
        return request.redirect('https://www.lolirinepoolstore.be/', code=301, local=False)

    @http.route(['/espace', '/espace/', '/espace/<path:reste>'], type='http', auth='public',
                website=True, sitemap=False)
    def ancien_php_espace(self, reste=None, **kwargs):
        if self._site_pool_store():
            return request.not_found()
        return request.redirect('/my', code=301)

    @http.route(['/contactus', '/contact'], type='http', auth='public', website=True)
    def redirect_old_contact(self, **kwargs):
        """Rediriger les anciennes URLs vers le nouveau formulaire"""
        if self._site_pool_store():
            return self._vers_contact_pool()
        return request.redirect('/contact-garde-meubles', code=301)

    @http.route('/contact-garde-meubles', type='http', auth='public', website=True, sitemap=sitemap_garde_meuble)
    def contact_form_page(self, **kwargs):
        """Page du formulaire de contact optimisé"""
        if self._site_pool_store():
            return self._vers_contact_pool()
        countries = request.env['res.country'].sudo().search([])
        belgium = request.env.ref('base.be', raise_if_not_found=False)

        box = self._code_box(kwargs.get('box'))
        type_demande = kwargs.get('type')
        if type_demande not in ('info', 'reservation', 'devis'):
            type_demande = 'reservation' if box else 'info'
        return request.render('lolirine_contact_form.contact_form_page', {
            'countries': countries,
            'default_country': belgium,
            # Box choisi sur le plan (/storage/plan → « Réserver ce box »)
            'box_choisi': box,
            # Demande d'informations / réservation (avec pièce d'identité) / devis
            'request_type': type_demande,
            'boxes_devis': self._boxes_pour_devis(),
        })

    STATUTS_BOX = {'disponible': 'Libre', 'bientot_dispo': 'Bientôt libre', 'occupe': 'Occupé',
                   'reserve': 'Réservé', 'maintenance': 'En entretien', 'nettoyage': 'En nettoyage'}

    def _boxes_pour_devis(self):
        """Tous les box (libres ou occupés), pour la demande de devis."""
        if 'storage.box' not in request.env:
            return []
        boxes = request.env['storage.box'].sudo().search(
            [('product_tmpl_id', '!=', False), ('status', 'not in', ('inspection', 'technique'))], order='name')
        resultat = []
        for b in boxes:
            volume = b.product_tmpl_id.name or ''
            trouve = re.search(r'([\d,]+)\s*m³', volume)
            resultat.append({
                'id': b.product_tmpl_id.id,
                'code': b.name,
                'etage': 'Rez-de-chaussée' if b.name.startswith('1') else '1er étage',
                'volume': trouve.group(1) if trouve else '',
                'prix': b.price_monthly,
                'statut': self.STATUTS_BOX.get(b.status, b.status or ''),
                'libre': b.status in ('disponible', 'bientot_dispo'),
            })
        return resultat

    @http.route('/devenir-client', type='http', auth='public', website=True, sitemap=False)
    def devenir_client(self, **kwargs):
        """Ancienne page d'inscription : remplacée par le formulaire en mode réservation."""
        return request.redirect('/contact-garde-meubles?type=reservation', code=301)

    # Pièce d'identité : photo ou PDF, 10 Mo maximum
    # (pas de HEIC : ni affichable dans Odoo ni lisible par l'extraction automatique)
    TYPES_PIECE = ('image/jpeg', 'image/png', 'image/webp', 'image/gif', 'application/pdf')
    TAILLE_MAX_PIECE = 10 * 1024 * 1024

    def _lire_piece(self, fichier):
        """(contenu base64, nom) d'un fichier envoyé, ou (False, False) s'il est absent ou refusé."""
        if not fichier or not getattr(fichier, 'filename', None):
            return False, False
        contenu = fichier.read()
        type_mime = (getattr(fichier, 'mimetype', '') or '').lower()
        if not contenu or len(contenu) > self.TAILLE_MAX_PIECE or not type_mime.startswith(self.TYPES_PIECE):
            _logger.warning("Pièce d'identité refusée (%s, %s octets)", type_mime, len(contenu or b''))
            return False, False
        return base64.b64encode(contenu), fichier.filename[:120]

    @staticmethod
    def _code_box(valeur):
        """Code de box reçu dans l'adresse ou le formulaire, nettoyé (ex. « 2G49 »)."""
        return re.sub(r'[^A-Za-z0-9 \-]', '', valeur or '').strip()[:20]

    @http.route('/contact-garde-meubles/submit', type='http', auth='public', website=True, methods=['POST'], csrf=True)
    def contact_form_submit(self, **post):
        """Traitement du formulaire de contact"""
        # Adresse e-mail : format, fautes de frappe courantes et confirmation
        from odoo.addons.lolirine_email_check.tools import verifier_email
        email, erreur_email = verifier_email(post.get('email'))
        if not erreur_email and (post.get('email_confirm') or '').strip().lower() != email.lower():
            erreur_email = "Les deux adresses e-mail ne correspondent pas. Retapez-les à l'identique."
        if erreur_email:
            return request.render('lolirine_contact_form.contact_form_error', {'message': erreur_email})
        post['email'] = email
        try:
            # Déterminer le nom à utiliser
            is_company = post.get('is_company') == 'on'
            if is_company:
                name = post.get('legal_name', '') or post.get('company_name', '')
                contact_name = post.get('contact_person', '') or post.get('name', '')
            else:
                name = post.get('name', '')
                contact_name = name
            
            # Box choisi sur le plan, s'il y en a un
            box = self._code_box(post.get('box_code'))
            demandes = post.get('special_requests', '')
            if box:
                demandes = f"Box choisi sur le plan : {box}" + (f"\n{demandes}" if demandes else '')

            est_resa = post.get('request_type') == 'reservation'
            est_devis = post.get('request_type') == 'devis'
            intitule = "Réservation web" if est_resa else "Demande de devis web" if est_devis else "Demande d'info web"

            # Récupérer les données du formulaire
            lead_vals = {
                'name': f"{intitule} - {name or 'Sans nom'}" + (f" - box {box}" if box else ''),
                'request_type': 'reservation' if est_resa else 'devis' if est_devis else 'info',
                'contact_name': contact_name,
                'partner_name': name if is_company else '',
                'email_from': post.get('email', ''),
                'phone': post.get('phone', ''),
                'mobile': post.get('mobile', ''),
                'description': post.get('message', ''),
                
                # Informations entreprise
                'is_company_contact': is_company,
                'company_name_contact': post.get('company_name', ''),
                'legal_name': post.get('legal_name', ''),
                'vat_number': post.get('vat', ''),
                
                # Adresse
                'contact_street': post.get('street', ''),
                'contact_street_number': post.get('street_number', ''),
                'contact_street2': post.get('street2', ''),
                'contact_zip': post.get('zip', ''),
                'contact_city': post.get('city', ''),
                
                # Informations garde-meubles
                'storage_type': post.get('storage_type', 'unknown'),
                'storage_duration': post.get('storage_duration', 'unknown'),
                'storage_content': post.get('storage_content', ''),
                'desired_start_date': post.get('start_date') or False,
                'how_did_you_hear': post.get('source', ''),
                'special_requests': demandes,
                
                # Type de lead
                'type': 'lead',
            }
            
            # Devis : box choisis (libres ou occupés)
            if est_devis:
                ids_box = [int(x) for x in request.httprequest.form.getlist('quote_boxes') if str(x).isdigit()]
                box_ok = request.env['product.template'].sudo().browse(ids_box).exists()
                if 'is_storage_box' in box_ok._fields:
                    box_ok = box_ok.filtered('is_storage_box')
                if box_ok:
                    lead_vals['quote_box_ids'] = [(6, 0, box_ok.ids)]
                    codes = [re.search(r'Box\s+(\w+)', t.name or '') for t in box_ok]
                    codes = [c.group(1) for c in codes if c]
                    if codes and not box:
                        lead_vals['name'] += ' - box ' + ', '.join(codes)

            # Réservation : identité et carte d'identité recto / verso
            if est_resa:
                if post.get('contact_title') in ('madame', 'monsieur'):
                    lead_vals['contact_title'] = post['contact_title']
                if post.get('birth_date'):
                    lead_vals['birth_date'] = post['birth_date']
                lead_vals['birth_place'] = (post.get('birth_place') or '')[:80]
                for cote in ('recto', 'verso'):
                    contenu, nom_fichier = self._lire_piece(post.get('id_card_' + cote))
                    if contenu:
                        lead_vals['id_card_' + cote] = contenu
                        lead_vals['id_card_%s_filename' % cote] = nom_fichier
                if post.get('cgv_ok'):
                    lead_vals['special_requests'] = ("Conditions générales acceptées en ligne le %s.\n%s" % (
                        fields.Date.context_today(request.env['crm.lead']).strftime('%d/%m/%Y'), demandes or '')).strip()
                    demandes = lead_vals['special_requests']
                if not (lead_vals.get('id_card_recto') and lead_vals.get('id_card_verso')):
                    lead_vals['special_requests'] = ("⚠ Carte d'identité incomplète ou non reçue.\n" + (demandes or '')).strip()

            # Pays
            country_id = post.get('country_id')
            if country_id:
                lead_vals['contact_country_id'] = int(country_id)
            else:
                belgium = request.env.ref('base.be', raise_if_not_found=False)
                if belgium:
                    lead_vals['contact_country_id'] = belgium.id
            
            # Odoo 19 : plus de champ « mobile » sur la piste → ajouté au téléphone
            Lead = request.env['crm.lead'].sudo()
            mobile = lead_vals.pop('mobile', '')
            if mobile and 'mobile' in Lead._fields:
                lead_vals['mobile'] = mobile
            elif mobile and mobile != lead_vals.get('phone'):
                lead_vals['phone'] = " / ".join(x for x in (lead_vals.get('phone'), mobile) if x)

            # Équipe du site (Garde-meuble), sinon première équipe à opportunités
            sales_team = request.website.crm_default_team_id or request.env['crm.team'].sudo().search([
                ('use_opportunities', '=', True)
            ], limit=1)
            if sales_team:
                lead_vals['team_id'] = sales_team.id

            # Vendeur : celui du site, sinon le chef d'équipe (jamais l'utilisateur public)
            salesperson = request.website.crm_default_user_id or (sales_team.user_id if sales_team else False)
            lead_vals['user_id'] = salesperson.id if salesperson else False

            # Étiquettes : particulier / entreprise, durée du stockage
            Tag = request.env['crm.tag'].sudo()
            noms_tags = ['GM · Entreprise' if is_company else 'GM · Particulier',
                         'GM · Réservation' if est_resa else 'GM · Devis' if est_devis else "GM · Demande d'info"]
            for nom_tag in noms_tags[1:]:
                if not Tag.search([('name', '=', nom_tag)], limit=1):
                    Tag.create({'name': nom_tag})
            duree = post.get('storage_duration')
            if duree == 'long':
                noms_tags.append('GM · Longue durée')
            elif duree == 'short':
                noms_tags.append('GM · Stockage temporaire')
            tags = Tag.search([('name', 'in', noms_tags)])
            if tags:
                lead_vals['tag_ids'] = [(6, 0, tags.ids)]

            # Créer le lead (+ accusé de réception envoyé au client)
            lead = Lead.with_context(lolirine_notify_lead=True, lolirine_accuse_reception=True).create(lead_vals)

            # Origine : si aucune campagne (Google Ads, etc.) n'a été reconnue, « Site garde-meuble »
            if not lead.source_id:
                Source = request.env['utm.source'].sudo()
                source = Source.search([('name', '=', 'Site garde-meuble')], limit=1) or \
                    Source.create({'name': 'Site garde-meuble'})
                medium = request.env.ref('utm.utm_medium_website', raise_if_not_found=False)
                lead.write({'source_id': source.id, 'medium_id': lead.medium_id.id or (medium.id if medium else False)})
            
            # Demande de devis : client + devis « Devis box » en brouillon lié à l'opportunité
            if est_devis and lead.quote_box_ids:
                try:
                    with request.env.cr.savepoint():
                        lead._lolirine_creer_devis()
                except Exception as e:  # noqa: BLE001
                    _logger.error("Devis garde-meuble non créé pour la piste %s : %s", lead.id, e)
                    lead.message_post(body=_("Le devis automatique n'a pas pu être créé : %s") % e)

            _logger.info(f"Lead créé: {lead.id} - {lead.name}")
            
            # Rediriger vers la page de confirmation
            return request.redirect('/contact-garde-meubles/merci')
            
        except Exception as e:
            _logger.error(f"Erreur lors de la création du lead: {str(e)}")
            return request.render('lolirine_contact_form.contact_form_error', {
                'error': str(e)
            })

    @http.route('/contact-garde-meubles/merci', type='http', auth='public', website=True, sitemap=False)
    def contact_form_thanks(self, **kwargs):
        """Page de remerciement après soumission"""
        return request.render('lolirine_contact_form.contact_form_thanks')

    @http.route('/api/config/google-api-key', type='jsonrpc', auth='public', cors='*')
    def get_google_api_key(self, **kwargs):
        """Récupérer la clé API Google depuis les paramètres système"""
        try:
            api_key = request.env['ir.config_parameter'].sudo().get_param(
                'lolirine_contact_form.google_places_api_key', 
                default=''
            )
            return {'api_key': api_key}
        except Exception as e:
            _logger.error(f"Erreur lors de la récupération de la clé API Google: {str(e)}")
            return {'api_key': '', 'error': str(e)}

    @http.route('/api/address/validate-vat', type='jsonrpc', auth='public', cors='*')
    def validate_vat(self, vat='', **kwargs):
        """Valider un numéro de TVA belge et récupérer les infos entreprise"""
        # Nettoyer le numéro de TVA
        vat = vat.upper().replace(' ', '').replace('.', '').replace('-', '')
        if not vat.startswith('BE'):
            vat = 'BE' + vat
        
        try:
            if len(vat) == 12 and vat.startswith('BE'):
                return {
                    'valid': True,
                    'vat': vat,
                    'message': 'Format valide'
                }
            else:
                return {
                    'valid': False,
                    'vat': vat,
                    'message': 'Format invalide. Le numéro TVA belge doit contenir 10 chiffres après BE.'
                }
                
        except Exception as e:
            return {'valid': False, 'error': str(e)}

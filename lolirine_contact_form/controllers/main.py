# -*- coding: utf-8 -*-
import re

from odoo import http, _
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
        return request.redirect(request.env['ir.http']._url_for('/pool/contact'), code=301)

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

        return request.render('lolirine_contact_form.contact_form_page', {
            'countries': countries,
            'default_country': belgium,
            # Box choisi sur le plan (/storage/plan → « Réserver ce box »)
            'box_choisi': self._code_box(kwargs.get('box')),
        })

    @staticmethod
    def _code_box(valeur):
        """Code de box reçu dans l'adresse ou le formulaire, nettoyé (ex. « 2G49 »)."""
        return re.sub(r'[^A-Za-z0-9 \-]', '', valeur or '').strip()[:20]

    @http.route('/contact-garde-meubles/submit', type='http', auth='public', website=True, methods=['POST'], csrf=True)
    def contact_form_submit(self, **post):
        """Traitement du formulaire de contact"""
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

            # Récupérer les données du formulaire
            lead_vals = {
                'name': f"Demande web - {name or 'Sans nom'}" + (f" - box {box}" if box else ''),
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
            noms_tags = ['GM · Entreprise' if is_company else 'GM · Particulier']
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

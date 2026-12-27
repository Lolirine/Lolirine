import json
import logging
import time
import uuid
from datetime import timedelta

import requests

from odoo import fields, http
from odoo.http import request

_logger = logging.getLogger(__name__)

ANTHROPIC_API_URL = 'https://api.anthropic.com/v1/messages'
MODELE_DEFAUT = 'claude-sonnet-5-5'
# Modèles retirés par Anthropic : remplacés automatiquement par leur successeur
MODELES_RETIRES = {
    'claude-sonnet-4-20250514': 'claude-sonnet-5-5',
    'claude-haiku-4-5-20251001': 'claude-haiku-5-5',
}

DEFAULT_SYSTEM_PROMPT = """\
Tu es l'assistant virtuel de Lolirine Garde-Meubles, garde-meuble (self-stockage) à Boninne (Namur), Belgique.

COORDONNÉES
- Adresse du garde-meuble : Rue de la Drève Boninas 2, 5021 Boninne (parking sur place, à 5 minutes de la sortie 16 de l'E411).
- Téléphone : 0497/44.41.46 – 0498/52.11.31. E-mail : gardemeublelolirine@gmail.com. TVA : BE 0650.891.279.

HORAIRES
- Accès à son box : 24h/24 et 7j/7 avec son code d'accès personnel, sans supplément.
- Bureau, visites et emménagements accompagnés : lundi à jeudi 9h-18h, vendredi 9h-17h, samedi 10h-16h, dimanche fermé.

BOX ET PRIX (loyers mensuels TVA comprise)
75 box de 10 à 30 m³ sur deux niveaux (rez-de-chaussée et 1er étage).
10 m³ : 80 € – 10,5 m³ : 90 € – 12 m³ : 95 € – 12,5 m³ : 100 € – 15 m³ : 115 € – 17 et 17,5 m³ : 130 € – 18 m³ : 135 € – 18,5 m³ : 140 € – 20 m³ : 150 € – 21,5 m³ : 160 € – 22 m³ : 170 € – 24 m³ : 180 € – 25 m³ : 190 € – 30 m³ : 225 €.
Le loyer comprend l'accès illimité, l'éclairage et la surveillance du site. Seuls s'ajoutent 15 € de frais de dossier uniques.
Disponibilités en direct : page « Disponibilité » (/storage/plan). Ne promets jamais qu'un box précis est libre : renvoie vers cette page ou vers un appel.

CONDITIONS
- Durée minimale : 1 mois, puis renouvellement de mois en mois.
- Caution : 2 mois de loyer, versée avant l'entrée.
- Préavis de départ : 15 jours avant la fin de la période en cours.
- Paiement : par virement bancaire.
- Assurance : le contenu reste sous la responsabilité du locataire, qui vérifie que son assurance habitation (ou une extension) couvre les biens entreposés.
- Cadenas : chaque box se ferme avec le cadenas du locataire (nous pouvons en fournir un).
- Interdits : produits dangereux, inflammables, périssables, illicites et tout être vivant.
- Étage : manutention au gerbeur électrique, sur rendez-vous pris au moins 3 jours à l'avance pendant les heures de bureau. Diables, chariots et transpalette à disposition.
- Sécurité : site clôturé et vidéosurveillé, accès par code personnel.
- Avis clients : 5/5 sur Google (plus de 20 avis).

ORIENTER LE VISITEUR
- Réserver un box : formulaire « Demande de réservation » (/contact-garde-meubles).
- Visiter les box : prise de rendez-vous en ligne (/appointment/2) ou par téléphone.
- Estimer son volume : calculateur sur la page « Disponibilité ».
Réponds toujours en français, de façon professionnelle, rassurante et concise. Si tu ne connais pas la réponse, invite à appeler ou à écrire.
"""


class StorageChatController(http.Controller):

    def _get_param(self, key, default=''):
        return request.env['ir.config_parameter'].sudo().get_param(
            'lolirine_storage_chat.' + key, default
        )

    def _check_rate_limit(self, session_id):
        max_per_session = int(self._get_param('max_messages_session', '50'))
        Conv = request.env['storage.chat.conversation'].sudo()
        conv = Conv.search([('name', '=', session_id), ('state', '=', 'active')], limit=1)
        if conv and conv.message_count >= max_per_session * 2:
            return False
        return self._sous_plafonds('storage.chat.message')

    def _sous_plafonds(self, modele):
        """Plafonds de messages par visiteur (adresse IP) et pour tout le site : le numéro de
        session vient du navigateur, il ne suffit donc pas à limiter le coût de l'IA."""
        def plafond(cle, defaut):
            try:
                return int(self._get_param(cle, str(defaut)))
            except (TypeError, ValueError):
                return defaut
        Msg = request.env[modele].sudo()
        maintenant = fields.Datetime.now()
        jour = [('role', '=', 'user'), ('create_date', '>=', maintenant - timedelta(days=1))]
        if Msg.search_count(jour) >= plafond('max_messages_jour_site', 400):
            _logger.warning('Chat IA : plafond journalier du site atteint (%s)', modele)
            return False
        ip = request.httprequest.remote_addr or ''
        if ':' in ip:   # IPv6 : un visiteur dispose de tout le préfixe /64
            visiteur = [('conversation_id.ip_address', '=like', ':'.join(ip.split(':')[:4]) + ':%')]
        else:
            visiteur = [('conversation_id.ip_address', '=', ip)]
        if Msg.search_count(jour + visiteur) >= plafond('max_messages_jour_visiteur', 80):
            return False
        heure = [('role', '=', 'user'), ('create_date', '>=', maintenant - timedelta(hours=1))]
        return Msg.search_count(heure + visiteur) < plafond('max_messages_heure_visiteur', 30)

    @http.route('/storage_chat/config', type='jsonrpc', auth='public', website=True)
    def get_config(self):
        return {
            'enabled': self._get_param('enabled', 'True') == 'True',
            'welcome_message': self._get_param(
                'welcome_message',
                'Bonjour! Je suis votre assistant Lolirine Garde-Meuble. Comment puis-je vous aider?'
            ),
            'primary_color': self._get_param('primary_color', '#C91E18'),
            'secondary_color': self._get_param('secondary_color', '#8B0000'),
            'position': self._get_param('position', 'right'),
            'web_search_enabled': self._get_param('web_search', 'True') == 'True',
            'max_messages': int(self._get_param('max_messages_session', '50')),
            'teaser_delay': int(self._get_param('teaser_delay', '5')),
            'teaser_interval': int(self._get_param('teaser_interval', '24')),
        }

    @http.route('/storage_chat/send', type='jsonrpc', auth='public', website=True, csrf=True)
    def send_message(self, session_id=None, message='', conversation_history=None):
        api_key = self._get_param('api_key', '')
        if not api_key:
            return {'error': 'API non configuree. Contactez l administrateur.'}
        if self._get_param('enabled', 'True') != 'True':
            return {'error': 'Chat IA temporairement desactive.'}
        if not message or not message.strip():
            return {'error': 'Message vide.'}
        message = message.strip()[:2000]
        if not session_id:
            session_id = str(uuid.uuid4())
        if not self._check_rate_limit(session_id):
            return {'error': 'Limite de messages atteinte. Réessayez plus tard ou appelez-nous au 0497/44.41.46.'}

        model_name = self._get_param('model', MODELE_DEFAUT) or MODELE_DEFAUT
        model_name = MODELES_RETIRES.get(model_name, model_name)
        max_tokens = int(self._get_param('max_tokens', '1024'))
        system_prompt = self._get_param('system_prompt', '') or DEFAULT_SYSTEM_PROMPT

        messages = []
        if conversation_history and isinstance(conversation_history, list):
            for msg in conversation_history[-20:]:
                if isinstance(msg, dict) and msg.get('role') in ('user', 'assistant') \
                        and isinstance(msg.get('content'), str) and msg['content'].strip():
                    messages.append({'role': msg['role'], 'content': msg['content'][:6000]})
        if not messages or messages[-1].get('content') != message:
            messages.append({'role': 'user', 'content': message})

        payload = {
            'model': model_name,
            'max_tokens': max_tokens,
            'system': system_prompt,
            'messages': messages,
        }
        if self._get_param('web_search', 'True') == 'True':
            payload['tools'] = [{'type': 'web_search_20250305', 'name': 'web_search'}]

        start_time = time.time()
        try:
            resp = requests.post(
                ANTHROPIC_API_URL,
                headers={
                    'Content-Type': 'application/json',
                    'x-api-key': api_key,
                    'anthropic-version': '2023-06-01',
                },
                json=payload,
                timeout=60,
            )
            data = resp.json()
            elapsed_ms = int((time.time() - start_time) * 1000)
            if resp.status_code != 200:
                _logger.error('Storage Chat API Error %s: %s', resp.status_code, data)
                err_msg = data.get('error', {}).get('message', 'Erreur API')
                return {'error': 'Erreur: ' + err_msg[:100]}
        except requests.exceptions.Timeout:
            return {'error': 'La requete a expire. Reessayez.'}
        except Exception as e:
            _logger.error('Storage Chat Exception: %s', str(e))
            return {'error': 'Erreur de connexion. Verifiez votre reseau.'}

        text_parts = []
        web_sources = []
        has_web_search = False
        for block in data.get('content', []):
            if block.get('type') == 'text':
                text_parts.append(block['text'])
            elif block.get('type') == 'web_search_tool_result':
                has_web_search = True
                for r in block.get('content', []):
                    if r.get('type') == 'web_search_result':
                        web_sources.append({
                            'title': r.get('title', ''),
                            'url': r.get('url', ''),
                        })

        assistant_text = '\n'.join(text_parts)
        tokens_in = data.get('usage', {}).get('input_tokens', 0)
        tokens_out = data.get('usage', {}).get('output_tokens', 0)

        if self._get_param('save_conversations', 'True') == 'True':
            try:
                Conv = request.env['storage.chat.conversation'].sudo()
                conv = Conv.search([
                    ('name', '=', session_id), ('state', '=', 'active')
                ], limit=1)
                if not conv:
                    vals = {
                        'name': session_id,
                        'source_url': request.httprequest.referrer or '',
                        'ip_address': request.httprequest.remote_addr or '',
                        'user_agent': (request.httprequest.user_agent.string or '')[:250],
                    }
                    if not request.env.user._is_public():
                        vals['partner_id'] = request.env.user.partner_id.id
                        vals['visitor_name'] = request.env.user.partner_id.name
                    conv = Conv.create(vals)
                Msg = request.env['storage.chat.message'].sudo()
                Msg.create({'conversation_id': conv.id, 'role': 'user', 'content': message})
                Msg.create({
                    'conversation_id': conv.id,
                    'role': 'assistant',
                    'content': assistant_text,
                    'has_web_search': has_web_search,
                    'web_sources': json.dumps(web_sources) if web_sources else False,
                    'tokens_used': tokens_out,
                    'response_time_ms': elapsed_ms,
                    'model_used': model_name,
                })
            except Exception as e:
                _logger.warning('Storage Chat save error: %s', str(e))

        return {
            'session_id': session_id,
            'response': assistant_text,
            'web_sources': web_sources[:5],
            'has_web_search': has_web_search,
            'tokens': {'input': tokens_in, 'output': tokens_out},
        }

    @http.route('/storage_chat/rate', type='jsonrpc', auth='public', website=True)
    def rate_conversation(self, session_id, rating):
        if not session_id or str(rating) not in ('1', '2', '3', '4', '5'):
            return {'error': 'Parametre invalide'}
        conv = request.env['storage.chat.conversation'].sudo().search(
            [('name', '=', session_id)], limit=1
        )
        if conv:
            conv.write({'rating': str(rating)})
            return {'success': True}
        return {'error': 'Conversation non trouvee'}

    @http.route('/storage_chat/close', type='jsonrpc', auth='public', website=True)
    def close_conversation(self, session_id):
        if not session_id:
            return {'error': 'Parametre invalide'}
        conv = request.env['storage.chat.conversation'].sudo().search(
            [('name', '=', session_id), ('state', '=', 'active')], limit=1
        )
        if conv:
            conv.write({'state': 'closed'})
            return {'success': True}
        return {'error': 'Conversation non trouvee'}

import hmac
import logging

from odoo import http
from odoo.http import request

from ..models.telegram_reponse import CHEMIN_WEBHOOK, P_CHAT

_logger = logging.getLogger(__name__)


class TelegramController(http.Controller):

    @http.route(CHEMIN_WEBHOOK, type='http', auth='public', methods=['POST'], csrf=False, save_session=False)
    def webhook(self, **kw):
        """Appuis et textes du gérant, transmis par Telegram. Sans le secret, rien n'est lu."""
        attendu = request.env['ir.config_parameter'].sudo().get_param(P_CHAT + 'telegram_secret') or ''
        recu = request.httprequest.headers.get('X-Telegram-Bot-Api-Secret-Token') or ''
        if not attendu or not hmac.compare_digest(attendu.encode(), recu.encode()):
            return request.make_response('', status=403)
        try:
            maj = request.httprequest.get_json(force=True, silent=True)
        except Exception:  # noqa: BLE001
            maj = None
        if isinstance(maj, dict):
            request.env['lolirine.telegram.reponse'].sudo()._recevoir(maj)
        return request.make_response('ok')

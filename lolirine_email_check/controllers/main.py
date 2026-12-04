# -*- coding: utf-8 -*-
from odoo.exceptions import UserError
from odoo.http import request
from odoo.addons.auth_signup.controllers.main import AuthSignupHome

from ..tools import verifier_email


class LolirineAuthSignup(AuthSignupHome):
    """Inscription à l'espace client : l'adresse e-mail (identifiant) est vérifiée
    et doit être tapée deux fois."""

    def _prepare_signup_values(self, qcontext):
        values = super()._prepare_signup_values(qcontext)
        email, erreur = verifier_email(values.get('login'))
        if erreur:
            raise UserError(erreur)
        confirmation = (request.params.get('confirm_login') or '').strip()
        if confirmation.lower() != email.lower():
            raise UserError("Les deux adresses e-mail ne correspondent pas. Retapez-les à l'identique.")
        values['login'] = email
        return values

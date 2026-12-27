from odoo import http
from odoo.http import request

from odoo.addons.website.controllers.main import Website


class WebsiteInfoInterne(Website):
    """/website/info liste les applications installées : réservée aux utilisateurs internes."""

    @http.route(sitemap=False)
    def website_info(self, **kwargs):
        if not request.env.user._is_internal():
            raise request.not_found()
        return super().website_info(**kwargs)

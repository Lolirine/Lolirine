/** @odoo-module **/

// Fiche produit sans avis : le compteur « (0 avis) » devient une invitation à laisser le premier avis.
// Le lien ouvre et fait défiler jusqu'à la rubrique « Avis client » en bas de fiche.
(function () {
    'use strict';

    var TEXTES = {
        fr: 'Soyez le premier à donner votre avis',
        nl: 'Schrijf als eerste een review',
        en: 'Be the first to leave a review',
    };

    function init() {
        if (document.body.classList.contains('editor_enable')) {
            return;
        }
        var lien = document.querySelector('a.o_product_page_reviews_link');
        if (!lien) {
            return;
        }
        var compteur = lien.querySelector('.o_website_rating_static small');
        if (compteur && /\(\s*0\s/.test(compteur.textContent)) {
            var langue = (document.documentElement.lang || 'fr').slice(0, 2).toLowerCase();
            compteur.textContent = TEXTES[langue] || TEXTES.fr;
            compteur.classList.remove('text-muted');
            lien.classList.add('lp-avis-invite');
        }
        // Dans tous les cas, le clic déplie la rubrique des avis (repliée par défaut).
        lien.addEventListener('click', function () {
            var contenu = document.getElementById('o_product_page_reviews_content');
            var titre = document.querySelector('a.o_product_page_reviews_title');
            if (contenu && !contenu.classList.contains('show') && titre) {
                titre.click();
            }
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
}());

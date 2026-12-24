/** @odoo-module **/
import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

// Corrige le data-limit=0 de la barre de recherche (sidebar Pool Store),
// qui désactive l'autocomplétion. On remet une limite avant l'init d'Odoo.
// Dirige aussi la recherche vers la boutique (produits) plutôt que vers la
// recherche générale du site, beaucoup plus lente.
export class SearchLimitFix extends Interaction {
    static selector = ".o_searchbar_form input[name='search']";

    setup() {
        if (document.documentElement.dataset.websiteId !== "6") {
            return;
        }
        const lim = this.el.getAttribute("data-limit");
        if (!lim || parseInt(lim, 10) < 1) {
            this.el.setAttribute("data-limit", "5");
        }
        // La barre de recherche du Pool Store cherche dans la boutique, pas dans
        // tout le site : la recherche générale (/website/search, type "all")
        // interroge pages, catégories et produits à chaque frappe et à chaque
        // validation, et répond 3 à 4 fois plus lentement que /shop?search=.
        this.el.setAttribute("data-search-type", "products");
        const form = this.el.closest("form");
        if (form) {
            const action = form.getAttribute("action") || "";
            if (action.indexOf("/website/search") !== -1) {
                form.setAttribute("action", action.replace("/website/search", "/shop"));
            }
        }
    }
}

registry.category("public.interactions").add("lolirine_pool_motion.search_limit_fix", SearchLimitFix);

/** @odoo-module **/

/*
 * Pose le cookie technique « lp_visiteur » : il indique au serveur que la page
 * est ouverte dans un vrai navigateur. Les recherches, tris et filtres de la
 * boutique sont servis directement aux visiteurs qui le portent ; les robots,
 * qui n'exécutent pas ce script, reçoivent une page légère
 * (controllers/shop_category_filter.py). Aucune donnée personnelle.
 */
if (
    document.documentElement.dataset.websiteId === "6" &&
    document.cookie.indexOf("lp_visiteur=1") === -1
) {
    document.cookie = "lp_visiteur=1;path=/;max-age=31536000;SameSite=Lax";
}

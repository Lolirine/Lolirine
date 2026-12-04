/**
 * Lolirine - Vérification des adresses e-mail sur le site.
 * - champs marqués data-lr-email (et les champs e-mail des formulaires garde-meuble) :
 *   adresse mal formée refusée, faute de frappe courante signalée avec la correction proposée
 * - champs marqués data-lr-email-confirm="<nom du champ>" : doivent être identiques au champ visé
 * Le contrôle est refait côté serveur (lolirine_email_check/tools.py).
 */
(function () {
    'use strict';

    var MOTIF = /^[A-Za-z0-9!#$%&'*+\/=?^_`{|}~-]+(\.[A-Za-z0-9!#$%&'*+\/=?^_`{|}~-]+)*@([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}$/;
    var FAUTES_DOMAINE = {
        'gmial.com': 'gmail.com', 'gmai.com': 'gmail.com', 'gamil.com': 'gmail.com', 'gmal.com': 'gmail.com',
        'gnail.com': 'gmail.com', 'gmaill.com': 'gmail.com', 'gmail.co': 'gmail.com', 'gmail.cm': 'gmail.com',
        'gmail.be': 'gmail.com', 'gmail.om': 'gmail.com', 'gmail.comm': 'gmail.com', 'gmaul.com': 'gmail.com',
        'hotmial.com': 'hotmail.com', 'hotmal.com': 'hotmail.com', 'hotmai.com': 'hotmail.com',
        'hotmil.com': 'hotmail.com', 'hotamil.com': 'hotmail.com', 'hotmail.co': 'hotmail.com',
        'hotmial.be': 'hotmail.be', 'hotmal.be': 'hotmail.be', 'hotmai.be': 'hotmail.be',
        'hotmial.fr': 'hotmail.fr', 'hotmal.fr': 'hotmail.fr',
        'outlok.com': 'outlook.com', 'outloo.com': 'outlook.com', 'outlook.co': 'outlook.com',
        'outlok.be': 'outlook.be', 'outlok.fr': 'outlook.fr',
        'yaho.fr': 'yahoo.fr', 'yahou.fr': 'yahoo.fr', 'yaho.com': 'yahoo.com', 'yahooo.fr': 'yahoo.fr',
        'iclod.com': 'icloud.com', 'icoud.com': 'icloud.com', 'icloud.co': 'icloud.com',
        'skynet.bee': 'skynet.be', 'skynett.be': 'skynet.be', 'telenet.bee': 'telenet.be',
        'proximus.bee': 'proximus.be', 'voo.bee': 'voo.be'
    };
    var FAUTES_EXTENSION = {'con': 'com', 'cmo': 'com', 'ocm': 'com', 'comm': 'com', 'vom': 'com',
                            'xom': 'com', 'coml': 'com', 'bee': 'be', 'frr': 'fr'};
    // Champs e-mail des formulaires garde-meuble (contact / réservation / devis, liste d'attente)
    var SELECTEURS = '[data-lr-email], #lolirine_contact_form input[name="email"], form[action="/storage/waitlist/submit"] input[name="email"]';

    function suggestion(email) {
        if ((email.match(/@/g) || []).length !== 1) { return null; }
        var i = email.lastIndexOf('@'), local = email.slice(0, i), domaine = email.slice(i + 1).toLowerCase();
        if (FAUTES_DOMAINE[domaine]) { return local + '@' + FAUTES_DOMAINE[domaine]; }
        var p = domaine.lastIndexOf('.');
        if (p > 0 && FAUTES_EXTENSION[domaine.slice(p + 1)]) {
            return local + '@' + domaine.slice(0, p) + '.' + FAUTES_EXTENSION[domaine.slice(p + 1)];
        }
        return null;
    }

    function probleme(email) {
        if (!email) { return null; }
        if ((email.match(/@/g) || []).length !== 1 || email.indexOf('..') >= 0 || !MOTIF.test(email)) {
            return {texte: "Adresse e-mail non valide : une seule @, pas d'espace ni d'accent (ex. jean.dupont@gmail.com)."};
        }
        var s = suggestion(email);
        return s ? {texte: 'Faute de frappe ? Vouliez-vous dire ', correction: s} : null;
    }

    function zoneMessage(champ) {
        var id = 'lr_email_msg_' + (champ.name || champ.id);
        var zone = document.getElementById(id);
        if (!zone) {
            zone = document.createElement('div');
            zone.id = id;
            zone.className = 'invalid-feedback d-block';
            var parent = champ.closest('.input-group') || champ;
            parent.parentNode.insertBefore(zone, parent.nextSibling);
        }
        return zone;
    }

    function afficher(champ, souci) {
        var zone = zoneMessage(champ);
        zone.textContent = '';
        if (!souci) {
            champ.classList.remove('is-invalid');
            champ.setCustomValidity('');
            return true;
        }
        champ.classList.add('is-invalid');
        zone.appendChild(document.createTextNode(souci.texte));
        if (souci.correction) {
            var lien = document.createElement('a');
            lien.href = '#';
            lien.textContent = souci.correction;
            lien.addEventListener('click', function (ev) {
                ev.preventDefault();
                champ.value = souci.correction;
                champ.dispatchEvent(new Event('change', {bubbles: true}));
                verifier(champ);
            });
            zone.appendChild(lien);
            zone.appendChild(document.createTextNode(' ?'));
        }
        champ.setCustomValidity(souci.texte);
        return false;
    }

    function verifier(champ) {
        var valeur = (champ.value || '').trim();
        var cible = champ.getAttribute('data-lr-email-confirm');
        if (cible) {
            var form = champ.form;
            var original = form && form.querySelector('[name="' + cible + '"]');
            var ok = !valeur || !original || valeur.toLowerCase() === (original.value || '').trim().toLowerCase();
            return afficher(champ, ok ? null : {texte: 'Les deux adresses e-mail ne correspondent pas.'});
        }
        // l'adresse a changé : la confirmation qui la vise est revérifiée
        if (champ.form && champ.name) {
            var conf = champ.form.querySelector('[data-lr-email-confirm="' + champ.name + '"]');
            if (conf && conf.value) { verifier(conf); }
        }
        return afficher(champ, probleme(valeur));
    }

    function brancher() {
        var champs = document.querySelectorAll(SELECTEURS + ', [data-lr-email-confirm]');
        champs.forEach(function (champ) {
            if (champ.dataset.lrEmailBranche) { return; }
            champ.dataset.lrEmailBranche = '1';
            champ.addEventListener('blur', function () { verifier(champ); });
            champ.addEventListener('input', function () {
                if (champ.classList.contains('is-invalid')) { verifier(champ); }
            });
            if (champ.form && !champ.form.dataset.lrEmailForm) {
                champ.form.dataset.lrEmailForm = '1';
                champ.form.addEventListener('submit', function (ev) {
                    var bons = true;
                    champ.form.querySelectorAll(SELECTEURS + ', [data-lr-email-confirm]').forEach(function (c) {
                        if (!verifier(c)) { bons = false; }
                    });
                    if (!bons) {
                        ev.preventDefault();
                        ev.stopImmediatePropagation();
                        var premier = champ.form.querySelector('.is-invalid');
                        if (premier) { premier.focus(); premier.scrollIntoView({behavior: 'smooth', block: 'center'}); }
                    }
                }, true);
            }
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', brancher);
    } else {
        brancher();
    }
})();

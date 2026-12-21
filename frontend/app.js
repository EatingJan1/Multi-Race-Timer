/**
 * app.js – Haupteinstiegspunkt für Race Timer High-Performance
 * index.html lädt nur die öffentlichen Module:
 *   js/config.js -> js/state.js -> js/utils.js -> js/api.js -> js/loader.js ->
 *   js/auth.js -> js/landing.js -> app.js
 * Die Admin-Module (table, timer, designer, export, users) und die externen
 * Bibliotheken lädt js/loader.js erst bei Bedarf (enterAdminApp / loadLib).
 */

// Drucken im Browser abfangen und an MRT-Druckmenü übergeben
document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === 'p' || e.keyCode === 80)) {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (typeof openExportMenu === 'function') openExportMenu();
        return false;
    }
}, true);

window.onbeforeprint = (e) => {
    e.preventDefault();
    return false;
};

// Aktive Section Klick-Handler
const activeSectionEl = document.getElementById('activeSection');
if (activeSectionEl) {
    activeSectionEl.addEventListener('click', () => {
        if (typeof handleMainAction === 'function') handleMainAction();
    });
}


// Globale Handler für onclick="..." setzen die Module selbst (window.openEditModal usw.).

/**
 * Haupt-Initialisierung
 */
async function init() {
    const landingPageEl      = document.getElementById('landingPage');
    const adminAppEl         = document.getElementById('adminApp');
    const registrationPageEl = document.getElementById('registrationPage');

    if (!landingPageEl && !adminAppEl && !registrationPageEl) return;

    // Kiosk-Modus Parameter auswerten (?k=...&y=...)
    const params = new URLSearchParams(window.location.search);
    const kioskParam = params.get('k');
    const key = params.get('y');

    if (kioskParam && key) {
        try {
            const raceName = atob(kioskParam);
            const res = await fetch(`${PUBLIC_BASE}/kiosk/register/${encodeURIComponent(raceName)}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ 'SECKEY': key }),
                credentials: 'include'
            });

            if (res.ok) {
                const race = await res.json();
                const settings = race?.Race?.settings || {};
                const race_temp = { settings, name: raceName };
                await openRegistration(race_temp, false, true);
                return;
            }
        } catch (e) {
            console.error('Kiosk boot failed', e);
        }
    }

    const isLoggedIn = await checkAuthStatus();
    if (isLoggedIn) {
        await enterAdminApp();   // lädt Admin-Module, rendert Spalten-Konfiguration, startet Polling
    } else {
        await showLandingPage();
    }

    const publicTagFilterEl = document.getElementById('publicTagFilter');
    if (publicTagFilterEl) {
        publicTagFilterEl.onchange = renderPublicResults;
    }
    document.getElementsByName('rankingMethod').forEach(r => {
        r.onchange = renderPublicResults;
    });
}

// App starten
init();

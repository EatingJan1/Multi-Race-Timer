/**
 * js/loader.js – Nachladen bei Bedarf
 *
 * Externe Bibliotheken (Excel, PDF, Unterschrift) und die Admin-Module werden
 * nicht mehr beim Seitenaufruf geladen, sondern erst, wenn sie gebraucht werden.
 * Besucher der öffentlichen Seiten laden so nur config/state/utils/api/auth/landing.
 */

// integrity (SRI): der Browser führt die Datei nur aus, wenn ihr Inhalt exakt diesem Hash
// entspricht – ein manipuliertes CDN kann so keinen fremden Code einschleusen.
// Bei einem Versionswechsel den Hash neu berechnen:
//   curl -s <URL> | openssl dgst -sha384 -binary | openssl base64 -A
const LIBS = {
    xlsx: {
        // SheetJS gibt es ab 0.19 nur noch über das eigene CDN (npm-Paket 0.18.5 hat bekannte Lücken)
        src: 'https://cdn.sheetjs.com/xlsx-0.20.3/package/dist/xlsx.full.min.js',
        integrity: 'sha384-EnyY0/GSHQGSxSgMwaIPzSESbqoOLSexfnSMN2AP+39Ckmn92stwABZynq1JyzdT',
        global: 'XLSX',
    },
    pdfjs: {
        src: 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js',
        integrity: 'sha384-/1qUCSGwTur9vjf/z9lmu/eCUYbpOTgSjmpbMQZ1/CtX2v/WcAIKqRv+U1DUCG6e',
        global: 'pdfjsLib',
        // Der Worker wird ebenfalls mit SRI geladen. Ist window.pdfjsWorker vorhanden, nutzt
        // pdf.js ihn direkt im Hauptthread, statt die Datei ungeprüft selbst nachzuladen.
        preload: [{
            src: 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js',
            integrity: 'sha384-SnzOobpRMLXZ52iJvZm/C0fYw0OQemTXzTjIsdsfMcrCtCEe9qgzxTd3RSklO5x2',
        }],
    },
    pdflib: {
        src: 'https://cdn.jsdelivr.net/npm/pdf-lib@1.17.1/dist/pdf-lib.min.js',
        integrity: 'sha384-weMABwrltA6jWR8DDe9Jp5blk+tZQh7ugpCsF3JwSA53WZM9/14PjS5LAJNHNjAI',
        global: 'PDFLib',
    },
    qrcode: {
        src: 'https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js',
        integrity: 'sha384-3zSEDfvllQohrq0PHL1fOXJuC/jSOO34H46t6UQfobFOmxE5BpjjaIJY5F2/bMnU',
        global: 'QRCode',
    },
    signaturepad: {
        src: 'https://cdn.jsdelivr.net/npm/signature_pad@4.1.7/dist/signature_pad.umd.min.js',
        integrity: 'sha384-dPowQo9uxJU703klzvnG+vzLHQDNmO/zREXw6BhCMupB54CE70wj6SWOGVPySK3s',
        global: 'SignaturePad',
    },
};

// Reihenfolge wie früher in index.html – die Module teilen sich den globalen Scope.
const ADMIN_SCRIPTS = [
    'js/table.js',
    'js/timer.js',
    'js/designer.js',
    'js/export.js',
    'js/users.js',
];

const _scriptPromises = {};

/**
 * Lädt ein klassisches Skript genau einmal. async=false: mehrere gleichzeitig
 * angehängte Skripte laden parallel, werden aber in Einfügereihenfolge ausgeführt.
 */
function loadScript(src, integrity) {
    if (!_scriptPromises[src]) {
        _scriptPromises[src] = new Promise((resolve, reject) => {
            const script = document.createElement('script');
            if (integrity) {
                script.integrity   = integrity;
                script.crossOrigin = 'anonymous';
            }
            script.src   = src;
            script.async = false;
            script.onload  = () => resolve();
            script.onerror = () => {
                delete _scriptPromises[src];
                script.remove();
                reject(new Error(`Skript konnte nicht geladen werden: ${src}`));
            };
            document.head.appendChild(script);
        });
    }
    return _scriptPromises[src];
}

/** Externe Bibliothek laden (falls noch nicht vorhanden) und ihr globales Objekt liefern. */
async function loadLib(name) {
    const lib = LIBS[name];
    if (!lib) throw new Error(`Unbekannte Bibliothek: ${name}`);
    if (!window[lib.global]) {
        await Promise.all([
            ...(lib.preload || []).map(p => loadScript(p.src, p.integrity)),
            loadScript(lib.src, lib.integrity),
        ]);
        if (lib.init && !lib._initialized) { lib.init(); lib._initialized = true; }
    }
    return window[lib.global];
}

let _adminModulesPromise = null;

/** Admin-Module laden und einmalig initialisieren (Spalten-Konfiguration, Polling). */
function loadAdminModules() {
    if (!_adminModulesPromise) {
        _adminModulesPromise = Promise.all(ADMIN_SCRIPTS.map(src => loadScript(src)))
            .then(() => {
                if (typeof renderColumnConfig === 'function') renderColumnConfig();
                if (typeof startPolling === 'function') startPolling();
            })
            .catch(err => {
                _adminModulesPromise = null;
                throw err;
            });
    }
    return _adminModulesPromise;
}

/** Ersatz für den direkten Aufruf von showAdminApp(): lädt zuerst die Admin-Module. */
async function enterAdminApp() {
    try {
        await loadAdminModules();
    } catch (err) {
        console.error(err);
        showToast('Admin-Bereich konnte nicht geladen werden. Bitte Verbindung prüfen und neu laden.', 'error');
        return;
    }
    await showAdminApp();
}

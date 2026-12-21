/**
 * js/loader.js – Nachladen bei Bedarf
 *
 * Externe Bibliotheken (Excel, PDF, Unterschrift) und die Admin-Module werden
 * nicht mehr beim Seitenaufruf geladen, sondern erst, wenn sie gebraucht werden.
 * Besucher der öffentlichen Seiten laden so nur config/state/utils/api/auth/landing.
 */

const LIBS = {
    xlsx: {
        src: 'https://cdn.jsdelivr.net/npm/xlsx@0.18.5/dist/xlsx.full.min.js',
        global: 'XLSX',
    },
    pdfjs: {
        src: 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js',
        global: 'pdfjsLib',
        init: () => {
            pdfjsLib.GlobalWorkerOptions.workerSrc =
                'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js';
        },
    },
    pdflib: {
        src: 'https://cdn.jsdelivr.net/npm/pdf-lib@1.17.1/dist/pdf-lib.min.js',
        global: 'PDFLib',
    },
    qrcode: {
        src: 'https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js',
        global: 'QRCode',
    },
    signaturepad: {
        src: 'https://cdn.jsdelivr.net/npm/signature_pad@4.1.7/dist/signature_pad.umd.min.js',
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
function loadScript(src) {
    if (!_scriptPromises[src]) {
        _scriptPromises[src] = new Promise((resolve, reject) => {
            const script = document.createElement('script');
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
        await loadScript(lib.src);
        if (lib.init && !lib._initialized) { lib.init(); lib._initialized = true; }
    }
    return window[lib.global];
}

let _adminModulesPromise = null;

/** Admin-Module laden und einmalig initialisieren (Spalten-Konfiguration, Polling). */
function loadAdminModules() {
    if (!_adminModulesPromise) {
        _adminModulesPromise = Promise.all(ADMIN_SCRIPTS.map(loadScript))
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

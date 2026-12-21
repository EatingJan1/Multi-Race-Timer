/**
 * js/api.js – Zentraler fetch-Wrapper für alle API-Calls
 */

// options.headers: zusätzliche Header; options.onResponse(res): z. B. um den ETag zu lesen.
// Antwortet der Server 304 (Not Modified), liefert apiCall API_NOT_MODIFIED.
const API_NOT_MODIFIED = Symbol('not-modified');

async function apiCall(endpoint, method, body = null, base = API_BASE, options = {}) {
    const backendError = document.getElementById('backendError');
    const loginModal   = document.getElementById('loginModal');
    const adminApp     = document.getElementById('adminApp');
    const loginUser    = document.getElementById('loginUser');

    try {
        const res = await fetch(`${base}${endpoint}`, {
            method,
            headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
            body: body ? JSON.stringify(body) : null,
            credentials: 'include',
            ...(options.headers ? { cache: 'no-store' } : {}),
        });

        if (backendError) backendError.style.display = 'none';

        if (res.status === 401) {
            if (adminApp && adminApp.style.display === 'block' &&
                loginModal && loginModal.style.display !== 'flex') {
                loginModal.style.display = 'flex';
                if (loginUser) loginUser.focus();
            }
            throw new Error('Unauthorized');
        }

        if (!res.ok) {
            const apiErr = new Error('API Error');
            apiErr.status = res.status;
            throw apiErr;
        }
        if (options.onResponse) options.onResponse(res);
        if (res.status === 304) return API_NOT_MODIFIED;
        if (res.status === 204) return null;

        return await res.json();
    } catch (err) {
        if (err.message === 'Unauthorized') throw err;
        if (backendError) backendError.style.display = 'block';
        throw err;
    }
}

# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Multi-Race-Timer: webbasierte Zeitnehmung für Sportveranstaltungen. Backend FastAPI + SQLite, Frontend reines HTML/JS (kein Build-Schritt). UI-Texte, Kommentare und Wiki sind auf Deutsch.

## Befehle

```bash
./start.sh                      # Lokal: legt venv (uv, Python 3.14) an, Backend :5002 (uvicorn --reload), Frontend :8000 (http.server)
docker compose up -d --build    # Produktion: nginx-Frontend auf :80, API unter /api/ → backend:5002
```

Tests (aus `backend/`, mit pytest + httpx im venv):

```bash
cd backend && ../venv/bin/python -m pytest -q                       # alle
cd backend && ../venv/bin/python -m pytest -q test_smoke.py -k login  # einzelner Test
```

- `test_security.py`: Unit-Tests für DB-Layer, Hashing, Sanitizer. Schreibt nach `var/`/`data/` im **aktuellen** Ordner – aus `backend/` gestartet also nach `backend/var/`.
- `test_smoke.py`: End-to-End über `TestClient`, läuft in einem `tmp_path`-Arbeitsverzeichnis (eigene `var/`, `data/`).
- `conftest.py` setzt `SECRET_KEY` und `MAX_CONTENT_LENGTH`, bevor eine Testdatei `config.py` importiert (config liest Env nur einmal). Prozessweite Zustände wie `db.races._race_store_initialized` müssen beim Ordnerwechsel im Test zurückgesetzt werden.

CI (`.github/workflows/ci.yml`, Python 3.14): `compileall`, `flake8 --select=E9,F63,F7,F82`, pytest (in einem Temp-Ordner), `pip-audit` (schlägt bei bekannten Lücken fehl), `node --check` für alle Frontend-Skripte und Testbuild beider Docker-Images. Dependabot ist bewusst abgeschaltet.

## Architektur

### Backend (`backend/`)

- `app.py` baut die FastAPI-App, hängt drei Router ein (`routes/race.py` → `/race/*`, `routes/auth.py` → `/auth/*`, `routes/public.py` → `/public/*`) und die Middleware-Kette SecurityHeaders → CORS → BodySizeLimit → Session. Swagger-UI liegt auf `/` (abschaltbar mit `DISABLE_SWAGGER_DOC`).
- Fehler werden immer als `{"message": ...}` zurückgegeben (Altlast aus Flask-RESTX, das Frontend liest `.message`). Fehler mit `config.abort(status, msg)` werfen, nicht mit eigenen Responses.
- `config.py` liest alle Env-Variablen **beim Import** (z. B. `SECRET_KEY`; in Produktion/Docker bricht der Start ohne ihn ab) und legt `data/`, `var/` relativ zum **CWD** an. Deshalb läuft uvicorn mit `--app-dir backend` aus dem Repo-Root, und die Tests wechseln vor dem Import ins Temp-Verzeichnis.
- Persistenz: `db/users.py` → `var/users.db`, `db/races.py` → `var/races.db` (Tabellen `races` mit JSON-`settings`, `participants`, `pdf_templates`). Beim ersten Zugriff werden alte `var/users.json` bzw. `data/*.json` automatisch nach SQLite migriert. Signierte Anmelde-PDFs liegen als Dateien in `data/signed/<Rennen>/`.
- `settings.form_config` (HTML aus dem Formular-Designer, öffentlich per `innerHTML` angezeigt) wird beim Speichern und Laden mit `nh3` gefiltert (`sanitize_form_config` in `sanitize.py`). Neue Designer-Elemente, Attribute oder CSS-Eigenschaften müssen dort freigegeben werden, sonst verschwinden sie.
- Teilnehmerliste: `GET /race/{name}/people` liest nur `participants` (`db.races.load_people`, inkl. `updated_at`), nicht die Einstellungen. `PUT …/people?since=<neuestes updated_at beim Laden>` ersetzt die Liste, übernimmt aber Start/Stop anderer Geräte und neue Anmeldungen seit `since` (`_merge_concurrent_changes`); ohne `since` (Import) wird komplett ersetzt. Im Frontend daher immer `savePeopleList()` statt eines eigenen PUT. Das GET liefert einen ETag; `fetchParticipants()` schickt `If-None-Match` und bekommt ohne Änderung `304` (`apiCall` gibt dann `API_NOT_MODIFIED` zurück).
- Pro Request wird nur der eingeloggte Benutzer geladen (`db.users.load_user`), nicht alle.
- Bewusst **ein** uvicorn-Worker: der Rate-Limiter (`security.rate_limiter`) liegt im Prozessspeicher.
- Self-Update (`/auth/update/*`, `config.perform_self_update`) checkt das neueste GitHub-Release per `git checkout` aus; nur ohne Docker aktiv (`DISABLE_SELF_UPDATE`/`.dockerenv`). `update_frontend_check.py` prüft vorher das Frontend-Verzeichnis.

### Rechte-Modell

Session-Cookie (Starlette `SessionMiddleware`, signiert mit `SECRET_KEY`), angelegt über `security.start_session`; es enthält einen Fingerabdruck des Passwort-Hashes (`pwv`), dadurch werden bei jeder Passwortänderung alle anderen Sitzungen ungültig. Pro Benutzer `permissions` (global) und `race_access` (pro Rennen); erlaubte Schlüssel stehen in `config.ALLOWED_PERMISSION_KEYS` und müssen mit `GLOBAL_PERM_KEYS` in `frontend/js/config.js` übereinstimmen. `security.permission_required(perm)` liest `race_name` aus dem Pfad (bereinigt mit `sanitize_race_name`, wie in der DB): Admins dürfen alles; mit `can_see_all` gilt die globale Berechtigung, außer `race_access[race]` überschreibt sie; ohne `can_see_all` braucht es einen Eintrag in `race_access`. Die Regel steckt in `sanitize.effective_race_permission`. Manager (`can_manage_users`) können keine Admins bearbeiten und keine Rechte vergeben, die sie selbst nicht haben – global wie pro Rennen (`sanitize_permissions_dict`, `sanitize_race_access_dict`).

### Renn-Status (`settings.displaytype`)

`preparation`, `open`, `kiosk`, `registration_stop`, `hidden`, `finished` (`public` ist ebenfalls erlaubt; Unbekanntes wird zu `hidden`). Davon hängt ab, was `/public/*` liefert: `hidden`/`preparation` sind für Besucher ohne Login gesperrt (404), `hidden`/`preparation`/`kiosk` erscheinen nicht in `/public/races`; Teilnehmernamen liefert `/public/*` ohne Login nur bei `finished`/`public` (Kiosk über den Key); `kiosk` braucht den Kiosk-Key (`settings.key`, erzeugt über `/race/{name}/genkey`, per `?key=`, `X-Kiosk-Key`-Header oder im Body); Ergebnisse nur bei `finished`. `settings.key` darf nie in öffentlichen Antworten auftauchen.

### Frontend (`frontend/`)

- Kein Bundler und keine ES-Module, alles teilt sich den globalen Scope. `index.html` lädt nur die öffentlichen Skripte (`js/config.js` → `state.js` → `utils.js` → `api.js` → `loader.js` → `auth.js` → `landing.js` → `app.js`).
- `js/loader.js` lädt den Rest bei Bedarf:
  - **Admin-Module** (`ADMIN_SCRIPTS`: table, timer, designer, export, users) über `enterAdminApp()` nach dem Login (vorgeladen beim Öffnen des Login-Fensters). Nie `showAdminApp()` direkt aus öffentlichem Code aufrufen – es existiert erst nach dem Laden. Code, den öffentliche Seiten brauchen (z. B. `hideAllViews`), gehört in `utils.js`/`landing.js`, nicht in ein Admin-Modul.
  - **Externe Bibliotheken** (`LIBS`: xlsx, pdfjs, pdflib, signaturepad, qrcode) über `await loadLib('<name>')` direkt vor der Nutzung. Kein `<script>` für sie in `index.html` eintragen.
  - Zeitstempel für Start/Stopp und Live-Timer immer mit `serverNow()` (`utils.js`), nicht `Date.now()`/`new Date()`: `syncClock()` misst den Versatz zur Serverzeit (`GET /public/time`), beim Polling-Start und alle 5 min. Der Countdown-Start rechnet die Startzeit aus der Wiedergabeposition des Starttons (`START_AUDIO_GO_SEC` = Beginn des „Go“-Tons in der MP3, gemessen mit ffmpeg; bei neuer Audiodatei neu messen).
Im Frontend daher immer `savePeopleList()` statt eines eigenen PUT. Das GET liefert einen ETag; `fetchParticipants()` schickt `If-None-Match` und bekommt ohne Änderung `304` (`apiCall` gibt dann `API_NOT_MODIFIED` zurück).: alle 2 s Teilnehmer, alle 10 s die Rennliste, pausiert bei `document.hidden`. `fetchParticipants()` zeichnet nur neu, wenn sich die Daten geändert haben (`participantsSnapshot`); wer lokal `participants` ändert, ruft `renderTable()` selbst auf. Live-Timer laufen per `requestAnimationFrame` (`refreshLiveTimers()` nach jedem Rendern).
  - Nachgeladene Skripte laufen nach `DOMContentLoaded` – dort keine `DOMContentLoaded`-Listener verwenden (betrifft z. B. das noch nicht eingebundene `js/bib.js`).
- `js/config.js` wählt die API-Basis: auf Port 8000/5002 direkt `:5002`, sonst `/api` (nginx-Proxy).
- Externe Bibliotheken kommen per CDN (iconify fest, der Rest über `loader.js`), jede mit festem SRI-Hash (`integrity`); bei einem Versionswechsel den Hash neu berechnen (Befehl steht in `loader.js`), sonst lädt der Browser die Datei nicht. Neue CDN-Hosts (auch für `fetch`) müssen in die CSP in `frontend/nginx.conf`; die CSP erlaubt kein `unsafe-inline`/`unsafe-eval` für Skripte, also keine Inline-Handler (`onclick="…"`) oder `<script>`-Blöcke im HTML.
- In `nginx.conf` kein `add_header` in `location`-Blöcken: nginx vererbt sonst die Sicherheits-Header (CSP, HSTS, …) dorthin nicht. Caching per `expires`.
- CSS liegt in `css/*.css` und wird per einzelnen `<link>`-Tags eingebunden (parallel): `index.html` alle, `impressum.html`/`datenschutz.html` nur variables/base/layout/components/modals. `style.css` (@import-Sammeldatei) wird von den eigenen Seiten nicht mehr benutzt. Farben in `css/variables.css`.
- `frontend/Dockerfile` kopiert Dateien per Glob-Muster (`*.html`, `*.js`, `*.png`, …) – neue Dateitypen im Frontend-Root dort ergänzen.

## Doku

Benutzer- und Hoster-Doku liegt im GitHub-Wiki (lokal: `../Multi-Race-Timer.wiki`), nicht im Repo. Bei Änderungen an Env-Variablen, Endpunkten, Rechten oder Bedienung das Wiki mitziehen.

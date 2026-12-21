"""
Smoke-Tests für die FastAPI-Migration.  Ausführen im Ordner backend/:

    pip install pytest httpx
    pytest -q

Die Tests laufen in einem temporären Arbeitsverzeichnis (eigene var/ und data/),
berühren also keine echten Daten. Sie nutzen deine db/users.py und db/races.py.
"""
import io
import os
import sys

import pytest

BACKEND_DIR = os.path.abspath(os.path.dirname(__file__))
PDF = b'%PDF-1.4\n%fake\n'
ORIGIN = 'http://localhost'


@pytest.fixture(scope='module')
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('mrt')
    old_cwd = os.getcwd()
    os.chdir(tmp)
    # config.py legt diese Ordner nur beim ersten Import an. Wurde es schon von einem
    # anderen Test (z. B. test_security.py) in einem anderen Ordner importiert, fehlen sie hier.
    for d in ('var', os.path.join('data', 'signed'), os.path.join('data', 'templates')):
        os.makedirs(d, exist_ok=True)
    os.environ.update({
        'SECRET_KEY': 'test-secret-key-0123456789abcdef0123456789abcdef',
        'MAX_CONTENT_LENGTH': '300000',
    })
    sys.path.insert(0, BACKEND_DIR)

    from fastapi.testclient import TestClient
    from db.users import hash_password, save_users
    import db.races
    # Tabellen im neuen Temp-Ordner anlegen lassen, auch wenn ein anderer Test
    # den Race-Store schon (in einem anderen Ordner) initialisiert hat.
    db.races._race_store_initialized = False
    import app as app_module
    from security import rate_limiter

    save_users({
        'admin': {'password': hash_password('adminpass1'), 'permissions': {'is_admin': True}, 'race_access': {}},
        'timer': {'password': hash_password('timerpass1'), 'permissions': {},
                  'race_access': {'R1': {'can_start': True}}},
        'manager': {'password': hash_password('managerpass1'),
                    'permissions': {'can_manage_users': True, 'can_see_all': True}, 'race_access': {}},
    })

    def login(user, password):
        rate_limiter._hits.clear()
        rate_limiter._failures.clear()
        c = TestClient(app_module.app)
        r = c.post('/auth/login', json={'username': user, 'password': password})
        assert r.status_code == 200, r.text
        return c

    yield {'app': app_module.app, 'TestClient': TestClient, 'login': login, 'limiter': rate_limiter}
    os.chdir(old_cwd)


@pytest.fixture(scope='module')
def admin(env):
    c = env['login']('admin', 'adminpass1')
    people = [{'id': '1', 'name': 'Anna', 'start_number': 1, 'tags': ['W']},
              {'id': '2', 'name': 'Ben', 'start_number': 2, 'tags': []}]
    r = c.put('/race/R1/full', json={'people': people, 'settings': {'displaytype': 'public'}})
    assert r.status_code == 201, r.text
    return c


# --------------------------------------------------------------------------- Auth

def test_requires_login_and_error_format(env):
    c = env['TestClient'](env['app'])
    r = c.get('/race/list')
    assert r.status_code == 401
    assert r.json() == {'message': 'Authentication required'}


def test_login_status_logout(env):
    env['limiter']._hits.clear()
    c = env['TestClient'](env['app'])
    assert c.post('/auth/login', json={'username': 'admin', 'password': 'nope'}).status_code == 401
    assert c.post('/auth/login', json={'username': 'admin', 'password': 'adminpass1'}).status_code == 200
    st = c.get('/auth/status').json()
    assert st['logged_in'] is True and st['user'] == 'admin' and st['permissions']['is_admin']
    c.post('/auth/logout')
    assert c.get('/auth/status').json() == {'logged_in': False}


def test_invalid_body_gives_400_message(env):
    env['limiter']._hits.clear()
    c = env['TestClient'](env['app'])
    r = c.post('/auth/login', content='[1]', headers={'Content-Type': 'application/json'})
    assert r.status_code == 400 and 'message' in r.json()


def test_login_rate_limit(env):
    env['limiter']._hits.clear()
    env['limiter']._failures.clear()
    c = env['TestClient'](env['app'])
    codes = [c.post('/auth/login', json={'username': f'u{i}', 'password': 'x'}).status_code for i in range(22)]
    assert codes[:20] == [401] * 20 and codes[20] == 429


def test_account_lockout(env):
    env['limiter']._hits.clear()
    env['limiter']._failures.clear()
    c = env['TestClient'](env['app'])
    codes = [c.post('/auth/login', json={'username': 'admin', 'password': 'bad'}).status_code for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429


# --------------------------------------------------------------------------- Rennen

def test_people_marshalling_and_race_list(admin):
    assert admin.get('/race/list').json() == ['R1']
    people = admin.get('/race/R1/people').json()
    assert [p['name'] for p in people] == ['Anna', 'Ben']
    assert set(people[0]) == {'id', 'name', 'start_number', 'tags', 'start_time', 'end_time', 'duration', 'updated_at'}


def test_start_stop_flow(admin):
    assert admin.post('/race/R1/stop/1', json={'timestamp': '2026-01-01T10:00:10Z'}).status_code == 400
    r = admin.post('/race/R1/start/1', json={'timestamp': '2026-01-01T10:00:00Z'})
    assert r.status_code == 200 and r.json()['status'] == 'started'
    r = admin.post('/race/R1/stop/1', json={'timestamp': '2026-01-01T10:00:12.5Z'})
    assert r.json()['duration'] == 12.5
    assert admin.post('/race/R1/start/99', json={}).status_code == 404
    assert admin.post('/race/R1/start/2', json={'timestamp': 'quatsch'}).status_code == 400
    # ohne Body -> Serverzeit
    assert admin.post('/race/R1/start/2').status_code == 200


def test_export_csv(admin):
    r = admin.get('/race/R1/export')
    assert r.status_code == 200 and r.headers['content-type'].startswith('text/csv')
    assert 'R1_ergebnisse.csv' in r.headers['content-disposition']
    assert 'Anna' in r.text


def test_genkey_201_then_200(admin):
    first = admin.post('/race/R1/genkey')
    second = admin.post('/race/R1/genkey')
    assert first.status_code == 201 and second.status_code == 200
    assert first.json()['key'] == second.json()['key']


def test_template_upload_multipart_and_json(admin, env):
    r = admin.post('/race/R1/template', files={'file': ('t.pdf', io.BytesIO(PDF), 'application/pdf')})
    assert r.status_code == 200, r.text
    pub = env['TestClient'](env['app']).get('/public/template/R1')
    assert pub.status_code == 200 and pub.content == PDF
    import base64
    r = admin.post('/race/R1/template', json={'pdf': base64.b64encode(PDF).decode()})
    assert r.status_code == 200
    assert admin.post('/race/R1/template', json={'pdf': '!!!kein-base64'}).status_code == 400
    r = admin.post('/race/R1/template', files={'file': ('t.pdf', io.BytesIO(b'GIF89a'), 'application/pdf')})
    assert r.status_code == 400


# --------------------------------------------------------------------------- Rechte

def test_race_specific_permissions(env, admin):
    c = env['login']('timer', 'timerpass1')
    assert c.post('/race/R1/start/1', json={}).status_code == 200
    assert c.post('/race/R1/stop/1', json={}).status_code == 403           # kein can_stop
    assert c.post('/race/R2/start/1', json={}).status_code == 403          # kein Zugriff auf R2
    assert c.get('/auth/users').status_code == 403
    assert c.post('/auth/update/apply').status_code == 403                 # nur Admin


def test_manager_cannot_escalate(env, admin):
    c = env['login']('manager', 'managerpass1')
    r = c.post('/auth/users', json={'username': 'x1', 'password': 'password123',
                                    'permissions': {'is_admin': True}})
    assert r.status_code == 403
    r = c.post('/auth/users', json={'username': 'x2', 'password': 'password123',
                                    'permissions': {'can_start': True}})
    assert r.status_code == 403   # Manager besitzt can_start selbst nicht
    r = c.post('/auth/users', json={'username': 'x3', 'password': 'password123',
                                    'permissions': {'can_see_all': True}})
    assert r.status_code == 200


def test_deleted_user_loses_session(env, admin):
    c = env['login']('manager', 'managerpass1')
    assert c.post('/auth/users', json={'username': 'tmpuser', 'password': 'password123'}).status_code == 200
    t = env['login']('tmpuser', 'password123')
    assert t.get('/auth/status').json()['logged_in'] is True
    assert admin.delete('/auth/users/tmpuser').status_code == 200
    assert t.get('/auth/status').json() == {'logged_in': False}


# --------------------------------------------------------------------------- Öffentlich

def test_public_register_and_visibility(env, admin):
    env['limiter']._hits.clear()
    anon = env['TestClient'](env['app'])
    r = anon.post('/public/register/R1', json={'name': 'Clara', 'tags': ['X']})
    assert r.status_code == 201 and r.json()['start_number'] >= 100
    assert any(x['name'] == 'R1' for x in anon.get('/public/races').json())
    assert anon.get('/public/results/R1').status_code == 403               # nicht 'finished'
    assert anon.post('/public/register/R1', json={'name': ''}).status_code == 400
    admin.post('/race/Hidden/settings', json={'displaytype': 'hidden'})
    assert anon.get('/public/race/Hidden').status_code == 404
    assert admin.get('/public/race/Hidden').status_code == 200             # eingeloggt sichtbar


def test_public_register_pdf_checks(env, admin):
    import base64
    env['limiter']._hits.clear()
    anon = env['TestClient'](env['app'])
    ok = anon.post('/public/register/R1', json={'name': 'Dora', 'signed_pdf': base64.b64encode(PDF).decode()})
    assert ok.status_code == 201
    assert any(f.endswith('.pdf') for f in admin.get('/race/R1/pdfs').json())
    bad = anon.post('/public/register/R1', json={'name': 'Eve', 'signed_pdf': base64.b64encode(b'MZ..').decode()})
    assert bad.status_code == 400


def test_kiosk_key_handling(env, admin):
    key = admin.post('/race/R1/genkey').json()['key']
    admin.post('/race/Kiosk/settings', json={'displaytype': 'kiosk', 'key': key})
    anon = env['TestClient'](env['app'])
    assert anon.get('/public/race/Kiosk').status_code == 403
    assert anon.get(f'/public/race/Kiosk?key={key}').status_code == 200
    assert anon.get('/public/race/Kiosk', headers={'X-Kiosk-Key': key}).status_code == 200
    assert 'key' not in anon.get(f'/public/race/Kiosk?key={key}').json()['settings']
    assert anon.post('/public/kiosk/register/Kiosk', json={'SECKEY': 'äöü-nicht-ascii'}).status_code == 403
    assert anon.post('/public/kiosk/register/Kiosk', json={'SECKEY': key}).status_code == 200


# --------------------------------------------------------------------------- Middleware

def test_body_size_limit(env, admin):
    big = {'people': [], 'settings': {'blob': 'x' * 400_000}}
    r = admin.put('/race/Big/full', json=big)
    assert r.status_code == 413 and r.json() == {'message': 'Request body too large'}


def test_cors_and_security_headers(env):
    c = env['TestClient'](env['app'])
    pre = c.options('/auth/login', headers={'Origin': ORIGIN, 'Access-Control-Request-Method': 'POST',
                                            'Access-Control-Request-Headers': 'content-type'})
    assert pre.status_code == 200
    assert pre.headers['access-control-allow-origin'] == ORIGIN
    assert pre.headers['access-control-allow-credentials'] == 'true'
    r = c.get('/public/info', headers={'Origin': 'http://evil.example'})
    assert 'access-control-allow-origin' not in r.headers
    assert r.headers['x-content-type-options'] == 'nosniff' and r.headers['x-frame-options'] == 'DENY'
    assert r.json()['storage'] == 'sqlite'


def test_session_cookie_flags(env):
    env['limiter']._hits.clear()
    c = env['TestClient'](env['app'])
    r = c.post('/auth/login', json={'username': 'admin', 'password': 'adminpass1'})
    cookie = r.headers['set-cookie'].lower()
    assert 'httponly' in cookie and 'samesite=lax' in cookie


def test_swagger_docs_at_root(env):
    c = env['TestClient'](env['app'])
    assert c.get('/').status_code == 200
    assert '/race/{race_name}/start/{start_number}' in c.get('/openapi.json').json()['paths']


# --------------------------------------------------------------------------- Sicherheitslücken (Regression)

def _add_users(**users):
    from db.users import hash_password, load_users, save_users
    all_users = load_users()
    for name, (password, permissions, race_access) in users.items():
        all_users[name] = {'password': hash_password(password), 'permissions': permissions,
                           'race_access': race_access}
    save_users(all_users)


def test_form_config_html_is_sanitized(env, admin):
    _add_users(helper=('helperpass1', {'can_see_all': True, 'can_edit_settings': True}, {}))
    h = env['login']('helper', 'helperpass1')
    evil = {'content': '<img src=x onerror="alert(1)"><script>alert(2)</script>'
                       '<a href="javascript:alert(3)">x</a><svg onload=alert(4)></svg>'
                       '<input type="text" class="form-input-inline" data-field-name="Verein" placeholder="Verein">'
                       '<div class="form-line" contenteditable="false" style="height:2px"></div>'
                       '<img src="data:image/png;base64,AAAA">',
            'footer': '<b onclick="alert(5)">Fuß</b>', 'footerEnabled': True}
    r = h.post('/race/R1/settings', json={'displaytype': 'public', 'form_config': evil})
    assert r.status_code == 200, r.text

    pub = env['TestClient'](env['app']).get('/public/settings/R1').json()['form_config']
    html = pub['content'] + pub['footer']
    for bad in ('onerror', '<script', 'javascript:', '<svg', 'onload', 'onclick', 'src="x"'):
        assert bad not in html, bad
    # Was der Designer erzeugt, bleibt erhalten
    assert 'data-field-name="Verein"' in html
    assert 'class="form-line"' in html and 'style="height:2px"' in html
    assert 'src="data:image/png;base64,AAAA"' in html
    assert '<b>Fuß</b>' in pub['footer']


def test_form_config_stored_before_fix_is_sanitized_on_read(env, admin):
    import json
    from db.races import get_race_db_connection
    conn = get_race_db_connection()
    with conn:
        conn.execute("UPDATE races SET settings = ? WHERE name = 'R1'",
                     (json.dumps({'displaytype': 'public', 'form_config': {'content': '<img src=x onerror=alert(1)>'}}),))
    conn.close()
    content = env['TestClient'](env['app']).get('/public/settings/R1').json()['form_config']['content']
    assert 'onerror' not in content


def test_manager_cannot_grant_race_permissions_he_lacks(env, admin):
    _add_users(racemgr=('racemgrpass1', {'can_manage_users': True}, {'R1': {'can_see_all': True}}))
    m = env['login']('racemgr', 'racemgrpass1')
    r = m.post('/auth/users', json={'username': 'sock', 'password': 'sockpass123', 'permissions': {},
                                    'race_access': {'R1': {'can_see_all': True, 'can_edit_settings': True}}})
    assert r.status_code == 403
    r = m.post('/auth/users', json={'username': 'sock', 'password': 'sockpass123', 'permissions': {},
                                    'race_access': {'R1': {'is_admin': True}}})
    assert r.status_code == 403
    # Was er selbst hat, darf er weitergeben
    r = m.post('/auth/users', json={'username': 'sock', 'password': 'sockpass123', 'permissions': {},
                                    'race_access': {'R1': {'can_see_all': True, 'can_edit_settings': False}}})
    assert r.status_code == 200, r.text


def test_race_override_cannot_be_bypassed_by_name_variant(env, admin):
    _add_users(limited=('limitedpass1', {'can_see_all': True, 'can_start': True},
                        {'R1': {'can_see_all': True, 'can_start': False}}))
    c = env['login']('limited', 'limitedpass1')
    for name in ('R1', 'R1.', 'R1..', ' R1', 'R1%20', 'R!1'):
        r = c.post(f'/race/{name}/start/1')
        assert r.status_code == 403, (name, r.status_code)
    # Normalisierung gilt auch für Zugriffe ohne can_see_all
    r = env['login']('timer', 'timerpass1').post('/race/R1./start/2')
    assert r.status_code == 200, r.text


def test_lockout_is_per_client_ip_behind_proxy(env, admin, monkeypatch):
    import security
    monkeypatch.setattr(security, 'TRUST_PROXY_HEADERS', True)
    env['limiter']._hits.clear()
    env['limiter']._failures.clear()
    attacker = env['TestClient'](env['app'])
    for _ in range(6):
        attacker.post('/auth/login', json={'username': 'admin', 'password': 'falsch'},
                      headers={'X-Forwarded-For': '203.0.113.7'})
    r = attacker.post('/auth/login', json={'username': 'admin', 'password': 'adminpass1'},
                      headers={'X-Forwarded-For': '203.0.113.7'})
    assert r.status_code == 429
    # Ein gefälschter erster Eintrag hilft nicht: es zählt der von nginx angehängte letzte
    r = env['TestClient'](env['app']).post('/auth/login', json={'username': 'admin', 'password': 'adminpass1'},
                                           headers={'X-Forwarded-For': '198.51.100.1, 203.0.113.7'})
    assert r.status_code == 429
    r = env['TestClient'](env['app']).post('/auth/login', json={'username': 'admin', 'password': 'adminpass1'},
                                           headers={'X-Forwarded-For': '198.51.100.2'})
    assert r.status_code == 200, r.text


def test_docker_compose_trusts_nginx_proxy():
    compose = open(os.path.join(BACKEND_DIR, '..', 'docker-compose.yml'), encoding='utf-8').read()
    assert 'TRUST_PROXY_HEADERS=${TRUST_PROXY_HEADERS:-true}' in compose


def test_password_change_requires_current_password_and_ends_other_sessions(env, admin):
    _add_users(pwuser=('pwuserpass1', {'can_see_all': True}, {}))
    first = env['login']('pwuser', 'pwuserpass1')
    second = env['login']('pwuser', 'pwuserpass1')

    assert first.post('/auth/profile', json={'password': 'neuesPass123'}).status_code == 403
    assert first.post('/auth/profile', json={'current_password': 'falsch', 'password': 'neuesPass123'}).status_code == 403
    r = first.post('/auth/profile', json={'current_password': 'pwuserpass1', 'password': 'neuesPass123'})
    assert r.status_code == 200, r.text

    assert first.get('/auth/status').json()['logged_in'] is True      # diese Sitzung bleibt
    assert second.get('/auth/status').json()['logged_in'] is False    # andere Sitzung ist raus
    assert second.get('/race/list').status_code == 401
    env['login']('pwuser', 'neuesPass123')


def test_admin_password_reset_ends_users_sessions(env, admin):
    _add_users(resetme=('resetmepass1', {'can_see_all': True}, {}))
    victim = env['login']('resetme', 'resetmepass1')
    r = admin.post('/auth/users', json={'username': 'resetme', 'password': 'gesetztVomAdmin1',
                                        'permissions': {'can_see_all': True}, 'race_access': {}})
    assert r.status_code == 200, r.text
    assert victim.get('/auth/status').json()['logged_in'] is False


def test_profile_password_check_is_rate_limited(env, admin):
    _add_users(bruteme=('brutemepass1', {}, {}))
    c = env['login']('bruteme', 'brutemepass1')
    for _ in range(5):
        c.post('/auth/profile', json={'current_password': 'falsch', 'password': 'neuesPass123'})
    r = c.post('/auth/profile', json={'current_password': 'brutemepass1', 'password': 'neuesPass123'})
    assert r.status_code == 429


def test_private_races_and_names_not_public(env, admin):
    people = [{'id': '1', 'name': 'Geheim Gerda', 'start_number': 1}]
    for name, dt in (('Prep', 'preparation'), ('Offen', 'open'), ('Stopp', 'registration_stop'), ('Fertig', 'finished')):
        r = admin.put(f'/race/{name}/full', json={'people': people, 'settings': {'displaytype': dt}})
        assert r.status_code == 201, r.text
    admin.post('/race/Prep/template', files={'file': ('t.pdf', io.BytesIO(PDF), 'application/pdf')})

    anon = env['TestClient'](env['app'])
    names = [x['name'] for x in anon.get('/public/races').json()]
    assert 'Prep' not in names and 'Offen' in names
    assert anon.get('/public/race/Prep').status_code == 404
    assert anon.get('/public/settings/Prep').status_code == 404
    assert anon.get('/public/template/Prep').status_code == 404
    r = anon.post('/public/register/Prep', json={'name': 'X', 'signed_pdf': ''})
    assert r.status_code == 403

    # Namen nur, wenn das Rennen beendet ist
    assert anon.get('/public/race/Offen').json()['people'] == []
    assert anon.get('/public/race/Stopp').json()['people'] == []
    assert [p['name'] for p in anon.get('/public/race/Fertig').json()['people']] == ['Geheim Gerda']

    # Eingeloggt (Vorschau) weiterhin alles sichtbar
    assert admin.get('/public/settings/Prep').status_code == 200
    assert admin.get('/public/template/Prep').status_code == 200
    assert [p['name'] for p in admin.get('/public/race/Prep').json()['people']] == ['Geheim Gerda']


def test_kiosk_boot_does_not_leak_names(env, admin):
    admin.put('/race/Kiosk2/full', json={'people': [{'id': '1', 'name': 'Kim', 'start_number': 1}],
                                         'settings': {'displaytype': 'kiosk'}})
    key = admin.post('/race/Kiosk2/genkey').json()['key']
    r = env['TestClient'](env['app']).post('/public/kiosk/register/Kiosk2', json={'SECKEY': key})
    assert r.status_code == 200
    assert r.json()['Race']['people'] == []
    assert 'key' not in r.json()['Race']['settings']


def test_frontend_does_not_send_kiosk_link_to_qr_service():
    for root, _, files in os.walk(os.path.join(BACKEND_DIR, '..', 'frontend')):
        for f in files:
            if f.endswith(('.js', '.html')) and f != 'bib.js':
                assert 'qrserver.com' not in open(os.path.join(root, f), encoding='utf-8').read(), f


def test_genkey_only_via_post(admin):
    assert admin.get('/race/R1/genkey').status_code == 405


FRONTEND_DIR = os.path.join(BACKEND_DIR, '..', 'frontend')


def test_nginx_security_headers_reach_every_location():
    import re
    conf = open(os.path.join(FRONTEND_DIR, 'nginx.conf'), encoding='utf-8').read()
    # add_header in einem location-Block würde die Sicherheits-Header des Servers dort abschalten
    for block in re.findall(r'location[^{]*\{([^}]*)\}', conf):
        assert 'add_header' not in block, block
    assert 'Strict-Transport-Security' in conf
    script_src = re.search(r"script-src ([^;]*);", conf).group(1)
    assert "'unsafe-eval'" not in script_src and "'unsafe-inline'" not in script_src
    for host in re.findall(r"https://[\w.-]+", open(os.path.join(FRONTEND_DIR, 'js', 'loader.js'), encoding='utf-8').read()):
        assert host in script_src, host


def test_cdn_scripts_have_integrity_hashes():
    import re
    loader = open(os.path.join(FRONTEND_DIR, 'js', 'loader.js'), encoding='utf-8').read()
    libs = re.search(r'const LIBS = \{(.*?)\n\};', loader, re.S).group(1)
    assert libs.count("src:") == libs.count("integrity: 'sha384-") > 0
    assert 'xlsx@0.18' not in loader
    for page in ('index.html', 'impressum.html', 'datenschutz.html'):
        html = open(os.path.join(FRONTEND_DIR, page), encoding='utf-8').read()
        for tag in re.findall(r'<script[^>]*src="https://[^>]*>', html):
            assert 'integrity="sha384-' in tag and 'crossorigin="anonymous"' in tag, (page, tag)


def test_docker_compose_disables_swagger():
    compose = open(os.path.join(BACKEND_DIR, '..', 'docker-compose.yml'), encoding='utf-8').read()
    assert 'DISABLE_SWAGGER_DOC=${DISABLE_SWAGGER_DOC:-true}' in compose


def test_table_save_keeps_concurrent_stop_and_new_registration(env, admin):
    import time
    admin.put('/race/Live/full', json={'people': [{'id': '1', 'name': 'Anna', 'start_number': 1},
                                                  {'id': '2', 'name': 'Ben', 'start_number': 2}],
                                       'settings': {'displaytype': 'open'}})
    assert admin.post('/race/Live/start/1', json={'timestamp': '2026-05-01T10:00:00+00:00'}).status_code == 200

    # Gerät A lädt die Liste (Anna läuft)
    loaded = admin.get('/race/Live/people').json()
    since = max(p['updated_at'] for p in loaded)
    time.sleep(0.01)

    # Inzwischen: Gerät B stoppt Anna, eine Online-Anmeldung kommt dazu
    admin.post('/race/Live/stop/1', json={'timestamp': '2026-05-01T10:00:42+00:00'})
    admin.post('/race/Live/people/append', json=[{'id': '3', 'name': 'Cleo', 'start_number': 3}])

    # Gerät A benennt Ben um und speichert seine (veraltete) Liste
    edited = [dict(p) for p in loaded]
    edited[1]['name'] = 'Benjamin'
    r = admin.put(f'/race/Live/people?since={since}', json=edited)
    assert r.status_code == 201, r.text
    assert r.headers.get('X-Kept-Concurrent-Changes') == '2'

    people = {p['start_number']: p for p in admin.get('/race/Live/people').json()}
    assert people[1]['duration'] == 42.0            # Stop von Gerät B nicht verloren
    assert people[2]['name'] == 'Benjamin'          # eigene Änderung übernommen
    assert people[3]['name'] == 'Cleo'              # neue Anmeldung nicht gelöscht

    # Bewusstes Löschen eines alten Eintrags funktioniert weiterhin
    loaded = admin.get('/race/Live/people').json()
    since = max(p['updated_at'] for p in loaded)
    r = admin.put(f'/race/Live/people?since={since}', json=[p for p in loaded if p['start_number'] != 2])
    assert sorted(p['start_number'] for p in r.json()) == [1, 3]

    # Ohne since (z. B. Import) wird wie bisher komplett ersetzt
    r = admin.put('/race/Live/people', json=[{'id': '9', 'name': 'Neu', 'start_number': 9}])
    assert [p['start_number'] for p in r.json()] == [9]


def test_people_endpoint_does_not_load_settings(env, admin, monkeypatch):
    import db.races
    def boom(*a, **k):
        raise AssertionError('load_data darf für /people nicht aufgerufen werden')
    monkeypatch.setattr(db.races, 'load_data', boom)
    import routes.race
    monkeypatch.setattr(routes.race, 'load_data', boom)
    assert admin.get('/race/R1/people').status_code == 200


def test_request_loads_only_current_user(env, admin, monkeypatch):
    import db.users
    def boom(*a, **k):
        raise AssertionError('load_users darf pro Request nicht aufgerufen werden')
    monkeypatch.setattr(db.users, 'load_users', boom)
    assert admin.get('/race/list').status_code == 200
    assert admin.get('/auth/status').json()['logged_in'] is True


def test_public_time_for_clock_sync(env):
    client = env['TestClient'](env['app'])
    import time
    before = time.time() * 1000
    r = client.get('/public/time')
    after = time.time() * 1000
    assert r.status_code == 200
    assert r.headers['cache-control'] == 'no-store'
    assert before - 5 <= r.json()['ms'] <= after + 5


def test_people_etag_returns_304_when_unchanged(env, admin):
    r1 = admin.get('/race/R1/people')
    etag = r1.headers['etag']
    assert etag.startswith('"') and r1.json()
    r2 = admin.get('/race/R1/people', headers={'If-None-Match': etag})
    assert r2.status_code == 304 and r2.content == b'' and r2.headers['etag'] == etag
    # Nach einer Änderung (Start) gibt es wieder Daten mit neuem ETag
    admin.post('/race/R1/start/1', json={'timestamp': '2026-01-01T10:00:00Z'})
    r3 = admin.get('/race/R1/people', headers={'If-None-Match': etag})
    assert r3.status_code == 200 and r3.headers['etag'] != etag
    # Ohne Berechtigung kein 304-Leck
    assert env['TestClient'](env['app']).get('/race/R1/people', headers={'If-None-Match': etag}).status_code == 401


def test_cors_allows_etag_polling(env):
    client = env['TestClient'](env['app'])
    origin = 'http://localhost:8000'
    r = client.options('/race/R1/people', headers={
        'Origin': origin, 'Access-Control-Request-Method': 'GET',
        'Access-Control-Request-Headers': 'content-type,if-none-match'})
    assert r.status_code == 200
    assert 'if-none-match' in r.headers['access-control-allow-headers'].lower()
    r = client.get('/public/info', headers={'Origin': origin})
    assert 'etag' in r.headers.get('access-control-expose-headers', '').lower()

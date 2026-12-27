"""Independent tab credentials in one browser cookie jar; no MySQL writes."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import app as server
from tab_sessions import TabSessionStore


class PortalSessionTests(unittest.TestCase):
    def setUp(self):
        self.runtime = tempfile.TemporaryDirectory(prefix='tab_session_test_', dir=Path(__file__).parent)
        self.store = TabSessionStore(Path(self.runtime.name) / 'sessions.sqlite3')
        self.store_patch = patch.object(server, 'TAB_SESSIONS', self.store)
        self.store_patch.start()
        self.tokens = {}
        self.users = {}
        for uid, name, role in ((1, "admin", "admin"), (2, "user1", "owner"), (3, "user2", "owner")):
            self.users[uid] = dict(user_id=uid, username=name, role=role, real_name=name,
                                   phone="13800000000", credit_score=100, status=1,
                                   salt="salt", password_hash=hashlib.sha256(b"salt123456").hexdigest())
        self.db_patch = patch.object(server, "DB")
        self.db = self.db_patch.start().return_value.__enter__.return_value
        self.db.query_one.side_effect = self.query_one
        self.db.call.return_value = ({"space_id": 42, "code": 0, "msg": "OK"}, None)
        self.client = server.app.test_client()

    def tearDown(self):
        self.db_patch.stop()
        self.store_patch.stop()
        self.runtime.cleanup()

    def query_one(self, sql, args):
        if 'FROM parking_zone' in sql:
            return {'floor_level': -1}
        if "WHERE username" in sql:
            return next((dict(u) for u in self.users.values() if u["username"] == args[0]), None)
        return dict(self.users[args[0]]) if args[0] in self.users else None

    def headers(self, portal, tab=None):
        token = self.tokens.get(tab or portal)
        return {'Authorization': 'Bearer ' + token} if token else {}

    def login(self, portal, username, tab=None):
        response = self.client.post(portal + '/api/login', json={'username': username, 'password': '123456'},
                                    headers=self.headers(portal, tab))
        if response.status_code == 200 and portal:
            self.tokens[tab or portal] = response.json['data']['session_token']
            self.assertNotIn('Set-Cookie', response.headers)
        return response

    def who(self, portal, tab=None):
        return self.client.get(portal + '/api/me', headers=self.headers(portal, tab))

    def logout(self, portal, tab=None):
        return self.client.post(portal + '/api/logout', headers=self.headers(portal, tab))

    def test_simultaneous_roles_and_permissions(self):
        self.assertEqual(self.login('/admin', 'admin').status_code, 200)
        self.assertEqual(self.login('/owner', 'user1').status_code, 200)
        self.assertEqual(self.who('/admin').json['data']['user']['username'], 'admin')
        self.assertEqual(self.who('/owner').json['data']['user']['username'], 'user1')
        self.assertIsNone(self.client.get_cookie('parkgo_admin', path='/admin/'))
        self.assertIsNone(self.client.get_cookie('parkgo_owner', path='/owner/'))
        self.assertNotEqual(self.tokens['/admin'], self.tokens['/owner'])
        payload = {'zone_id': 1, 'space_no': 'TEST', 'hourly_rate': 5, 'floor_level': -1}
        self.assertEqual(self.client.post('/admin/api/admin/spaces', json=payload, headers=self.headers('/admin')).status_code, 200)
        self.assertEqual(self.client.post('/owner/api/admin/spaces', json=payload, headers=self.headers('/owner')).status_code, 403)
        self.db.call.assert_called_once()

    def test_owner_logout_does_not_logout_admin(self):
        self.login('/admin', 'admin')
        self.login('/owner', 'user1')
        self.logout('/owner')
        self.assertEqual(self.who('/owner').status_code, 401)
        self.assertEqual(self.who('/admin').status_code, 200)

    def test_admin_logout_does_not_logout_owner(self):
        self.login('/owner', 'user1')
        self.login('/admin', 'admin')
        self.logout('/admin')
        self.assertEqual(self.who('/admin').status_code, 401)
        self.assertEqual(self.who('/owner').status_code, 200)

    def test_wrong_portal_login_preserves_existing_sessions(self):
        self.login('/admin', 'admin')
        self.login('/owner', 'user1')
        self.assertEqual(self.login('/admin', 'user1').status_code, 403)
        self.assertEqual(self.login('/owner', 'admin').status_code, 403)
        self.assertEqual(self.who('/admin').json['data']['user']['username'], 'admin')
        self.assertEqual(self.who('/owner').json['data']['user']['username'], 'user1')

    def test_legacy_session_is_independent(self):
        self.login('/admin', 'admin')
        self.assertEqual(self.who('/owner').status_code, 401)
        self.assertEqual(self.who('').status_code, 401)
        self.login('', 'user2')
        self.assertEqual(self.who('/admin').json['data']['user']['username'], 'admin')
        self.assertEqual(self.who('/owner').status_code, 401)
        self.login('/owner', 'user1')
        self.client.post('/api/logout')
        self.assertEqual(self.who('/admin').status_code, 200)
        self.assertEqual(self.who('/owner').json['data']['user']['username'], 'user1')

    def test_pages_errors_and_registration_boundary(self):
        with self.client.get('/') as entry:
            self.assertIn(b'/admin/', entry.data)
            self.assertIn(b'/owner/', entry.data)
        for portal in ('admin', 'owner'):
            with self.client.get('/' + portal + '/') as page:
                self.assertEqual(page.status_code, 200)
            response = self.client.get('/' + portal + '/api/not-a-route')
            self.assertEqual(response.status_code, 404)
            self.assertFalse(response.json['ok'])
        self.assertEqual(self.client.post('/admin/api/register', json={}).status_code, 403)

    def test_different_owners_and_account_switch_only_affect_one_tab(self):
        self.login('/owner', 'user1', 'A')
        old_a = self.tokens['A']
        self.login('/owner', 'user2', 'B')
        self.assertEqual(self.who('/owner', 'A').json['data']['user']['username'], 'user1')
        self.assertEqual(self.who('/owner', 'B').json['data']['user']['username'], 'user2')
        self.login('/owner', 'user2', 'A')
        self.assertEqual(self.who('/owner', 'A').json['data']['user']['username'], 'user2')
        self.assertEqual(self.who('/owner', 'B').status_code, 200)
        self.assertEqual(self.client.get('/owner/api/me', headers={'Authorization': 'Bearer ' + old_a}).status_code, 401)
        self.logout('/owner', 'A')
        self.assertEqual(self.who('/owner', 'A').status_code, 401)
        self.assertEqual(self.who('/owner', 'B').status_code, 200)

    def test_same_account_tabs_and_logout_replay(self):
        self.login('/admin', 'admin', 'A')
        self.login('/admin', 'admin', 'B')
        self.assertNotEqual(self.tokens['A'], self.tokens['B'])
        self.logout('/admin', 'A')
        self.assertEqual(self.who('/admin', 'A').status_code, 401)
        self.assertEqual(self.who('/admin', 'B').status_code, 200)

    def test_refresh_or_duplicated_tab_gets_an_independent_session(self):
        self.login('/owner', 'user1', 'A')
        original = self.tokens['A']
        response = self.client.post('/owner/api/session/fork', headers=self.headers('/owner', 'A'))
        self.assertEqual(response.status_code, 200)
        self.tokens['B'] = response.json['data']['session_token']
        self.assertNotEqual(original, self.tokens['B'])
        self.assertEqual(self.store.lookup(original, 'owner')['expires_at'],
                         self.store.lookup(self.tokens['B'], 'owner')['expires_at'])
        self.logout('/owner', 'B')
        self.assertEqual(self.who('/owner', 'B').status_code, 401)
        self.assertEqual(self.who('/owner', 'A').status_code, 200)

    def test_expired_invalid_and_wrong_portal_tokens(self):
        expired, _ = self.store.issue(2, 'owner', expires_at=1)
        for token in (expired, 'invalid-token'):
            response = self.client.get('/owner/api/me', headers={'Authorization': 'Bearer ' + token})
            self.assertEqual(response.status_code, 401)
        self.login('/admin', 'admin')
        self.assertEqual(self.client.get('/owner/api/me', headers=self.headers('/admin')).status_code, 401)

    def test_old_cookies_cannot_authenticate_a_portal(self):
        signed = server.app.session_interface.get_signing_serializer(server.app).dumps({'uid': 2})
        self.client.set_cookie('parkgo_owner', signed, path='/owner/')
        self.client.set_cookie('session', signed, path='/')
        self.assertEqual(self.client.get('/owner/api/me').status_code, 401)


if __name__ == '__main__':
    unittest.main()

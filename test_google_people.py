import json
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit
from datetime import datetime, timedelta, UTC
from pathlib import Path
from unittest.mock import patch

import httpx
import google_people as gp
import mac_contacts as mc
from pqm_runtime import save_private


class GooglePeople(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for module in (mc,gp):
            self.enterContext(patch.object(module,'ROOT',self.root))
        self.account = 'test@example.com'
        save_private(self.root/'collector.json',dict(google_contacts=dict(account=self.account)))
        self.person = dict(resourceName='people/c1',names=[dict(givenName='Jo',familyName='Lee')],
                           metadata=dict(sources=[dict(type='CONTACT',etag='version')]),
                           urls=[dict(value='https://example.org',type='work')])
        self.row = dict(resource='people/c1',first='Jo',last='Lee',urls=['https://example.org/jo'])
        self.writes = []
        self.client = self.enterContext(httpx.Client(transport=httpx.MockTransport(self.api)))
        self.people = gp.People(self.client)

    def api(self, req):
        path = req.url.path
        if path.endswith('/userinfo'):
            return httpx.Response(200,json=dict(email_verified=True,email=self.account))
        if path.endswith('/connections'):
            if 'pageToken' not in req.url.params:
                return httpx.Response(200,json=dict(nextPageToken='next',totalItems=1))
            return httpx.Response(200,json=dict(connections=[self.person],totalItems=1))
        if req.method=='PATCH':
            self.assertEqual(path,'/v1/people/c1:updateContact')
            self.assertEqual(req.url.params['updatePersonFields'],'urls')
            payload = json.loads(req.content)
            self.assertEqual(set(payload),{'urls','metadata'})
            self.assertEqual(payload['metadata'],self.person['metadata'])
            self.writes.append(payload)
            self.person.update(payload)
        elif req.method=='POST':
            self.assertEqual(path,'/v1/people:createContact')
            self.writes.append(json.loads(req.content))
            self.person.update(self.writes[-1])
        else:
            self.assertEqual(path,'/v1/people/c1')
        return httpx.Response(200,json=self.person)

    def test_preview_update_readback_replay(self):
        save_private(self.root/'google-contacts-import.json',dict(account=self.account,cards=[self.row]))
        with patch.object(mc,'connect') as connect:
            connect.return_value.__enter__.return_value = self.people
            mc.google_contacts('--contacts-preview')
            self.assertFalse(self.writes)
            for _ in range(2):
                mc.google_contacts('--contacts-sync')
                connect.assert_called_with(self.account,authorize=False)
        self.assertEqual(len(self.writes),1)
        self.assertEqual(self.person['urls'],[dict(value='https://example.org',type='work'),
                                             dict(value='https://example.org/jo')])

    def test_creation(self):
        new = dict(first='Jo',last='Lee',phones=['+64210000000'])
        self.assertEqual(self.people.write(new)['phones'],new['phones'])
        self.assertEqual(len(self.writes),1)

    def test_wrong_account_or_changed_card(self):
        with self.assertRaisesRegex(ValueError,'GoogleAccountUnverified'):
            gp.verify_account(self.client,'someone@example.com')
        with self.assertRaisesRegex(ValueError,'ContactChanged'):
            self.people.write(dict(self.row,last='Another'))
        self.person['metadata']['sources'][0].pop('etag')
        with self.assertRaisesRegex(ValueError,'MissingContactVersion'):
            self.people.write(self.row)
        self.assertFalse(self.writes)

    def test_stale_version_never_creates(self):
        with patch.object(self.client,'patch',return_value=httpx.Response(
                400,request=httpx.Request('PATCH',gp.BASE+'people/c1:updateContact'))):
            with self.assertRaises(httpx.HTTPStatusError):
                self.people.write(self.row)
        self.assertFalse(self.writes)

    def test_unattended_refresh_survives_restart(self):
        save_private(self.root/'google-token.json',dict(client_id=gp.PROJECT_NUMBER+'-test',client_secret='test',
                     refresh_token='test',scopes=gp.SCOPES,expiry='2020-01-01T00:00:00Z'))
        def refresh(creds,request):
            creds.token='renewed'
            creds.expiry=datetime.now(UTC).replace(tzinfo=None)+timedelta(hours=1)
        with patch('google.oauth2.credentials.Credentials.refresh',autospec=True,side_effect=refresh) as renew, \
             patch('google_auth_oauthlib.flow.Flow.authorization_url') as consent, \
             patch.object(gp.httpx,'Client') as client:
            client.return_value.__enter__.return_value=self.client
            for _ in range(2):
                with gp.connect(self.account) as people:
                    self.assertEqual(people.list_cards()[0]['resource'],'people/c1')
            renew.assert_called_once()
            consent.assert_not_called()

    def test_an_extra_mailbox_has_its_own_grant_and_only_mail_access(self):
        from google.oauth2.credentials import Credentials
        primary = self.root/'google-token.json'
        save_private(primary,dict(refresh_token='existing'))
        original = primary.read_bytes()
        creds = Credentials('candidate',client_id=gp.PROJECT_NUMBER+'-test',refresh_token='extra',scopes=gp.MAIL_SCOPES)
        seen = []
        def api(request):
            seen.append(request.url.path)
            return httpx.Response(200,json=dict(email='extra@example.com',email_verified=True))
        real = httpx.Client
        with patch('google_enrollment.authorize',return_value=creds) as enroll, patch.object(gp,'renew',return_value=None), \
             patch.object(gp.httpx,'Client',side_effect=lambda **k: real(transport=httpx.MockTransport(api))):
            with gp.connect('extra@example.com',authorize=True,mail_only=True):
                pass
        enroll.assert_called_once_with('extra@example.com',gp.MAIL_SCOPES)
        self.assertEqual(seen,['/v1/userinfo','/gmail/v1/users/me/profile'])
        self.assertEqual(primary.read_bytes(),original)
        saved = json.loads((self.root/'google-token-extra@example.com.json').read_text())
        self.assertEqual(saved['refresh_token'],'extra')

    def test_missing_grant_does_not_prompt(self):
        with patch('google_auth_oauthlib.flow.Flow.authorization_url') as consent:
            with self.assertRaises(gp.GoogleEnrollmentRequired):
                with gp.connect(self.account):
                    self.fail()
            consent.assert_not_called()

    def test_temporary_enrollment_preserves_working_grant(self):
        from google.oauth2.credentials import Credentials
        path = self.root/'google-token.json'
        save_private(path,dict(refresh_token='existing'))
        original = path.read_bytes()
        candidate = Credentials('candidate',client_id=gp.PROJECT_NUMBER+'-test',
                                refresh_token='temporary',scopes=gp.SCOPES)
        with patch('google_enrollment.authorize',return_value=candidate), \
             patch.object(gp,'renew',return_value='2027-01-07T00:00:00+00:00'):
            with self.assertRaisesRegex(gp.GoogleEnrollmentRequired,'time-limited'):
                with gp.connect(self.account,authorize=True):
                    self.fail()
        self.assertEqual(path.read_bytes(),original)

    def test_refresh_expiry_is_distinct_from_access_expiry(self):
        from google.oauth2.credentials import Credentials
        from types import SimpleNamespace
        for lifetime in (604511, None):
            payload = dict(access_token='renewed',expires_in=3600,token_type='Bearer')
            if lifetime:
                payload['refresh_token_expires_in'] = lifetime
            response = SimpleNamespace(status=200,data=json.dumps(payload).encode())
            creds = Credentials(None,refresh_token='test',client_id='test',client_secret='test',
                                token_uri='https://oauth2.googleapis.com/token')
            with patch('google.auth.transport.requests.Request.__call__',return_value=response):
                deadline = gp.renew(creds)
            if lifetime:
                seconds = (datetime.fromisoformat(deadline)-datetime.now(UTC)).total_seconds()
                self.assertAlmostEqual(seconds,lifetime,delta=3)
            else:
                self.assertIsNone(deadline)

    def test_underway_callback_and_pkce(self):
        from google_enrollment import CALLBACK, web_flow
        env = self.root/'test.env'
        settings = ('GOOGLE_CLIENT_ID='+gp.PROJECT_NUMBER+'-test.apps.googleusercontent.com\n'
                    'GOOGLE_CLIENT_SECRET=test\nGOOGLE_REDIRECT_URI='+CALLBACK)
        env.write_text(settings)
        flow = web_flow(env,gp.SCOPES)
        url, state = flow.authorization_url(access_type='offline')
        params = parse_qs(urlsplit(url).query)
        self.assertEqual(params['redirect_uri'], [CALLBACK])
        self.assertEqual(params['code_challenge_method'], ['S256'])
        self.assertEqual(params['state'], [state])
        self.assertEqual(set(params['scope'][0].split()),set(gp.SCOPES))
        for invalid in (settings.replace(gp.PROJECT_NUMBER,'123'),settings+'/unexpected'):
            env.write_text(invalid)
            with self.assertRaisesRegex(ValueError,'UnderwayClientMismatch'):
                web_flow(env,gp.SCOPES)

    def test_chrome_does_not_block_callback_on_cold_start(self):
        import google_enrollment as enrollment
        with patch.object(enrollment.sys,'platform','win32'), \
             patch.dict(enrollment.os.environ,{'PROGRAMFILES':str(self.root)}), \
             patch.object(Path,'is_file',return_value=True), \
             patch('webbrowser.subprocess.Popen') as launch:
            launch.return_value.poll.return_value = None
            self.assertTrue(enrollment.chrome().open('https://example.org',new=2))
            launch.return_value.wait.assert_not_called()

    def test_callback_ignores_other_paths_and_wrong_state(self):
        from google_enrollment import Callback, CALLBACK, wait_for_delivery
        from http.server import HTTPServer
        from threading import Thread
        with HTTPServer(('127.0.0.1',0),Callback) as server:
            server.state,server.result = 'expected',None
            server.timeout = 3
            path = urlsplit(CALLBACK).path
            for route,status in [('/other?state=expected&code=a',404),
                                 (path+'?state=wrong&code=a',404),
                                 (path+'?state=expected&code=b',200)]:
                thread = Thread(target=server.handle_request)
                thread.start()
                response = httpx.get(f'http://127.0.0.1:{server.server_port}'+route,trust_env=False)
                thread.join()
                self.assertEqual(response.status_code,status)
                if status==404:
                    self.assertIsNone(server.result)
            self.assertEqual(server.result['code'],['b'])
            self.assertNotIn('code=b',response.text)
            self.assertIn(server.receipt,response.text)
            waiter = Thread(target=wait_for_delivery,args=(server,))
            waiter.start()
            with httpx.Client(base_url=f'http://127.0.0.1:{server.server_port}',trust_env=False) as browser:
                self.assertEqual(browser.post('/received/unknown').status_code,404)
                self.assertEqual(browser.get(path+'?state=expected&code=c').status_code,404)
                self.assertTrue(waiter.is_alive())
                self.assertEqual(browser.post(server.receipt).status_code,204)
            waiter.join(2)
            self.assertFalse(waiter.is_alive())
            self.assertTrue(server.delivered)
            self.assertEqual(server.result['code'],['b'])

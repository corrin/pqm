"""Google People API access for PQM Collector."""
import json
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path

import httpx

from pqm_runtime import ROOT, private_text, save_private

SCOPE = 'https://www.googleapis.com/auth/contacts'
SCOPES = [SCOPE, 'https://www.googleapis.com/auth/userinfo.email', 'openid']
FIELDS = 'metadata,names,nicknames,phoneNumbers,emailAddresses,urls,imClients'
BASE = 'https://people.googleapis.com/v1/'


class GoogleEnrollmentRequired(RuntimeError):
    pass


def canonical(value):
    value = value.strip().casefold()
    if "@" in value:
        return value
    number = "".join(c for c in value if c not in " ()-.")
    if number.startswith("0") and not number.startswith("00"):
        number = "+64"+number[1:]
    if number.startswith("+") and number[1:].isdecimal() and len(number)>8:
        return number
    return None


def identity(row):
    keys = set()
    for field in ('phones', 'emails'):
        for item in row.get(field, []):
            value = canonical(item)
            if value:
                keys.add(('address', value))
    for url in row.get('urls', []):
        keys.add(('url', url.strip().rstrip('/')))
    for service, username in row.get('messaging', []):
        keys.add((service.casefold(), username.strip()))
    return keys


def verify_account(client, account):
    info = client.get('https://openidconnect.googleapis.com/v1/userinfo').raise_for_status().json()
    if not account or info.get('email_verified') is not True or info['email'].casefold() != account.casefold():
        raise ValueError('GoogleAccountUnverified')


@contextmanager
def connect(account, authorize=False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    token = ROOT/'google-token.json'
    if authorize:
        config = json.loads(private_text(ROOT/'google-client.json'))
        desktop = config['installed']
        if (desktop['auth_uri'] != 'https://accounts.google.com/o/oauth2/auth' or
                desktop['token_uri'] != 'https://oauth2.googleapis.com/token'):
            raise ValueError('UnexpectedGoogleEndpoint')
        flow = InstalledAppFlow.from_client_config(config, SCOPES, autogenerate_code_verifier=True)
        browser = 'open -a "Google Chrome" %s' if sys.platform=='darwin' else 'google-chrome %s'
        if sys.platform=='win32':
            paths = (Path(os.environ[k])/'Google/Chrome/Application/chrome.exe'
                     for k in ('PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA') if k in os.environ)
            chrome = next((p for p in paths if p.is_file()),None)
            if not chrome:
                raise FileNotFoundError('Google Chrome')
            browser = '"'+chrome.as_posix()+'" %s'
        creds = flow.run_local_server(host='127.0.0.1', port=0, login_hint=account, browser=browser,
                                      access_type='offline', prompt='consent', timeout_seconds=300,
                                      authorization_prompt_message=None)
    else:
        if not token.exists():
            raise GoogleEnrollmentRequired('Enroll PQM Collector with Google before enabling contact sync')
        creds = Credentials.from_authorized_user_info(json.loads(private_text(token)))
    if not creds.refresh_token:
        raise ValueError('GoogleOfflineAccessRequired')
    if authorize or not creds.valid:
        creds.refresh(Request())
    if not creds.has_scopes([SCOPE]) or (creds.granted_scopes and SCOPE not in creds.granted_scopes):
        raise PermissionError('GoogleContactsScopeRequired')
    with httpx.Client(headers={'Authorization': 'Bearer '+creds.token}, trust_env=False, timeout=30) as client:
        verify_account(client, account)
        people = People(client)
        if authorize:
            people.list_cards()
        save_private(token, json.loads(creds.to_json()))
        yield people


def card(person):
    name = (person.get('names') or [{}])[0]
    return dict(resource=person['resourceName'], first=name.get('givenName',''), last=name.get('familyName',''),
                phones=[v.get('canonicalForm') or v['value'] for v in person.get('phoneNumbers',[])],
                emails=[v['value'] for v in person.get('emailAddresses',[])],
                urls=[v['value'] for v in person.get('urls',[])],
                messaging=[(v.get('protocol',''),v['username']) for v in person.get('imClients',[])])


def fields(row):
    result = {'names':[dict(givenName=row['first'],familyName=row['last'])]}
    for key, api in [('phones','phoneNumbers'),('emails','emailAddresses'),('urls','urls')]:
        if row.get(key):
            result[api] = [dict(value=v) for v in row[key]]
    if row.get('nickname'):
        result['nicknames'] = [dict(value=row['nickname'])]
    if row.get('messaging'):
        result['imClients'] = [dict(protocol=p,username=u) for p,u in row['messaging']]
    return result


class People:
    def __init__(self, client):
        self.client = client

    def list_cards(self):
        params = dict(personFields=FIELDS, pageSize=1000, sources='READ_SOURCE_TYPE_CONTACT')
        rows = []
        while True:
            page = self.client.get(BASE+'people/me/connections',params=params).raise_for_status().json()
            rows.extend(card(p) for p in page.get('connections',[]))
            if not page.get('nextPageToken'):
                if len(rows) != page['totalItems'] or len({c['resource'] for c in rows}) != len(rows):
                    raise RuntimeError('IncompleteGoogleContacts')
                return rows
            params['pageToken'] = page['nextPageToken']

    def get(self, resource):
        if not re.fullmatch(r'people/c[0-9]+',resource):
            raise ValueError('InvalidContactResource')
        params = dict(personFields=FIELDS, sources='READ_SOURCE_TYPE_CONTACT')
        person = self.client.get(BASE+resource,params=params).raise_for_status().json()
        if person['resourceName'] != resource:
            raise ValueError('ContactChanged')
        return person

    def write(self, row):
        payload = fields(row)
        resource = row.get('resource')
        if resource:
            old = self.get(resource)
            current = card(old)
            if any(current[k] != row[k] for k in ('first','last')):
                raise ValueError('ContactChanged')
            sources = [s for s in old['metadata']['sources'] if s['type']=='CONTACT']
            if len(sources)!=1 or not sources[0].get('etag'):
                raise ValueError('MissingContactVersion')
            changes = {}
            for key, items in payload.items():
                if key == 'names':
                    continue
                existing = old.get(key,[])
                additions = [i for i in items if not any(i.items() <= v.items() for v in existing)]
                if additions:
                    if key=='nicknames' and existing:
                        raise ValueError('NicknameConflict')
                    changes[key] = existing + additions
            if not changes:
                return current
            self.client.patch(BASE+resource+':updateContact',params={'updatePersonFields':','.join(changes)},
                              json=dict(metadata={'sources':sources},**changes)).raise_for_status()
        else:
            response = self.client.post(BASE+'people:createContact',json=payload).raise_for_status()
            resource = response.json()['resourceName']
        saved = card(self.get(resource))
        expected = identity(row) | (identity(current) if row.get('resource') else set())
        if not expected <= identity(saved) or any(saved[k]!=row[k] for k in ('first','last')):
            raise RuntimeError('GoogleReadBackFailed')
        return saved

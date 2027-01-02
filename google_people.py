"""Google People API access for PQM Collector."""
import json
import re
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import httpx

from pqm_runtime import ROOT, private_text, save_private

SCOPE = 'https://www.googleapis.com/auth/contacts'
PROJECT_NUMBER = '309024271174'
SCOPES = [SCOPE, 'https://www.googleapis.com/auth/gmail.readonly',
          'https://www.googleapis.com/auth/calendar.events', 'https://www.googleapis.com/auth/userinfo.email', 'openid']
# An extra mailbox grants no access to its contacts or calendar.
MAIL_SCOPES = ['https://www.googleapis.com/auth/gmail.readonly',
               'https://www.googleapis.com/auth/userinfo.email', 'openid']
MAIL_PROFILE = 'https://gmail.googleapis.com/gmail/v1/users/me/profile'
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


def renew(creds):
    from google.auth.transport.requests import Request

    class GrantRequest(Request):
        expires_at = None

        def __call__(self, *args, **kwargs):
            response = super().__call__(*args, **kwargs)
            if response.status == 200:
                seconds = json.loads(response.data).get('refresh_token_expires_in')
                if seconds is not None:
                    self.expires_at = (datetime.now(UTC)+timedelta(seconds=int(seconds))).isoformat()
            return response

    request = GrantRequest()
    creds.refresh(request)
    return request.expires_at


@contextmanager
def connect(account, authorize=False, mail_only=False):
    from google.oauth2.credentials import Credentials

    scopes = MAIL_SCOPES if mail_only else SCOPES
    token = ROOT/(f'google-token-{account}.json' if mail_only else 'google-token.json')
    previous = None
    if authorize:
        from google_enrollment import authorize as enroll
        creds = enroll(account,scopes)
    else:
        if not token.exists():
            raise GoogleEnrollmentRequired(f'{token.name} is missing. Enroll this account with Google first')
        previous = private_text(token)
        creds = Credentials.from_authorized_user_info(json.loads(previous))
    if not creds.client_id.startswith(PROJECT_NUMBER+'-'):
        raise ValueError('UnderwayClientMismatch')
    if not creds.refresh_token:
        raise ValueError('GoogleOfflineAccessRequired')
    refreshed = authorize or not creds.valid
    if refreshed:
        expires_at = renew(creds)
        if authorize and expires_at:
            raise GoogleEnrollmentRequired(
                f'Google issued a time-limited refresh grant ending {expires_at}. '
                'Check the Underway publishing status before enrolling again.')
    if not creds.has_scopes(scopes) or (creds.granted_scopes and not set(scopes) <= set(creds.granted_scopes)):
        raise PermissionError('GoogleScopeRequired')
    with httpx.Client(headers={'Authorization': 'Bearer '+creds.token}, trust_env=False, timeout=30) as client:
        verify_account(client, account)
        people = People(client)
        if authorize and mail_only:
            client.get(MAIL_PROFILE).raise_for_status()
        elif authorize:
            people.list_cards()
        if refreshed and (authorize or private_text(token) == previous):
            saved = json.loads(creds.to_json())
            if expires_at:
                saved['refresh_token_expires_at'] = expires_at
            save_private(token, saved)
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

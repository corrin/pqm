"""Interactive enrollment through Underway's registered Google web callback."""
import os
import secrets
import subprocess
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from dotenv import dotenv_values
from google_auth_oauthlib.flow import Flow

from google_people import PROJECT_NUMBER, SCOPES

CALLBACK = 'https://underway-lakeland.ngrok.io/api/oauth/google/callback'


def web_flow(path):
    env = dotenv_values(path, interpolate=False)
    client_id = env['GOOGLE_CLIENT_ID']
    if (not client_id.startswith(PROJECT_NUMBER+'-') or not client_id.endswith('.apps.googleusercontent.com')
            or not env['GOOGLE_CLIENT_SECRET'] or env['GOOGLE_REDIRECT_URI'] != CALLBACK):
        raise ValueError('UnderwayClientMismatch')
    config = dict(client_id=client_id, client_secret=env['GOOGLE_CLIENT_SECRET'],
                  auth_uri='https://accounts.google.com/o/oauth2/auth',
                  token_uri='https://oauth2.googleapis.com/token')
    return Flow.from_client_config({'web':config}, SCOPES, redirect_uri=CALLBACK,
                                   autogenerate_code_verifier=True)


class Callback(BaseHTTPRequestHandler):
    def log_message(self, *args):
        # The callback query contains a single-use authorization code.
        pass

    def do_GET(self):
        url = urlsplit(self.path)
        params = parse_qs(url.query)
        if (url.path != urlsplit(CALLBACK).path or params.get('state') != [self.server.state]
                or not (params.get('error') or len(params.get('code',[])) == 1)):
            self.send_error(404)
            return
        self.server.result = params
        self.send_response(200)
        self.send_header('Content-Type','text/plain')
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.end_headers()
        self.wfile.write(b'Google response received. You can close this tab.')


def chrome():
    if sys.platform == 'win32':
        for key in ('PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA'):
            if key in os.environ:
                app = Path(os.environ[key])/'Google/Chrome/Application/chrome.exe'
                if app.is_file():
                    return webbrowser.BackgroundBrowser(str(app))
        raise FileNotFoundError('Google Chrome')
    if sys.platform == 'darwin':
        return webbrowser.get('open -a "Google Chrome" %s')
    return webbrowser.BackgroundBrowser('google-chrome')


def authorize(account):
    import json
    import queue
    import threading

    flow = web_flow(os.environ['UNDERWAY_ENV'])
    url,state = flow.authorization_url(access_type='offline',prompt='consent',login_hint=account,
                                       state=secrets.token_urlsafe(32))
    with HTTPServer(('127.0.0.1',0),Callback) as server:
        server.state,server.result,server.timeout = state,None,1
        origin = 'https://'+urlsplit(CALLBACK).netloc
        command = ['ngrok','http','http://127.0.0.1:'+str(server.server_port),'--url='+origin,
                   '--inspect=false','--log=stdout','--log-format=json']
        with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) as tunnel:
            ready = queue.Queue()
            def events():
                for line in tunnel.stdout:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if event.get('url')==origin and event.get('msg')=='started tunnel':
                        ready.put(True)
                ready.put(False)
            threading.Thread(target=events,daemon=True).start()
            try:
                if not ready.get(timeout=30):
                    raise RuntimeError('UnderwayCallbackUnavailable')
                if not chrome().open(url,new=2):
                    raise RuntimeError('ChromeUnavailable')
                print('Waiting for Google approval',flush=True)
                deadline = time.monotonic()+300
                while server.result is None:
                    if time.monotonic()>deadline or tunnel.poll() is not None:
                        raise TimeoutError('GoogleConsentTimeout')
                    server.handle_request()
            finally:
                if tunnel.poll() is None:
                    tunnel.terminate()
        if 'error' in server.result:
            raise PermissionError('GoogleConsentDeclined')
        flow.fetch_token(code=server.result['code'][0])
        return flow.credentials

"""Home Assistant recorder access via the user's configured ha-mcp service."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from pqm_profile import PROFILE
from pqm_runtime import log_failure, private_text
from collector import MAC, ROOT, START, read


class RecorderError(Exception):
    """A failure Home Assistant's MCP server reported. `code` is its own error name, such as ENTITY_NOT_FOUND."""
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Recorder:
    def __init__(self, client):
        self.client = client
        endpoint = ROOT/'ha-endpoint'
        self.url = (private_text(endpoint).strip() if MAC or endpoint.exists() else
                    read(Path.home()/'.claude.json')['mcpServers']['home-assistant']['url'])
        if urlsplit(self.url).hostname not in PROFILE.get("recorder_hosts", []):
            raise ValueError('unexpected recorder')
        self.seq = 0
        self.call('initialize', dict(protocolVersion='2025-03-26', capabilities={},
                                     clientInfo=dict(name='pqm', version='1')))
        self.client.post(self.url, json=dict(jsonrpc='2.0', method='notifications/initialized')).raise_for_status()

    def call(self, method, params):
        self.seq += 1
        r = self.client.post(self.url, json=dict(jsonrpc='2.0', id=self.seq, method=method, params=params))
        r.raise_for_status()
        if 'mcp-session-id' in r.headers:
            self.client.headers['mcp-session-id'] = r.headers['mcp-session-id']
        data = next((line[6:] for line in r.text.splitlines() if line.startswith('data: ')), r.text)
        return json.loads(data)['result']

    def tool(self, name, **args):
        result = self.call('tools/call', dict(name=name, arguments=args))
        if result.get('isError'):
            text = result['content'][0]['text']
            raise RecorderError(json.loads(text)['error']['code'] if text.startswith('{') else 'UNNAMED')
        return json.loads(result['content'][0]['text'])

    def rows(self, entity, start, end):
        gps = entity.startswith('device_tracker.')
        offset = 0
        total = None
        while True:
            response = self.tool('ha_get_history', entity_ids=[entity], start_time=start.isoformat(),
                                 end_time=end.isoformat(), limit=500, offset=offset, order='asc',
                                 significant_changes_only=False, minimal_response=False, no_attributes=not gps,
                                 core_options={'include_start_time_state':False})['data']
            page, = response['entities']
            if not response['success'] or page['entity_id'] != entity or page['offset'] != offset:
                raise ValueError('history mismatch')
            if total is not None and total != page['total_count']:
                raise ValueError('history changed')
            total = page['total_count']
            for row in page['states']:
                values = [row['last_updated'], row['last_changed'], row['state']]
                if gps:
                    values.extend(row['attributes'].get(k) for k in ('latitude','longitude','gps_accuracy'))
                yield values
                offset += 1
            if not page['has_more'] and offset == total:
                return
            if not page['states'] or not page['has_more']:
                raise ValueError('incomplete history')


def cooking(rows,threshold,end):
    """Only the first and last readings of a completed cooking session leave the Mac."""
    start = stop = None
    def complete():
        return datetime.fromisoformat(stop[0])-datetime.fromisoformat(start[0]) >= timedelta(minutes=3)
    for row in rows:
        if row[2] in ("unavailable","unknown"):
            start = stop = None
            continue
        if float(row[2])>threshold:
            if stop and datetime.fromisoformat(row[0])-datetime.fromisoformat(stop[0])>timedelta(minutes=15):
                if complete():
                    yield start
                    yield stop
                start = None
            if start is None:
                start = row
            stop = None
        elif start and stop is None:
            stop = row
    if stop and end-datetime.fromisoformat(stop[0])>timedelta(minutes=15) and complete():
        yield start
        yield stop


def changes(rows, metric, threshold, end):
    if metric == "watts":
        yield from cooking(rows,threshold,end)
        return
    previous = None
    for row in rows:
        if metric in ("light", "brushing"):
            key = (row[2],)
        elif metric == "position":
            key = tuple(row[2:])
        else:
            raise ValueError("Unknown sensor metric")
        if key!=previous:
            yield row
            previous = key


def collect(writer, sensors, end, run):
    with httpx.Client(headers={'Accept':'application/json, text/event-stream'}, timeout=90, trust_env=False) as c:
        start = max(START,end-timedelta(days=10))
        try:
            ha = Recorder(c)
        except Exception as exc:
            error = log_failure('home assistant',exc)
            for sensor in sensors:
                run(writer.send,sensor['id'],'Home Assistant','scan',
                    [start.isoformat(),end.isoformat(),0,error])
            raise
        for sensor in sensors:
            def one():
                try:
                    entries = ha.tool('ha_get_entity', unique_id=sensor['unique_id'], platform=sensor['platform'])
                    entry, = [e for e in entries['entity_entries'] if e['id']==sensor['id']]
                    name = entry['entity_id']
                except Exception as exc:
                    writer.send(sensor['id'],'Home Assistant','scan',
                                [start.isoformat(),end.isoformat(),0,log_failure(sensor['id'],exc)])
                    raise
                rows = changes(ha.rows(name,start,end),sensor['metric'],sensor['threshold'],end)
                writer.scan(entry['id'], name, 'ha', rows, start, end)
            run(one)

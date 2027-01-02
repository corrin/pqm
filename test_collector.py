import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

import httpx
from urllib.parse import urlsplit
from collector import conversation, START, Writer, micros, visits
from recorder import Recorder, RecorderError, collect, changes
from collector import spans
from pqm_runtime import log_failure
from strava_feed import workout
from workouts import workouts


class Collection(unittest.TestCase):
    def test_chrome_device_registration(self):
        from collector import register_chrome
        from chrome_devices import origin_id
        with tempfile.TemporaryDirectory() as tmp:
            profile=Path(tmp)/'Default'
            profile.mkdir()
            (profile.parent/'Local State').write_text(json.dumps(
                {'profile':{'info_cache':{'Default':{'gaia_id':'mine'}}}}))
            (profile/'Preferences').write_text(json.dumps({'sync':{
                'local_device_guids_with_timestamp':[{'cache_guid':'local-guid'}]}}))
            writer=Mock()
            labels={origin_id('remote-guid'):['iPhone','iOS','phone']}
            with patch('collector.devices',return_value=labels) as devices, patch('collector.neon_row') as send:
                with self.assertRaises(PermissionError):
                    register_chrome(writer,profile/'History','other',True)
                register_chrome(writer,profile/'History','mine',False)
                devices.assert_not_called()
                self.assertEqual(send.call_args.args[-1][2:],[json.dumps([origin_id('local-guid')]),'{}'])
                register_chrome(writer,profile/'History','mine',True)
                self.assertEqual(json.loads(send.call_args.args[-1][-1]),labels)

    def test_scheduled_upload_without_another_prompt(self):
        import chatlog
        from collector import check_hooks
        with tempfile.TemporaryDirectory() as directory, patch('collector.hook_error', return_value=None), \
                patch.object(chatlog, 'send', return_value=1) as send:
            root = Path(directory)
            with patch.multiple(chatlog, DATA=root, SPOOL=root/'spool.jsonl', LOCK=root/'sender.lock'):
                queue = root/'sending-1.jsonl'
                queue.write_text('{"tool":"codex"}\n')
                check_hooks(Mock(), START)
                send.assert_called_once_with([{'tool':'codex'}])
                self.assertFalse(queue.exists())
                self.assertFalse(chatlog.LOCK.exists())
    def test_hook_health_when_idle_missing_or_backlogged(self):
        import sys
        import chatlog
        from collector import hook_error
        with tempfile.TemporaryDirectory() as directory, patch.object(chatlog, 'config', return_value={}):
            root = Path(directory)
            path = root / 'hooks.json'
            script = root / 'chatlog.py'
            script.touch()
            command = chatlog.codex_command(sys.executable, str(script), True)
            group = [{'hooks': [{'command': command}]}]
            path.write_text(json.dumps({'hooks': {'UserPromptSubmit': group}}))
            with patch.object(chatlog, 'DATA', root), patch.object(chatlog, 'SPOOL', root / 'spool.jsonl'):
                self.assertIsNone(hook_error('codex', path, START))
                self.assertEqual(hook_error('claude-code', path, START), 'MissingUserPromptSubmit')
                chatlog.config.return_value = {'outcomes_since': 'enabled'}
                self.assertEqual(hook_error('codex', path, START), 'MissingStop')
                chatlog.config.return_value = {}
                (root / 'sending-1.jsonl').write_text(json.dumps({'at': START.isoformat(), 'tool': 'codex'}))
                self.assertEqual(hook_error('codex', path, START + timedelta(minutes=11)), 'UploadOverdue')

    def test_queue_read_waits_out_a_busy_file(self):
        from collector import read_queue
        path = Mock()
        path.read_text.side_effect = [PermissionError, PermissionError, 'row']
        with patch('collector.time.sleep') as sleep:
            self.assertEqual(read_queue(path), 'row')
            self.assertEqual(sleep.call_count, 2)
            path.read_text.side_effect = FileNotFoundError
            with self.assertRaises(FileNotFoundError):
                read_queue(path)
            path.read_text.side_effect = PermissionError
            with self.assertRaises(PermissionError):
                read_queue(path)

    def test_scan_wire_format(self):
        calls = []
        def api(request):
            body = json.loads(request.content)
            calls.append(body["params"])
            return httpx.Response(200, json={"rows": [{"submit": 0}]})

        writer = object.__new__(Writer)
        writer.machine, writer.computer = "machine", "host"
        writer.key = "postgres://chat_writer@ep-test.region.neon.tech/neondb"
        with httpx.Client(transport=httpx.MockTransport(api)) as writer.client:
            writer.scan("s", "label", "ha", iter(range(501)), START, START)
        self.assertEqual([row[4] for row in calls], ["ha", "ha", "scan"])
        self.assertEqual([json.loads(row[5]) for row in calls],
                         [list(range(500)), [500], [START.isoformat(), START.isoformat(), 501, None]])

    def test_chat_routes(self):
        uid = "12345678-1234-1234-1234-123456789abc"
        for prefix,tool in [("chatgpt.com/c/","chatgpt"),("claude.ai/chat/","claude"),
                            ("chatgpt.com/g/g-123abc-assistant/c/","chatgpt")]:
            self.assertEqual(conversation(urlsplit("https://"+prefix+uid+"?secret=x#y")),[tool,uid])
        for path in ("chatgpt.com/share/","claude.ai.example.org/chat/","claude.ai/project/",
                     "chatgpt.com/c/token-","user@chatgpt.com/c/"):
            self.assertIsNone(conversation(urlsplit("https://"+path+uid)))

    def test_thermostat_cycles_become_one_cooking_window(self):
        rows = [[(START+timedelta(minutes=i)).isoformat(),None,v]
                for i,v in enumerate(["0","12","150","0","180","200","0","40"])]
        self.assertEqual(list(changes(rows,"watts",100,START+timedelta(minutes=30))),[rows[2],rows[6]])
        self.assertEqual(list(changes(rows,"watts",100,START+timedelta(minutes=10))),[])
        self.assertEqual(list(changes(rows[:3],"watts",100,START+timedelta(hours=1))),[])
        light = [[0,None,"on"],[1,None,"on"],[2,None,"off"]]
        self.assertEqual(list(changes(light,"light",None,START)),[light[0],light[2]])

    def test_sample_spans(self):
        rows = [((START+timedelta(seconds=i)).isoformat(),key,"same name")
                for i,key in [(0,"a"),(15,"a"),(30,"b"),(120,"b")]]
        a,b,c = list(spans(rows))
        self.assertEqual(a[4],rows[1][0])
        self.assertEqual(b[0],rows[2][0])
        self.assertEqual(c[0],rows[3][0])
        self.assertEqual(list(spans(rows[:1]))[0][0],a[0])

    def test_chrome(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'Default'/'History'
            p.parent.mkdir()
            (p.parent.parent/'Local State').write_text(json.dumps(
                {'profile':{'info_cache':{'Default':{'gaia_id':'mine'}}}}))
            db = sqlite3.connect(p)
            db.executescript("""
              create table visits(id,visit_time,url,visit_duration,originator_cache_guid,originator_visit_id);
              create table urls(id,url,title);
              create table keyword_search_terms(url_id,term);
              insert into keyword_search_terms values(1,'map workspace'),(1,'map workspace');
              create table context_annotations(visit_id,total_foreground_duration);
              insert into urls values(1,'https://random.example.co.nz/token?login=secret','private message');
              insert into context_annotations values(1,1234567);
            """)
            db.executemany('insert into visits values(?,?,?,?,?,?)',
                           [(1,micros(START),1,0,'',0),(2,micros(START),1,99,'phone',27),
                            (3,micros(START),1,99,'desktop',27)])
            db.commit()
            db.close()
            end = START+timedelta(days=1)
            with self.assertRaises(PermissionError):
                list(visits(p,end,'other'))
            row, = visits(p,end,'mine')
            self.assertEqual(row,['1','2026-12-14T11:00:00+00:00','chrome:1','example.co.nz',None,0,1234567,
                                  None,None,'private message',None,['map workspace']])

            synced = list(visits(p,end,'mine',monitor_only=True))
            self.assertEqual(len(synced),2)
            self.assertNotEqual(synced[0][0],synced[1][0])
            for visit in synced:
                self.assertRegex(visit[0],r'^sync:[0-9a-f]{24}:27$')
                self.assertEqual(visit[1:],row[1:5]+[99,None]+row[7:])
            self.assertEqual(synced,list(visits(p,end,'mine',monitor_only=True)))

    def test_chrome_window_retry_and_late_sync(self):
        from collector import scan_chrome
        with tempfile.TemporaryDirectory() as tmp, patch('collector.ROOT',Path(tmp)):
            p = Path(tmp)/'Default'/'History'
            p.parent.mkdir()
            (p.parent.parent/'Local State').write_text(json.dumps(
                {'profile':{'info_cache':{'Default':{'gaia_id':'mine'}}}}))
            db = sqlite3.connect(p)
            db.executescript("""
              create table visits(id integer primary key,visit_time,url,visit_duration,originator_cache_guid,originator_visit_id);
              create table urls(id,url,title);
              create table keyword_search_terms(url_id,term);
              create table context_annotations(visit_id,total_foreground_duration);
              insert into urls values(1,'https://example.org','page');
            """)
            def add(i,hour):
                db.execute("insert into visits values(?,?,1,0,'phone',?)",
                           (i,micros(START+timedelta(hours=hour)),i))
                db.commit()
            writer = Writer.__new__(Writer)
            writer.machine = 'test'
            def scan(hour,fail=False):
                ids=[]
                def send(source,label,kind,data):
                    if kind=='screen':
                        ids.extend(int(row[0].split(':')[-1]) for row in data)
                    elif fail:
                        raise RuntimeError('receipt failed')
                    else:
                        self.assertIsNone(data[-1])
                        self.assertEqual(data[2],len(ids))
                writer.send = send
                scan_chrome(writer,p,START+timedelta(hours=hour),'mine',True)
                return sorted(ids)
            try:
                add(1,1)
                add(2,52)
                add(3,53)
                add(4,101)
                self.assertEqual(scan(100),[1,2,3])
                self.assertEqual(scan(101),[3])
                add(5,5)
                with self.assertRaises(RuntimeError):
                    scan(102,fail=True)
                self.assertEqual(scan(102),[4,5])
                self.assertEqual(scan(103),[4])
                add(6,110)
                self.assertEqual(scan(200),[6])
                self.assertEqual(scan(201),[])
            finally:
                db.close()

    def test_brush_sends_only_state_changes(self):
        rows = [[i,i,state] for i,state in enumerate(['idle','running','running','idle','charging'])]
        self.assertEqual(list(changes(rows,'brushing',None,None)),[rows[i] for i in (0,1,3,4)])

    def test_recorder_unreachable(self):
        writer = Mock()
        with patch("recorder.Recorder",side_effect=ConnectionError), self.assertRaises(ConnectionError):
            collect(writer,[{"id":"a"},{"id":"b"}],START,lambda fn,*args:fn(*args))
        self.assertEqual([(c.args[0],c.args[3][-1]) for c in writer.send.call_args_list],
                         [("a","ConnectionError"),("b","ConnectionError")])

    def test_recorder_reports_the_servers_error(self):
        ha = object.__new__(Recorder)
        failure = dict(success=False,error=dict(code='ENTITY_NOT_FOUND',message='private'))
        ha.call = Mock(return_value=dict(isError=True,content=[dict(text=json.dumps(failure))]))
        out = io.StringIO()
        with self.assertRaises(RecorderError) as caught, redirect_stderr(out):
            try:
                ha.tool('ha_get_entity')
            except RecorderError as exc:
                log_failure('ha',exc)
                raise
        self.assertEqual(caught.exception.code,'ENTITY_NOT_FOUND')
        self.assertIn('RecorderError ENTITY_NOT_FOUND recorder.py',out.getvalue())
        self.assertNotIn('private',out.getvalue())

    def test_recorder_pages(self):
        ha = object.__new__(Recorder)
        entity = 'device_tracker.phone'
        def page(i):
            return {'data':{'success':True,'entities':[dict(entity_id=entity,offset=i,total_count=2,
                has_more=i==0,states=[dict(last_updated=str(i),last_changed='0',state='home',
                attributes=dict(latitude=-36.123456789,longitude=170,gps_accuracy=1.23456789))])]}}
        ha.tool = Mock(side_effect=[page(0),page(1)])
        rows = list(ha.rows(entity,START,START+timedelta(days=1)))
        self.assertEqual(rows[1],['1','0','home',-36.123456789,170,1.23456789])
        self.assertFalse(ha.tool.call_args.kwargs['significant_changes_only'])

    def test_partial_failure_and_quiet_scan(self):
        w = object.__new__(Writer)
        w.send = Mock()
        def broken():
            yield from range(500)
            raise RuntimeError('sensitive')
        with self.assertRaises(RuntimeError):
            w.scan('s','label','ha',broken(),START,START+timedelta(days=1))
        self.assertEqual(w.send.call_args.args[-1][2:],[500,'RuntimeError'])
        w.scan('s','label','ha',[],START,START+timedelta(days=1))
        self.assertEqual(w.send.call_args.args[-1][2:],[0,None])

    def test_exercise(self):
        row = workout(dict(id=101,sport_type='Ride',elapsed_time_raw=100,name='private'),START)
        self.assertEqual(row,['101',START.isoformat(),(START+timedelta(seconds=100)).isoformat(),'Ride'])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'strava.zip'
            with ZipFile(path,'w') as z:
                z.writestr('activities.csv','Activity ID,Activity Date,Activity Type,Elapsed Time,Elapsed Time\n'
                           '101,"Dec 15, 2026, 01:00:00 PM",Ride,100,100.0\n')
            self.assertEqual(list(workouts(path,START+timedelta(days=2)))[0],
                             ['101','2026-12-15T13:00:00+00:00','2026-12-15T13:01:40+00:00','Ride'])

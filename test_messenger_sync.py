import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from messenger_sync import prepare, START_MS


class Enrollment(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'messages.zip'
        self.refs = [dict(account_id='1',chat_id='2',person_id=str(i+1),message_id=str(i+10),
                          sec=START_MS//1000+i,from_me=i==0) for i in range(2)]
        self.messages = [dict(senderName='Peer' if i else 'Self',messageId=str(i+10),
                              text='test',timestamp=START_MS+1000*i+12) for i in range(3)]
        self.messages.append(dict(self.messages[0],timestamp=START_MS-1,messageId='9'))

    def prepare(self):
        with ZipFile(self.path,'w') as z:
            z.writestr('messages/chat.json',json.dumps(dict(threadName='Example',
                participants=['Self','Peer'],messages=self.messages)))
            z.writestr('export_report.json',json.dumps(dict(threads=dict(exported=1,failed=0),
                messages=dict(written=len(self.messages),decodeFailures=0,
                              excludedDisappearingAndRaven=0,skippedByReason={}))))
        return prepare(self.path,self.refs,'1')

    def test_add_only_missing_in_range(self):
        state,rows = self.prepare()
        self.assertEqual(set(state['known']),{'10','11','12'})
        self.assertEqual([r['message_id'] for r in rows],['12'])
        self.assertEqual(rows[0]['person_id'],'2')
        self.assertNotIn('test',json.dumps(state))

    def test_direction_conflict(self):
        self.messages[1]['senderName']='Self'
        with self.assertRaisesRegex(ValueError,'ReferenceConflict'):
            self.prepare()

    def test_secret_and_replay(self):
        self.messages[2]['text']='password: example'
        _,rows=self.prepare()
        self.assertNotIn('body',rows[0])
        self.refs.append(dict(self.refs[1],message_id='12',sec=START_MS//1000+2))
        self.assertEqual(self.prepare()[1],[])

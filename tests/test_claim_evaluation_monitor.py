from copy import deepcopy
from datetime import datetime,timezone
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import json
from scripts.watch_claim_evaluation import Monitor,ROOT,read_state,process_alive
import os


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.now=1800000000
        self.state=dict(status='running',pid=123,total=1554,completed=50,errors=[],resumed_at=datetime.fromtimestamp(self.now-60,timezone.utc).isoformat(),updated_at=datetime.fromtimestamp(self.now,timezone.utc).isoformat())

    def test_healthy_state_is_silent_and_original_unmodified(self):
        original=deepcopy(self.state);self.assertEqual(Monitor().inspect(self.state,self.now,True),[]);self.assertEqual(self.state,original)

    def test_actual_local_state_reader_and_live_process(self):
        with TemporaryDirectory(dir=ROOT/'tests') as temporary:
            path=Path(temporary)/'state.json';path.write_text(json.dumps(self.state),encoding='utf-8')
            self.assertEqual(read_state(path),self.state)
        if os.name=='nt':self.assertTrue(process_alive(os.getpid()))

    def test_new_error_alert_is_once_and_survives_restart(self):
        self.state['errors']=[dict(index=12,error='fixture',attempt=1,retry_scheduled=True)]
        m=Monitor();alerts=m.inspect(self.state,self.now,True)
        self.assertEqual([x['kind'] for x in alerts],['claim_error']);self.assertIn('12',alerts[0]['message'])
        self.assertEqual(m.inspect(self.state,self.now+5,True),[])
        self.assertEqual(Monitor([a['id'] for a in alerts]).inspect(self.state,self.now+5,True),[])

    def test_stopped_process_and_stale_heartbeat_are_detected(self):
        m=Monitor();self.assertIn('process_exited',[a['kind'] for a in m.inspect(self.state,self.now,False)])
        self.assertIn('stale_heartbeat',[a['kind'] for a in Monitor().inspect(self.state,self.now+121,True)])
        self.state['status']='stopped_on_error';self.assertIn('run_stopped',[a['kind'] for a in Monitor().inspect(self.state,self.now)])

    def test_stalled_progress_and_completed_notifications(self):
        m=Monitor();m.inspect(self.state,self.now,True)
        self.state['updated_at']=datetime.fromtimestamp(self.now+601,timezone.utc).isoformat()
        self.assertIn('no_progress',[a['kind'] for a in m.inspect(self.state,self.now+601,True)])
        self.state['status']='completed';self.state['completed']=1554
        self.assertIn('completed',[a['kind'] for a in m.inspect(self.state,self.now+602)])


if __name__=='__main__':unittest.main()

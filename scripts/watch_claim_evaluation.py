"""Local error alerts for an already authorized evaluation; no model calls."""
import argparse
import ctypes
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
DEFAULT=ROOT/'runs/agent'


def timestamp():return datetime.now(timezone.utc).isoformat()


def read_state(path):
    # FILE_SHARE_DELETE prevents a monitoring read from blocking the worker's
    # atomic replacement of run_state.json on Windows.
    if os.name!='nt':return json.loads(path.read_text(encoding='utf-8'))
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[ctypes.c_wchar_p,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_void_p,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_void_p]
    kernel.CreateFileW.restype=ctypes.c_void_p
    kernel.ReadFile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_ulong,ctypes.POINTER(ctypes.c_ulong),ctypes.c_void_p]
    kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    handle=kernel.CreateFileW(str(path),0x80000000,7,None,3,0x80,None)
    if handle==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    pieces=[]
    try:
        while True:
            buffer=ctypes.create_string_buffer(65536);count=ctypes.c_ulong()
            if not kernel.ReadFile(handle,buffer,len(buffer),ctypes.byref(count),None):raise ctypes.WinError(ctypes.get_last_error())
            if not count.value:break
            pieces.append(buffer.raw[:count.value])
    finally:kernel.CloseHandle(handle)
    return json.loads(b''.join(pieces).decode('utf-8'))


def save(path,value):
    temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');temporary.replace(path)


def process_alive(pid):
    if os.name!='nt':return None
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[ctypes.c_ulong,ctypes.c_int,ctypes.c_ulong];kernel.OpenProcess.restype=ctypes.c_void_p
    kernel.GetExitCodeProcess.argtypes=[ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong)]
    kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    handle=kernel.OpenProcess(0x1000,False,int(pid))
    if not handle:return False if ctypes.get_last_error()==87 else None
    try:
        status=ctypes.c_ulong()
        return status.value==259 if kernel.GetExitCodeProcess(handle,ctypes.byref(status)) else None
    finally:kernel.CloseHandle(handle)


def popup(message,timeout_ms=60000):
    """Bounded Windows popup. Does not interrupt the evaluation worker."""
    if os.name!='nt':return dict(delivered=False,reason='Windows desktop unavailable')
    user=ctypes.WinDLL('user32',use_last_error=True)
    function=user.MessageBoxTimeoutW
    function.argtypes=[ctypes.c_void_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_uint,ctypes.c_ushort,ctypes.c_ulong]
    function.restype=ctypes.c_int
    result=function(None,message,'TRUEAD — 판정 실행 알림',0x30|0x10000|0x40000,0,timeout_ms)
    return dict(delivered=result!=0,result=result)


class Monitor:
    def __init__(self,seen=None):
        self.seen=set(seen or []);self.completed=None;self.progress_at=None

    def inspect(self,state,now,alive=None):
        alerts=[];status=state.get('status');epoch=state.get('resumed_at',state.get('started_at',''))
        def add(kind,detail,message):
            fingerprint=hashlib.sha256(json.dumps([epoch,kind,detail],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            if fingerprint in self.seen:return
            self.seen.add(fingerprint);alerts.append(dict(id=fingerprint,kind=kind,detail=detail,message=message,detected_at=timestamp()))
        count=state.get('completed',0);total=state.get('total',1554)
        if self.completed!=count or self.progress_at is None:self.completed=count;self.progress_at=now
        for error in state.get('errors',[]):
            add('claim_error',error,f"Claim #{error.get('index')} 실행 오류가 감지됐습니다.\n완료: {count}/{total}\n전체 상태: {status}\n재시도 예약: {error.get('retry_scheduled',False)}\n{str(error.get('error',''))[:550]}")
        if status=='stopped_on_error':
            add('run_stopped',state.get('updated_at'),f"전체 판정 실행이 오류로 멈췄습니다.\n완료: {count}/{total}\n진행 기록: {DEFAULT/'run_state.json'}")
        elif status=='running':
            if alive is False:add('process_exited',state.get('pid'),f"실행 프로세스가 종료됐지만 상태가 running으로 남았습니다.\n완료: {count}/{total}\n실행 기록을 확인해 주세요.")
            updated=state.get('updated_at',state.get('resumed_at',state.get('started_at')))
            if updated:
                age=now-datetime.fromisoformat(updated).timestamp()
                if age>120:add('stale_heartbeat',updated,f"실행 상태 갱신이 2분 넘게 없습니다.\n완료: {count}/{total}\n마지막 갱신: {updated}\n중단 여부 확인이 필요합니다.")
            if now-self.progress_at>600:add('no_progress',count,f"10분 동안 완료 수가 늘지 않았습니다.\n완료: {count}/{total}\n현재 작업이 오래 걸리거나 지연 중일 수 있습니다.")
        elif status=='completed':add('completed',count,f"전체 판정이 완료됐습니다: {count}/{total}\n평가 결과 폴더를 확인해 주세요.")
        return alerts


def watch(out,interval=5):
    out=out.resolve()
    if not out.is_relative_to(ROOT):raise ValueError('Monitor output must stay in workspace')
    import msvcrt
    lock=(out/'watcher.lock').open('a+b');lock.write(b'0');lock.flush();lock.seek(0)
    try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:raise RuntimeError('An error-alert monitor is already running')
    events=out/'watcher_events.jsonl';seen=[]
    if events.exists():
        for line in events.read_text(encoding='utf-8').splitlines():
            try:seen.append(json.loads(line)['id'])
            except (ValueError,KeyError):pass
    monitor=Monitor(seen);pending=[];active=None
    meta=dict(pid=os.getpid(),started_at=timestamp(),poll_seconds=interval,notification='Windows native popup',model_calls=0,state_path=str(out/'run_state.json'))
    def record(value):
        with events.open('a',encoding='utf-8') as stream:stream.write(json.dumps(value,ensure_ascii=False)+'\n')
    def show(batch):
        try:result=popup('\n\n'.join(a['message'] for a in batch)[:6000])
        except Exception as error:result=dict(delivered=False,error=type(error).__name__+': '+str(error))
        save(out/'watcher_last_notification.json',dict(alert_ids=[a['id'] for a in batch],result=result,updated_at=timestamp()))
    save(out/'watcher_state.json',dict(meta,status='running'))
    try:
        while not (out/'STOP_MONITOR').exists():
            state=read_state(out/'run_state.json')
            alerts=monitor.inspect(state,time.time(),process_alive(state['pid']) if state.get('status')=='running' else None)
            for alert in alerts:record(alert)
            pending.extend(alerts)
            if pending and (active is None or not active.is_alive()):
                batch=list(pending);pending.clear();active=threading.Thread(target=show,args=(batch,));active.start()
            save(out/'watcher_state.json',dict(meta,status='running',checked_at=timestamp(),evaluation_status=state.get('status'),completed=state.get('completed'),alerts=len(monitor.seen)))
            if state.get('status') in {'completed','stopped_by_user'}:
                if active:active.join(timeout=65)
                break
            time.sleep(interval)
    finally:
        save(out/'watcher_state.json',dict(meta,status='stopped',stopped_at=timestamp()))
        lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1);lock.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--out',type=Path,default=DEFAULT);parser.add_argument('--test-alert',action='store_true');args=parser.parse_args()
    if args.test_alert:print(json.dumps(popup('알림 테스트입니다. TRUEAD 실행 오류 감시를 설정하고 있습니다. 실제 실행 오류가 아닙니다.',5000),ensure_ascii=False))
    else:watch(args.out)

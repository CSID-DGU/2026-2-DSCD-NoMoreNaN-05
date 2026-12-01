import ctypes
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from claim_verification.agentic.common import ROOT,save,load,_replace_retry


class AtomicIOTests(unittest.TestCase):
    def test_json_roundtrip_and_utf8_bom(self):
        with TemporaryDirectory(dir=ROOT/'tests') as temporary:
            path=Path(temporary)/'state.json';value=dict(text='원본 보존',status='running')
            save(path,value);self.assertEqual(load(path),value)
            path.write_text('{"text":"BOM"}',encoding='utf-8-sig');self.assertEqual(load(path),dict(text='BOM'))

    @unittest.skipUnless(os.name=='nt','Windows sharing semantics')
    def test_real_temporary_windows_lock_is_retried_without_losing_result(self):
        with TemporaryDirectory(dir=ROOT/'tests') as temporary:
            path=Path(temporary)/'state.json';save(path,dict(completed=1))
            kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            kernel.CreateFileW.argtypes=[ctypes.c_wchar_p,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_void_p,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_void_p]
            kernel.CreateFileW.restype=ctypes.c_void_p;kernel.CloseHandle.argtypes=[ctypes.c_void_p]
            # Deliberately omit FILE_SHARE_DELETE to reproduce WinError 5/32.
            handle=kernel.CreateFileW(str(path),0x80000000,1,None,3,0x80,None)
            self.assertNotEqual(handle,ctypes.c_void_p(-1).value)
            released=threading.Event()
            def unlock():time.sleep(.12);kernel.CloseHandle(handle);released.set()
            thread=threading.Thread(target=unlock);thread.start()
            try:save(path,dict(completed=2));self.assertTrue(released.is_set());self.assertEqual(load(path),dict(completed=2))
            finally:thread.join()
            self.assertFalse(list(Path(temporary).glob('*.tmp')))

    def test_unrelated_storage_error_is_not_swallowed(self):
        with patch.object(Path,'replace',side_effect=OSError('fixture storage failure')):
            with self.assertRaisesRegex(OSError,'storage failure'):_replace_retry(Path('fixture'),Path('target'))


if __name__=='__main__':unittest.main()

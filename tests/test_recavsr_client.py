import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from pathlib import Path
from uuid import uuid4

from studio import recavsr_client as c
from studio.upscale_jobs import UpscaleJobs
from studio.app import TaskManager
from fastapi import HTTPException


class ReCaVSRBridge(unittest.TestCase):
    def test_pinned_workflow(self):
        graph = c.build_graph('tela-studio/abc.mp4', 2.0, 'tela-studio/abc')
        self.assertEqual(graph['1'], {'class_type': 'LoadVideo', 'inputs': {'file': 'tela-studio/abc.mp4'}})
        self.assertEqual(graph['3']['inputs']['transformer'], 'transformer_int8_convrot.safetensors')
        for key, value in {'video': ['1', 0], 'scale': 2.0, 'decoder': 'flashdecoder', 'kernels': 'fast', 'encoder': 'h264'}.items():
            self.assertEqual(graph['4']['inputs'][key], value)
        self.assertEqual(graph['6']['inputs']['video'], ['4', 0])

    def test_history_result_scope(self):
        prefix = 'tela-studio/upscale_' + uuid4().hex
        good = {'filename': prefix.split('/')[1] + '_00001_.mp4', 'subfolder': 'tela-studio', 'type': 'output'}
        history = {'status': {'status_str': 'success'}, 'outputs': {'6': {'images': [good]}}}
        self.assertEqual(c.output_record(history, prefix), good)
        for bad in [good | {'type': 'input'}, good | {'filename': '../' + good['filename']}, good | {'subfolder': 'other'}]:
            with self.assertRaises(RuntimeError):
                c.output_record(history | {'outputs': {'6': {'images': [bad]}}}, prefix)
        with self.assertRaises(RuntimeError):
            c.output_record(history | {'status': {'status_str': 'error'}}, prefix)

    def test_single_submit_recovery(self):
        class Api:
            calls = 0
            def submit(self, prompt_id, graph):
                self.calls += 1
                self.test.assertEqual(self.state.read()['id'], prompt_id)
                raise c.TransportError('submit connection lost')
            lookups = 0
            def lookup(self, prompt_id):
                self.lookups += 1
                if self.lookups == 1:
                    raise c.TransportError('ComfyUI offline')
                if self.lookups == 2:
                    return 'running', None
                return 'finished', {'finished': prompt_id}
        with tempfile.TemporaryDirectory() as d:
            journal = c.JobRecord(Path(d) / 'job.json')
            fake = Api()
            fake.test, fake.state = self, journal
            job = {'id': str(uuid4())}
            progress = []
            result = c.await_remote(fake, journal, job, {'fixed': {}}, progress.append, sleep=lambda _: None)
            self.assertTrue(any('暂不可达' in msg for msg in progress))
            self.assertEqual(result['finished'], job['id'])
            result = c.await_remote(fake, journal, journal.read(), None, lambda _: None)
            self.assertEqual(result['finished'], job['id'])
            self.assertEqual(fake.calls, 1)

    def test_offline_status_and_shared_task_lock(self):
        tasks = TaskManager()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            worker = UpscaleJobs(tasks, root, root)
            worker.inbox, worker.base = root, 'http://127.0.0.1:1'
            self.assertFalse(worker.status()['available'])
            with patch('studio.app.DEBUG_LOG_FILE', root / 'debug.log'):
                for a, b in [('upscale', 'video'), ('video', 'upscale')]:
                    gate = threading.Event()
                    tasks.start_task(a, 'test', gate.wait, 2)
                    try:
                        with self.assertRaises(HTTPException) as exc:
                            tasks.start_task(b, 'test', lambda: None)
                        self.assertEqual(exc.exception.status_code, 409)
                        if a == 'upscale':
                            with self.assertRaises(HTTPException) as exc:
                                tasks.cancel()
                            self.assertEqual(exc.exception.status_code, 409)
                            self.assertFalse(tasks.cancel_flag)
                    finally:
                        gate.set()
                        deadline = time.monotonic() + 3
                        while tasks.running and time.monotonic() < deadline:
                            time.sleep(0.01)
                    self.assertFalse(tasks.running)

    def test_result_publication_is_separate_from_source(self):
        class Tasks:
            progress_text = ''
            def log(self, _): pass
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'videos').mkdir()
            source = root / 'videos/source.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=64x36:r=24:d=0.25','-c:v','libx264',str(source)],check=True)
            original = source.read_bytes()
            class Api:
                def download_output(self, _, dest): shutil.copy2(source, dest)
            worker = UpscaleJobs(Tasks(), root, root)
            job = {'id':str(uuid4()),'source':source.name,'resolution':'1080p','w':64,'h':36,'fps':'24','audio':True,'seconds':0.25}
            with self.assertRaisesRegex(RuntimeError, '未发布'):
                worker.publish(job, Api(), {})
            self.assertEqual(list((root / 'videos').glob('upscale_*')), [])
            result = worker.publish(job | {'audio':False}, Api(), {})
            meta = json.loads((root / 'videos' / result['name']).with_suffix('.meta.json').read_text())
            self.assertEqual(meta['operation'], 'upscale')
            self.assertNotIn('params', meta)
            self.assertEqual(source.read_bytes(), original)

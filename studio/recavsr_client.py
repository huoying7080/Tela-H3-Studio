"""Narrow client for the deployed ReCaVSR ComfyUI workflow; not a proxy."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

MODEL = 'transformer_int8_convrot.safetensors'
NODES = ('LoadVideo', 'ReCaVSRLoader', 'ReCaVSRUpscale', 'SaveVideo')


class TransportError(RuntimeError):
    pass


def build_graph(input_name: str, scale: float, prefix: str) -> dict:
    return {
        '1': {'class_type': 'LoadVideo', 'inputs': {'file': input_name}},
        '3': {'class_type': 'ReCaVSRLoader', 'inputs': {'transformer': MODEL}},
        '4': {'class_type': 'ReCaVSRUpscale', 'inputs': {
            'model': ['3', 0], 'video': ['1', 0], 'scale': scale, 'color_fix': 'none',
            'seed': 42, 'decoder': 'flashdecoder', 'kernels': 'fast', 'kv_offload': False, 'encoder': 'h264',
        }},
        '6': {'class_type': 'SaveVideo', 'inputs': {
            'video': ['4', 0], 'filename_prefix': prefix, 'format': 'mp4', 'codec': 'h264',
        }},
    }


def output_record(history: dict, prefix: str) -> dict:
    status = history.get('status', {})
    if status.get('status_str') != 'success':
        error = next((str(x[1].get('exception_message', ''))[:240] for x in status.get('messages', [])
                      if isinstance(x, list) and len(x) == 2 and isinstance(x[1], dict) and x[0] == 'execution_error'), '')
        raise RuntimeError(f"ReCaVSR 超分失败{': ' + error if error else ''}。可尝试较短素材或更低档位。")
    folder, stem = prefix.rsplit('/', 1)
    matches = []
    for row in history.get('outputs', {}).get('6', {}).get('images', []):
        if (isinstance(row, dict) and row.get('type') == 'output' and row.get('subfolder') == folder
                and re.fullmatch(re.escape(stem) + r'_[0-9]+_?\.mp4', str(row.get('filename', '')))):
            matches.append({k: row[k] for k in ('filename', 'subfolder', 'type')})
    if len(matches) != 1:
        raise RuntimeError('ReCaVSR 返回的成片不属于本任务或不唯一')
    return matches[0]


class ReCaVSRClient:
    def __init__(self, base_url: str):
        p = urlsplit(base_url)
        if p.scheme not in ('http', 'https') or not p.hostname or p.username or p.password or p.path not in ('', '/') or p.query or p.fragment:
            raise ValueError('无效的 ReCaVSR 服务配置')
        self.url = base_url.rstrip('/')

    def _request(self, method, path, *, data=None, params=None, dest=None):
        with requests.Session() as session:
            session.trust_env = False
            try:
                with session.request(method, self.url + path, json=data, params=params, stream=dest is not None,
                                     timeout=(4, 40 if dest is not None else 8), allow_redirects=False) as response:
                    if not 200 <= response.status_code < 300:
                        if response.status_code >= 500:
                            raise TransportError('ReCaVSR 服务暂不可用')
                        raise RuntimeError(f'ReCaVSR 接口拒绝请求（HTTP {response.status_code}）')
                    if dest is not None:
                        with dest.open('wb') as out:
                            for chunk in response.iter_content(1024 * 1024):
                                out.write(chunk)
                        return
                    return response.json()
            except (requests.RequestException, ValueError) as exc:
                raise TransportError('暂时无法连接或读取 ReCaVSR 服务') from exc

    def ready(self):
        stats = self._request('GET', '/system_stats')
        if not stats.get('devices'):
            raise RuntimeError('ReCaVSR 未报告可用设备')
        for name in NODES:
            spec = self._request('GET', '/object_info/' + name).get(name)
            if not spec:
                raise RuntimeError(f'ReCaVSR 缺少 {name} 节点')
            if name == 'ReCaVSRLoader' and MODEL not in spec.get('input', {}).get('required', {}).get('transformer', [None, {}])[1].get('options', []):
                raise RuntimeError('ReCaVSR 未找到已部署的 INT8 模型')

    def submit(self, prompt_id: str, graph: dict):
        result = self._request('POST', '/prompt', data={'prompt': graph, 'prompt_id': prompt_id})
        if result.get('prompt_id') != prompt_id:
            raise TransportError('未收到预期任务号，等待核对原任务')

    def lookup(self, prompt_id: str):
        hist = self._request('GET', '/history/' + prompt_id).get(prompt_id)
        if hist is not None:
            return 'finished', hist
        queue = self._request('GET', '/queue')
        for kind in ('running', 'pending'):
            if any(len(row) > 1 and row[1] == prompt_id for row in queue.get('queue_' + kind, [])):
                return kind, None
        return 'missing', None

    def download_output(self, record: dict, dest: Path):
        self._request('GET', '/view', params=record, dest=dest)


class JobRecord:
    def __init__(self, path: Path):
        self.path = path

    def read(self):
        try:
            return json.loads(self.path.read_text(encoding='utf8'))
        except FileNotFoundError:
            return None

    def write(self, job: dict):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(job, ensure_ascii=False), encoding='utf8')
        tmp.replace(self.path)

    def clear(self):
        self.path.unlink(missing_ok=True)


def await_remote(client, journal: JobRecord, job: dict, graph: dict | None, progress, sleep=time.sleep):
    """There is at most one submission; an ambiguous submission is only polled."""
    if graph is not None:
        journal.write(job)
        try:
            client.submit(job['id'], graph)
        except TransportError:
            progress('提交响应未确认，正在按原任务号查询')
    missing = 0
    while True:
        try:
            phase, history = client.lookup(job['id'])
        except TransportError:
            progress('ReCaVSR 暂不可达，正在等待原任务，不会重复提交')
            sleep(4)
            continue
        if phase == 'finished':
            return history
        missing = missing + 1 if phase == 'missing' else 0
        if missing >= 20:
            raise RuntimeError('ReCaVSR 未找到原任务，不会自动重复提交；请检查后重试')
        progress({'running': 'ReCaVSR 正在超分', 'pending': 'ReCaVSR 已排队', 'missing': '正在核对 ReCaVSR 任务'}[phase])
        sleep(3)

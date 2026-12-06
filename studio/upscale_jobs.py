"""Submission, recovery and gallery publication for Studio's one remote GPU job."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException

from studio.recavsr_client import (JobRecord, ReCaVSRClient, TransportError, await_remote,
                                   build_graph, output_record)
from studio.upscale import TEMP_DIR, VIDEO_EXTS, UpscaleReq, inspect_source, probe_video, source_url


def _stage(source: Path, target: Path, rotation: int):
    temp = target.with_name(target.stem + '.part' + target.suffix)
    try:
        if rotation:
            _ffmpeg(source, temp, ['-c:v', 'libx264', '-crf', '17', '-c:a', 'aac'])
        else:
            with source.open('rb') as inp, temp.open('xb') as out:
                shutil.copyfileobj(inp, out, 1024 * 1024)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def _ffmpeg(inp: Path, out: Path, options: list[str]):
    try:
        subprocess.run(['ffmpeg', '-nostdin', '-hide_banner', '-v', 'error', '-y',
                        '-protocol_whitelist', 'file,pipe', '-format_whitelist', 'mov,matroska,webm,avi',
                        '-i', str(inp), '-map', '0:v:0',
                        '-map', '0:a:0?', *options, '-movflags', '+faststart', str(out)],
                       check=True, capture_output=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError('视频格式或尺寸转换失败') from exc


class UpscaleJobs:
    def __init__(self, tasks, output_dir: Path, state_dir: Path):
        self.tasks, self.output_dir = tasks, output_dir
        self.base = os.environ.get('RECAVSR_BASE_URL', '')
        self.inbox = Path(os.environ.get('RECAVSR_INPUT_DIR', '/recavsr-input'))
        self.record = JobRecord(state_dir / 'upscale_job.json')
        self.router = APIRouter(prefix='/api/upscale')
        self.router.add_api_route('/status', self.status, methods=['GET'])
        self.router.add_api_route('', self.start, methods=['POST'], status_code=202)

    def _client(self):
        if not self.base or not self.inbox.is_dir() or not os.access(self.inbox, os.W_OK):
            raise RuntimeError('ReCaVSR 服务或专用输入目录未配置')
        return ReCaVSRClient(self.base)

    def status(self):
        try:
            self._client().ready()
        except (RuntimeError, ValueError) as exc:
            return {'available': False, 'message': str(exc)}
        return {'available': True, 'message': 'ReCaVSR 已连接'}

    def start(self, req: UpscaleReq):
        try:
            if self.record.read():
                raise HTTPException(409, '已有未结算的超分任务，请等待恢复原任务')
            path, source, (w, h, scale) = inspect_source(self.output_dir, req)
            client = self._client()
            client.ready()
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc
        job_id = str(uuid4())
        prefix = 'upscale_' + UUID(job_id).hex
        job = {'id': job_id, 'input': prefix + ('.mp4' if source.rotation else path.suffix.lower()),
               'prefix': f'tela-studio/{prefix}', 'source': req.source.name,
               'resolution': req.resolution, 'w': w, 'h': h, 'fps': str(source.fps),
               'seconds': source.seconds, 'audio': source.audio, 'scale': scale}
        self.tasks.start_task('upscale', f'视频超分 · {w}×{h}', self.run, job, client, path, source.rotation)
        return {'ok': True, 'job_id': job_id}

    def resume(self):
        job = self.record.read()
        if job is None:
            return
        # Persisted state is local; verify it belongs to this dedicated inbox before use.
        expected = 'upscale_' + UUID(job['id']).hex
        if job['prefix'] != f'tela-studio/{expected}' or job['input'] not in {expected + e for e in VIDEO_EXTS}:
            raise RuntimeError('超分任务记录无效，请由管理员检查')
        self.tasks.start_task('upscale', '正在恢复视频超分', self.run, job, self._client(), None, 0)

    def progress(self, message: str):
        if self.tasks.progress_text != message:
            self.tasks.progress_text = message
            self.tasks.log(message)

    def run(self, job: dict, client, source: Path | None, rotation: int):
        staged = self.inbox / job['input']
        graph = None
        try:
            if source is not None:
                self.progress('正在准备视频')
                _stage(source, staged, rotation)
                graph = build_graph('tela-studio/' + staged.name, job['scale'], job['prefix'])
            history = await_remote(client, self.record, job, graph, self.progress)
            result = output_record(history, job['prefix'])
            return self.publish(job, client, result)
        finally:
            # await_remote returns/fails only after terminal state, an explicit rejection,
            # or sustained absence from a reachable server. During connection loss it waits.
            staged.unlink(missing_ok=True)
            self.record.clear()

    def publish(self, job, client, result):
        name = f"upscale_{job['resolution']}_{UUID(job['id']).hex}.mp4"
        out = self.output_dir / 'videos' / name
        tmp_dir = self.output_dir / TEMP_DIR
        tmp_dir.mkdir(mode=0o700, exist_ok=True)
        tmp = tmp_dir / (out.stem + '.remote.mp4')
        normalized = tmp_dir / (out.stem + '.norm.mp4')
        metadata_tmp = tmp_dir / (out.stem + '.meta.json')
        try:
            if out.exists():  # Restart after publication but before the journal was cleared.
                media = probe_video(out)
                self._verify(job, media)
                return self._result(name, media)
            self.progress('正在取回并校验 ReCaVSR 成片')
            while True:
                try:
                    client.download_output(result, tmp)
                    break
                except TransportError:
                    self.progress('下载暂不可用，正在等待原任务成片')
                    time.sleep(5)
            media = probe_video(tmp)
            candidate = tmp
            if ((media.width, media.height) != (job['w'], job['h']) or media.codec != 'h264'
                    or media.rotation or (media.audio and media.audio_codec != 'aac')):
                opts = ['-c:v', 'copy']
                if (media.width, media.height) != (job['w'], job['h']) or media.codec != 'h264' or media.rotation:
                    opts = ['-vf', f"scale={job['w']}:{job['h']},setsar=1", '-c:v', 'libx264', '-crf', '16', '-pix_fmt', 'yuv420p']
                _ffmpeg(tmp, normalized, opts + ['-c:a', 'copy' if media.audio_codec == 'aac' else 'aac'])
                candidate, media = normalized, probe_video(normalized)
            self._verify(job, media)
            info = self._result(name, media)
            metadata_tmp.write_text(json.dumps({**info, 'operation': 'upscale', 'resolution': job['resolution'],
                                                 'source': job['source']}, ensure_ascii=False), encoding='utf8')
            metadata_tmp.replace(out.with_suffix('.meta.json'))
            os.link(candidate, out)
            return info
        finally:
            for path in (tmp, normalized, metadata_tmp):
                path.unlink(missing_ok=True)

    @staticmethod
    def _verify(job, media):
        from fractions import Fraction
        if ((media.width, media.height) != (job['w'], job['h']) or media.audio != job['audio']
                or abs(float(media.fps / Fraction(job['fps'])) - 1) > 0.002
                or abs(media.seconds - job['seconds']) > max(0.15, 2 / float(media.fps))):
            raise RuntimeError('超分成片尺寸、帧率、时长或音轨不符合输入，未发布到作品库')

    @staticmethod
    def _result(name, media):
        return {'kind': 'video', 'name': name, 'url': source_url('video', name),
                'size': f'{media.width}×{media.height}', 'seconds': round(media.seconds, 3)}

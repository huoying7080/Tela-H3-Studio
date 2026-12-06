"""Studio media selection and validation for ReCaVSR."""
import json
import os
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from starlette.staticfiles import StaticFiles

PRESETS = {"1080p": (1920, 1080), "2k": (2560, 1440), "4k": (3840, 2160)}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
SOURCE_DIRS = {"video": "videos", "swap": "swaps", "upload": "uploads"}
TEMP_DIR = ".upscale-tmp"


class SourceRef(BaseModel):
    kind: Literal["video", "swap", "upload"]
    name: str


class UpscaleReq(BaseModel):
    source: SourceRef
    resolution: Literal["1080p", "2k", "4k"]


@dataclass(frozen=True)
class Media:
    width: int
    height: int
    fps: Fraction
    seconds: float
    audio: bool
    rotation: int
    codec: str
    audio_codec: str


class PublicOutputs(StaticFiles):
    def get_path(self, scope):
        path = super().get_path(scope)
        if path.split(os.sep)[0] == TEMP_DIR:
            raise HTTPException(404)
        return path


def compute_upscale_target(width: int, height: int, resolution: str) -> tuple[int, int, float]:
    if width < 2 or height < 2 or resolution not in PRESETS:
        raise ValueError("无效的视频尺寸或分辨率档位")
    max_w, max_h = PRESETS[resolution]
    if height > width:
        max_w, max_h = max_h, max_w
    scale = min(Fraction(max_w, width), Fraction(max_h, height))
    if scale <= 1:
        raise ValueError("源视频已达到或超过该档位，请选择更高分辨率")
    if scale > 8:
        raise ValueError("该档位需要超过 ReCaVSR 的 8 倍放大上限")
    even = lambda n: max(2, 2 * round(n * scale / 2))
    return min(max_w, even(width)), min(max_h, even(height)), float(scale)


def resolve_upscale_source(output_root: Path, kind: str, name: str) -> Path:
    ext = Path(name).suffix.lower()
    if (kind not in SOURCE_DIRS or not name or name.startswith('.') or Path(name).name != name
            or '\\' in name or '\x00' in name or ext not in (VIDEO_EXTS if kind == 'upload' else {'.mp4'})
            or name.lower().endswith('_orig_ref.mp4')):
        raise ValueError("无效的视频来源")
    root = output_root.resolve()
    folder = root / SOURCE_DIRS[kind]
    candidate = folder / name
    if folder.is_symlink() or candidate.is_symlink() or not candidate.is_file():
        raise ValueError("找不到指定视频")
    return candidate


def source_url(kind: str, name: str) -> str:
    return f"/outputs/{SOURCE_DIRS[kind]}/{quote(name, safe='')}"


def list_sources(output_root: Path, offset: int) -> dict:
    entries = []
    for kind in ("video", "swap"):
        folder = output_root / SOURCE_DIRS[kind]
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            try:
                candidate = resolve_upscale_source(output_root, kind, path.name)
                entries.append((candidate.stat().st_mtime_ns, kind, path.name))
            except (OSError, ValueError):
                continue
    entries.sort(reverse=True)
    return {"items": [{"source": {"kind": kind, "name": name}, "url": source_url(kind, name)}
                      for _, kind, name in entries[offset:offset + 40]],
            "next_offset": offset + 40 if offset + 40 < len(entries) else None}


def probe_video(path: Path) -> Media:
    try:
        raw = subprocess.check_output([
            'ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe',
            '-format_whitelist', 'mov,matroska,webm,avi', '-show_entries',
            "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate:stream_disposition=attached_pic:stream_side_data=rotation",
            "-of", "json", str(path),
        ], stderr=subprocess.DEVNULL, timeout=20)
        data = json.loads(raw)
        video = next(s for s in data["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic"))
        rotation = next((int(x["rotation"]) % 360 for x in video.get("side_data_list", []) if "rotation" in x), 0)
        w, h = int(video["width"]), int(video["height"])
        fps = Fraction(video["avg_frame_rate"])
        seconds = float(data["format"]["duration"])
        if min(w, h, fps, seconds) <= 0:
            raise ValueError
        if rotation in (90, 270):
            w, h = h, w
        audio = next((s for s in data['streams'] if s['codec_type'] == 'audio'), None)
        return Media(w, h, fps, seconds, audio is not None, rotation, video['codec_name'], audio.get('codec_name', '') if audio else '')
    except (OSError, subprocess.SubprocessError, StopIteration, KeyError, ValueError, ZeroDivisionError) as exc:
        raise ValueError("无法读取有效的视频，请检查格式或文件是否完整") from exc


def inspect_source(root: Path, req: UpscaleReq) -> tuple[Path, Media, tuple[int, int, float]]:
    path = resolve_upscale_source(root, req.source.kind, req.source.name)
    media = probe_video(path)
    return path, media, compute_upscale_target(media.width, media.height, req.resolution)


async def store_upload(root: Path, chunks, extension: str, limit: int) -> dict:
    name = f"upscale_source_{uuid4().hex}{extension}"
    tmp, dest = root / TEMP_DIR / name, root / "uploads" / name
    tmp.parent.mkdir(exist_ok=True, mode=0o700)
    size = 0
    try:
        with tmp.open("xb") as out:
            async for chunk in chunks:
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, "上传超过视频超分体积上限")
                out.write(chunk)
        media = probe_video(tmp)
        tmp.replace(dest)
        return {"source": {"kind": "upload", "name": name}, "url": source_url("upload", name),
                "width": media.width, "height": media.height}
    finally:
        tmp.unlink(missing_ok=True)


def input_routes(root: Path) -> APIRouter:
    router = APIRouter(prefix="/api/upscale")

    @router.get("/sources")
    def sources(offset: int = 0):
        return list_sources(root, max(0, offset))

    @router.post("/preview")
    def preview(req: UpscaleReq):
        try:
            _, media, (w, h, _) = inspect_source(root, req)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"width": media.width, "height": media.height, "target_width": w, "target_height": h}

    @router.post("/upload")
    async def upload(request: Request, extension: str):
        extension = extension.lower()
        if extension not in VIDEO_EXTS:
            raise HTTPException(400, "请选择 MP4、MOV、MKV、WebM 或 AVI 视频")
        limit = int(os.environ.get("TELA_UPSCALE_UPLOAD_MAX_BYTES", str(1024**3)))
        if int(request.headers.get("content-length", 0)) > limit:
            raise HTTPException(413, "上传超过视频超分体积上限")
        try:
            return await store_upload(root, request.stream(), extension, limit)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    return router

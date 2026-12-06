import subprocess
import tempfile
import unittest
from pathlib import Path

from studio import upscale as u


class UploadBounds(unittest.IsolatedAsyncioTestCase):
    async def test_size_limit_and_invalid_video_are_not_published(self):
        async def chunks():
            yield b'123'
            yield b'456'
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'uploads').mkdir()
            with self.assertRaises(u.HTTPException) as exc:
                await u.store_upload(root, chunks(), '.mp4', 4)
            self.assertEqual(exc.exception.status_code, 413)
            with self.assertRaises(ValueError):
                await u.store_upload(root, chunks(), '.mp4', 8)
            self.assertEqual(list((root / u.TEMP_DIR).iterdir()), [])
            self.assertEqual(list((root / 'uploads').iterdir()), [])


class UpscaleInputs(unittest.TestCase):
    def test_preset_sizes(self):
        self.assertEqual(u.compute_upscale_target(640, 360, "1080p"), (1920, 1080, 3))
        self.assertEqual(u.compute_upscale_target(720, 1280, "2k"), (1440, 2560, 2))
        self.assertEqual(u.compute_upscale_target(640, 640, "1080p"), (1080, 1080, 1.6875))
        self.assertEqual(u.compute_upscale_target(1280, 720, "4k"), (3840, 2160, 3))
        self.assertEqual(u.compute_upscale_target(1120, 640, "1080p")[:2], (1890, 1080))
        with self.assertRaises(ValueError):
            u.compute_upscale_target(1920, 1080, "1080p")
        with self.assertRaises(ValueError):
            u.compute_upscale_target(64, 64, "4k")

    def test_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "videos").mkdir()
            (root / "swaps").mkdir()
            (root / "swaps/new.mp4").touch()
            self.assertEqual(u.resolve_upscale_source(root, "swap", "new.mp4"), root / "swaps/new.mp4")
            (root / "videos/linked.mp4").symlink_to(root / "swaps/new.mp4")
            (root / "videos/exclude_orig_ref.mp4").touch()
            for bad in ["../swaps/new.mp4", "linked.mp4", "exclude_orig_ref.mp4"]:
                with self.assertRaises(ValueError):
                    u.resolve_upscale_source(root, "video", bad)
            for i in range(45):
                (root / "videos" / f"video-{i}.mp4").touch()
            first, second = u.list_sources(root, 0), u.list_sources(root, 40)
            self.assertEqual((len(first["items"]), first["next_offset"], len(second["items"])), (40, 40, 6))

    def test_probe_rotation_and_reject_nonvideo(self):
        with tempfile.TemporaryDirectory() as temp:
            first = Path(temp) / "base.mp4"
            rotated = Path(temp) / "rotated.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=96x64:r=24:d=0.25", "-c:v", "libx264", str(first)], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", str(first), "-c", "copy", str(rotated)], check=True)
            self.assertEqual((u.probe_video(rotated).width, u.probe_video(rotated).height), (64, 96))
            with self.assertRaises(ValueError):
                u.probe_video(Path(temp) / "missing.mp4")

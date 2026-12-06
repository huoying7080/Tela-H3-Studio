# ReCaVSR video upscaling in Studio

Studio can send an uploaded clip or a saved video/swap to an existing ComfyUI instance with ReCaVSR installed. Open **视频超分** (Video Upscale), choose a source and an output preset, then confirm the displayed dimensions and submit. **送去视频超分** selects the current video from the stage without submitting it. The output is saved as a new video in Recent Works; the original is not overwritten.

## Setup

- Install FFmpeg and FFprobe on the Studio host and make them available on PATH.
- Install the ReCaVSR nodes in ComfyUI and make `transformer_int8_convrot.safetensors` available to the ReCaVSR loader. Studio expects ComfyUI's `LoadVideo`, `ReCaVSRLoader`, `ReCaVSRUpscale` and `SaveVideo` nodes.
- Set `RECAVSR_BASE_URL` to the ComfyUI base address reachable from the Studio server, for example `http://comfyui:8188` on a private container network. There is no browser-side redirect to ComfyUI.
- Create `tela-studio` inside ComfyUI's input directory. Set `RECAVSR_INPUT_DIR` to the path by which **Studio** reaches that same directory; it must be writable by Studio and readable by ComfyUI. If using containers, share just this subdirectory.
- Set `TELA_STUDIO_STATE_DIR` to a persistent writable directory if the application directory is read-only. Back it up privately; it holds Studio settings as well as the in-flight upscale job record.

Presets fit the source inside 1920×1080, 2560×1440, or 3840×2160; portrait sources use transposed bounds. Upscaling accepts up to 8× enlargement, and the dedicated uploader defaults to 1 GiB per clip (`TELA_UPSCALE_UPLOAD_MAX_BYTES`). Studio uses the same single-job lock for H3 generation and upscaling, but it cannot coordinate with other users submitting to ComfyUI. Studio does not cancel remote jobs. After losing a connection, it checks the original job ID rather than automatically submitting again.

Studio has no built-in login. Only allow trusted users to reach it and keep ComfyUI on a private network.

## Tests

From the repository root, with Studio's Python dependencies and FFmpeg installed:

```sh
python -m unittest discover -s tests -p 'test_*.py' -v
node --test tests/upscale-ui.test.cjs
```

The optional browser smoke test uses Node.js 22 and a local Chromium. Supply a running test instance with ReCaVSR available, at least one recent video, and at least one saved swap. Provide a short 960×540 MP4 fixture. The smoke test uploads the fixture but does not submit GPU work. Optionally set `UPSCALE_RESULT` to the name of an existing 1920×1080 upscale to test gallery playback.

```sh
CHROME=/path/to/chromium STUDIO_URL=http://127.0.0.1:17860 \
  VIDEO_FIXTURE=/path/to/fixture.mp4 node tests/upscale-browser.cjs
```

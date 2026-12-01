# Optional pinned local backends

Do not automatically clone, install or execute an unreviewed upstream. Reuse the user's approved existing checkout, verify its revision and tracked-file cleanliness, and run only the required adapter. Use FFmpeg from PATH. No cloud LLM, no cloud ASR, no login credential requests. Model weight downloads require authorization.

## FunASR / audio-transcriber (MIT)

Upstream: https://github.com/zxkane/audio-transcriber

Pinned commit: `759c3c6db646817bf94490ce9f73e8c6865462dd`. The adapter invokes `plugins/audio-transcriber/skills/audio-transcribe/scripts/transcribe.py` with `--phase1-only`, avoiding its optional LLM phase. Use the separately configured Python environment with upstream dependencies, CUDA and compatible PyTorch. If the adapter fails, the pipeline falls back to faster-whisper and records child errors in the log. Do not install optional MiMo models.

```powershell
$env:VIDEO_ASR_REPO = "D:/video-upstream/audio-transcriber"
$env:VIDEO_ASR_PYTHON = "D:/video-upstream/asr-venv/Scripts/python.exe"
python scripts/raw_pipeline.py "D:/videos/lecture.mp4" --out "D:/output/lecture" --hotwords "CFD RANS OpenFOAM"
```

The `--speakers` option is passed to FunASR when supplied. The fallback preserves start/end times but does not perform speaker diarization. CPU fallback is bounded; no automatic downgrade of model size.

## Bilibili comment adapter (MIT)

Upstream: https://github.com/DavidLearning1023/bilibili-video-analysis-summary

Pinned commit: `75d3c8c31c9fc94a3cbaba9cf574681231a1b113`. Only the existing `scripts/fetch_video.py` comment interface is used. The adapter requests hot/time samples (defaults 120/240), deduplicates by comment ID and preserves sample limitations. It does not perform semantic filtering. Upstream can silently return partial pages; coverage remains unverified. Do not configure credentials automatically or bypass access controls. Stop further collection if a sample is partial/unavailable.

```powershell
$env:VIDEO_BILI_REPO = "D:/video-upstream/bili-analysis"
python scripts/raw_pipeline.py "https://www.bilibili.com/video/BVxxxxxxxxxx" --out "D:/output/bili" --comments
```

Both adapters can also be invoked directly with `python scripts/study_pipeline.py --help`. Third-party source is not bundled. Existing checkout, dependencies and permission to use the media are the user's responsibility.

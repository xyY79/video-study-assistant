# Video Study Assistant V1.2 — raw acquisition

Independent V1 maintenance line based on V1.1, not a continuation of V2.1. V2.1 remains on `main` and `v2-knowledge-refinement`. This branch deliberately removes all agent-based editing, semantic review, summarization, learning aids and content selection. It imports only the deterministic ASR and comment adapters from V2.

## Installation (Windows)

Use Python 3.10+ and an existing authorized environment; install requirements with `python -m pip install -r requirements.txt` if approved. Put FFmpeg on PATH for FunASR and online processing. Model weights may download on first use; configure and cache them before unattended runs. The default `large-v3` favors ASR quality, not LLM cost; explicitly select `--model small` on resource-limited machines. `--device auto` tries GPU, then CPU; `--device cuda` is strict in the unified pipeline. No paid LLM or cloud ASR is called.

Optional pinned FunASR and Bilibili comment checkouts are documented in [references/integrations.md](references/integrations.md). Configure once using environment variables `VIDEO_ASR_REPO`, `VIDEO_ASR_PYTHON`, `VIDEO_BILI_REPO` or CLI flags. The upstream ASR is invoked with `--phase1-only`.

## Run one command

```powershell
python scripts/raw_pipeline.py "D:/videos/lecture.mp4" --out "D:/output/lecture"
python scripts/raw_pipeline.py "D:/videos/course" --out "D:/output/course" --model large-v3
python scripts/raw_pipeline.py "D:/videos/existing.txt" --out "D:/output/existing"
python scripts/raw_pipeline.py "https://www.bilibili.com/video/BVxxxxxxxxxx" --out "D:/output/bili" --comments
```

Replace the example BV. `--comments` is opt-in and requires the configured pinned comment checkout. Use `--reuse-sidecars` for a verified matching same-stem transcript beside a local media file (priority JSON/TXT/MD/SRT/VTT); otherwise provide the existing transcript explicitly. A mixed input folder processes media only; a folder with only transcripts processes those. Output must be outside the input folder. A Bilibili URL with an explicit `p=` selects that page; otherwise enumerate the collection as reported by yt-dlp. Ambiguous/unavailable entries block enumeration rather than silently renumber or omit them. Distinguish page numbers within a single BV from collection order across BVs. No duration-based exclusion of suspected placeholders.

## Output and resume

- Per item: `底稿-第N集-Title-0001.md` and `raw/0001.json`. Raw JSON contains source identity, backend, original transcript text, start/end milliseconds where available, and speaker where available. The Markdown is a deterministic rendering, not a cleaned lecture. Existing plain text may not contain end timestamps or speakers.
- `comments/BV....json`: optional raw sampled comments, deduplicated by ID; coverage and errors retained; not an exhaustive collection. No comment quality judgment. Partial/unavailable comments do not block transcripts. A cached partial sample is preserved; use a new output folder for fresh collection.
- `manifest.json`, `status-*.json`, `pipeline.log`, `.work/`: internal evidence, frozen sources, cached download data. Only one compact status line goes to the agent. Media is not auto-deleted. Run again with the same source and output to reuse completed artifacts or retry failed items. Existing artifacts are never replaced; changed input or conflicts require a new output folder. If interrupted, verify no process owns `.running` before removing that lock. Use a filesystem supporting hard links (e.g. NTFS or ext4); otherwise publishing fails without replacing files.
- Provided subtitles are preferred for the selected language (not automatic_captions). Parseability and an end-time coverage heuristic (80% when duration is known) are mechanical checks, not proof of human authorship, completeness or correctness. If unusable, local ASR is used. Online media acquisition uses `bestaudio/best` to minimize bandwidth. Cached verified audio is reused on retry.

The optional inherited `scripts/md_to_epub.py` utility is separate from this pipeline and must only be run on an explicitly selected Markdown file. No semantic processing is included in V1.2.

## Verification

`python -m unittest discover -s tests -v` exercises local raw conversion, exact preservation, collision guards, resume, mocked download/subtitle/ASR and optional comment behavior. Real Bilibili access, GPU inference, and Windows installation require environment-specific smoke testing. Do not treat mocks as evidence of actual ASR accuracy, network access, or token billing.

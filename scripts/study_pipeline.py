#!/usr/bin/env python3
"""Pinned local ASR and optional comment adapters for V1.2."""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

AUDIO_REV = "759c3c6db646817bf94490ce9f73e8c6865462dd"
BILI_REV = "75d3c8c31c9fc94a3cbaba9cf574681231a1b113"
AUDIO_SCRIPT = "plugins/audio-transcriber/skills/audio-transcribe/scripts/transcribe.py"
BILI_SCRIPT = "scripts/fetch_video.py"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
        out.write("\n")


def pinned_script(repo, rev, script):
    repo = Path(repo).resolve()
    head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    dirty = subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"], text=True).strip()
    if head != rev or dirty:
        raise ValueError("Upstream checkout must be clean and pinned to " + rev)
    path = repo / script
    if not path.is_file():
        raise ValueError("Missing upstream script: " + str(path))
    return path


def run_asr(args):
    script = pinned_script(args.repo, AUDIO_REV, AUDIO_SCRIPT)
    source = Path(args.source).resolve(strict=True)
    output = Path(args.output).resolve()
    if output.exists():
        raise FileExistsError(output)
    python = str(Path(args.python).resolve()) if args.python != sys.executable else sys.executable
    with tempfile.TemporaryDirectory() as temp:
        audio = Path(temp)/"audio.wav"
        raw = Path(temp)/"raw.json"
        subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(source),"-ar","16000","-ac","1","-sample_fmt","s16",str(audio)], check=True)
        cmd = [python,str(script),str(audio),"--lang","zh","--phase1-only","--skip-preprocess","--json-out",str(raw)]
        if args.hotwords:
            hotword_path = Path(args.hotwords)
            cmd += ["--hotwords", str(hotword_path.resolve()) if hotword_path.is_file() else args.hotwords]
        if args.speakers:
            cmd += ["--num-speakers", str(args.speakers)]
        if args.device:
            cmd += ["--device",args.device]
            if args.device == "cpu":
                cmd += ["--batch-size","60"]
        subprocess.run(cmd, cwd=temp, check=True)
        rows = read_json(raw)
        if not isinstance(rows,list) or not any(str(r.get("text") or "").strip() for r in rows):
            raise ValueError("Empty or invalid ASR output")
        write_json(output, rows)


def merge_comments(samples):
    merged, coverage = {}, []
    for lane, limit, data in samples:
        comments = data.get("comments") or []
        coverage.append(dict(sort=lane, requested_top=limit, returned_top=sum(not c.get("is_reply") for c in comments), returned_replies=sum(bool(c.get("is_reply")) for c in comments), reported_total=data.get("comments_total"), completeness="unverified"))
        for c in comments:
            rid = c.get("rpid")
            if rid is None:
                continue
            key = str(rid)
            if key not in merged:
                merged[key] = {k:c.get(k) for k in ("rpid","content","likes","rcount","is_reply","ctime","kind","pictures","emotes")}
                merged[key]["sorts"] = []
            if lane not in merged[key]["sorts"]:
                merged[key]["sorts"].append(lane)
    return {"coverage":coverage, "unique_comments":len(merged), "limits":"Sample only; upstream embeds up to three replies per parent and omits parent IDs. Image contents not examined.", "comments":list(merged.values())}


def run_comments(args):
    script = pinned_script(args.repo, BILI_REV, BILI_SCRIPT)
    if Path(args.output).exists():
        raise FileExistsError(args.output)
    if not re.fullmatch(r"BV[0-9A-Za-z]{10}",args.bvid):
        raise ValueError("Pass a resolved BV ID")
    samples, errors = [], []
    for lane, limit in (("hot",args.hot),("time",args.recent)):
        if limit <= 0:
            raise ValueError("Both sample budgets must be positive")
        with tempfile.TemporaryDirectory() as temp:
            try:
                subprocess.run([sys.executable,str(script),args.bvid,"--no-subtitle","--sort",lane,"--comments",str(limit),"--out",temp],cwd=temp,check=True)
                samples.append((lane,limit,read_json(Path(temp)/(args.bvid+".json"))))
            except (OSError, ValueError, subprocess.CalledProcessError) as exc:
                errors.append({"sort":lane,"error":type(exc).__name__})
                break  # do not keep requesting after a possible access restriction
    result = merge_comments(samples)
    result.update(bvid=args.bvid, errors=errors, status="sampled" if len(samples)==2 and all(c["returned_top"]>0 for c in result["coverage"]) else "partial_or_unavailable")
    write_json(args.output,result)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("asr"); a.add_argument("source"); a.add_argument("output"); a.add_argument("--repo",required=True); a.add_argument("--python",default=sys.executable); a.add_argument("--hotwords"); a.add_argument("--speakers",type=int); a.add_argument("--device")
    a=sub.add_parser("comments"); a.add_argument("bvid"); a.add_argument("output"); a.add_argument("--repo",required=True); a.add_argument("--hot",type=int,default=120); a.add_argument("--recent",type=int,default=240)
    args=p.parse_args()
    if args.cmd=="asr": run_asr(args)
    else: run_comments(args)


if __name__=="__main__":
    main()

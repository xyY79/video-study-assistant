#!/usr/bin/env python3
"""V1.2: deterministic acquisition only; no LLM API or semantic editing."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse, parse_qs

HERE = Path(__file__).resolve().parent
MEDIA = set('.mp4 .mkv .avi .mov .flv .wmv .webm .m4a .mp3 .aac .wav .flac .m4s .ts .opus .ogg'.split())
TEXT = {'.txt', '.md', '.json', '.srt', '.vtt'}
BV = re.compile(r'BV[0-9A-Za-z]{10}')
YTDLP = [sys.executable, '-m', 'yt_dlp', '--ignore-config', '--no-progress', '--encoding', 'utf-8', '--retries', '2', '--fragment-retries', '2', '--socket-timeout', '30']


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def json_text(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + '\n'


def publish(path, content):
    """Publish completed data without replacing any existing file (NTFS/ext4)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(content.encode('utf-8')); f.flush(); os.fsync(f.fileno())
        except BaseException:
            f.close(); temp.unlink(missing_ok=True); raise
    try:
        os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def checked_publish(path, content):
    if path.exists():
        if path.read_bytes() != content.encode('utf-8'):
            raise ValueError('Existing artifact differs; choose a new output directory')
    else:
        publish(path, content)


def execute(cmd, log, capture=False):
    with log.open('a', encoding='utf-8') as f:
        f.write('\n$ ' + str(cmd[0:3]) + '\n'); f.flush()
        result = subprocess.run(cmd, stdout=subprocess.PIPE if capture else f, stderr=f, check=True, encoding='utf-8', errors='replace')
    return result.stdout


def stamp(value):
    parts = value.replace(',', '.').split(':')
    h, m, s = (['0'] + parts) if len(parts) == 2 else parts
    return round((int(h)*3600+int(m)*60+float(s))*1000)


def fmt(ms):
    if ms is None:
        return ''
    h, r = divmod(ms, 3600000); m, r = divmod(r, 60000); s, r = divmod(r, 1000)
    return f'[{h:02}:{m:02}:{s:02}.{r:03}] '


def rows_from(path):
    source = path.read_text(encoding='utf-8-sig')
    rows = []
    if path.suffix.lower() == '.json':
        obj = json.loads(source)
        if isinstance(obj, dict):
            if 'segments' in obj: obj = obj['segments']
            elif 'body' in obj: obj = obj['body']
            else: obj = obj['transcript']['lines']
        for r in obj:
            if 'text' in r:
                rows.append(dict(text=r['text'], start_ms=r.get('start_ms'), end_ms=r.get('end_ms'), speaker=r.get('speaker')))
            else:
                rows.append(dict(text=r['content'], start_ms=round(r['from']*1000), end_ms=round(r['to']*1000), speaker=None))
    elif path.suffix.lower() in {'.srt', '.vtt'}:
        for block in re.split(r'\n\s*\n', source.replace('\r\n', '\n')):
            m = re.search(r'(?m)^((?:\d+:)?\d{2}:\d{2}[.,]\d+)\s+-->\s+((?:\d+:)?\d{2}:\d{2}[.,]\d+).*$', block)
            if m: rows.append(dict(text=block[m.end():].strip('\n'), start_ms=stamp(m[1]), end_ms=stamp(m[2]), speaker=None))
    else:
        for line in source.splitlines():
            m = re.match(r'^\s*[\[(\uFF08](\d+:\d{2}:\d{2}(?:\.\d+)?)[\])\uFF09]\s*(.*)$', line)
            rows.append(dict(text=m[2] if m else line, start_ms=stamp(m[1]) if m else None, end_ms=None, speaker=None))
    rows = [r for r in rows if isinstance(r['text'], str) and r['text'].strip()]
    if not rows: raise ValueError('Empty transcript')
    for r in rows:
        a, b = r['start_ms'], r['end_ms']
        if any(t is not None and (not isinstance(t, int) or t < 0) for t in (a, b)) or (a is not None and b is not None and a > b):
            raise ValueError('Invalid timestamps')
    return rows


def fingerprint(path):
    with path.open('rb') as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(1024*1024), b''): h.update(block)
    return h.hexdigest()


def natural(path):
    return [int(s) if s.isdigit() else s.casefold() for s in re.split(r'(\d+)', path.name)]


def online(url):
    u = urlparse(url)
    return u.scheme == 'https' and u.hostname in {'www.bilibili.com', 'bilibili.com', 'm.bilibili.com', 'space.bilibili.com', 'b23.tv'} and not u.username


def entry_url(info):
    url = info.get('webpage_url') or info.get('original_url') or info.get('url') or ''
    vid = str(info.get('id', '')); b = BV.search(vid)
    if b:
        p = re.search(r'_p(\d+)$', vid)
        page = p[1] if p else parse_qs(urlparse(url).query).get('p', ['1'])[0]
        url = f'https://www.bilibili.com/video/{b[0]}?p={page}'
    if not online(url): raise ValueError('Unresolved or unsupported Bilibili entry')
    return url


def enumerate_jobs(source, args, log):
    if online(source):
        mode = '--no-playlist' if 'p' in parse_qs(urlparse(source).query) else '--yes-playlist'
        info = json.loads(execute(YTDLP + ['--dump-single-json', '--skip-download', mode, '--', source], log, True))
        def flatten(i):
            if not i: raise ValueError('Unavailable playlist entry; cannot certify enumeration')
            if 'entries' in i:
                for e in i['entries']: yield from flatten(e)
            else: yield i
        jobs = []
        for i in flatten(info):
            url = entry_url(i)
            jobs.append(dict(source=url, id=str(i['id']), title=' '.join(str(i.get('title') or i['id']).split()), duration=i.get('duration'), kind='online'))
        if len({j['source'] for j in jobs}) != len(jobs): raise ValueError('Ambiguous duplicate page URLs')
    else:
        p = Path(source).expanduser().resolve(strict=True)
        files = sorted((x for x in p.iterdir() if x.is_file() and x.suffix.lower() in MEDIA|TEXT), key=natural) if p.is_dir() else [p]
        if p.is_dir() and any(x.suffix.lower() in MEDIA for x in files): files = [x for x in files if x.suffix.lower() in MEDIA]
        jobs = []
        for x in files:
            if x.suffix.lower() not in MEDIA|TEXT: raise ValueError('Unsupported input extension')
            j = dict(source=str(x), sha256=fingerprint(x), title=x.stem, kind='text' if x.suffix.lower() in TEXT else 'media')
            if args.reuse_sidecars and j['kind'] == 'media':
                side = [x.with_suffix(ext) for ext in ('.json', '.txt', '.md', '.srt', '.vtt') if x.with_suffix(ext).is_file()]
                if side: j.update(sidecar=str(side[0]), sidecar_sha256=fingerprint(side[0]))
            jobs.append(j)
    if not jobs: raise ValueError('No supported inputs')
    same_bv = all(j['kind']=='online' and BV.search(j['source']) for j in jobs) and len({BV.search(j['source'])[0] for j in jobs}) == 1
    for n, j in enumerate(jobs, 1):
        # Preserve real Bilibili page number for a single BV, else playlist order.
        page = parse_qs(urlparse(j['source']).query).get('p', [''])[0] if j['kind']=='online' else ''
        j['number'] = int(page) if page.isdigit() and same_bv else n
        j['key'] = f'{n:04d}'
    return jobs


def acquire(job, work, args, log):
    if job['kind'] != 'online':
        if job.get('sidecar'): return Path(job['sidecar']), 'existing_transcript'
        return Path(job['source']), 'existing_transcript' if job['kind']=='text' else 'media'
    work.mkdir(parents=True, exist_ok=True)
    cached_sub = work/'subtitle.json'
    if cached_sub.is_file():
        rows_from(cached_sub); return cached_sub, 'provided_subtitle'
    media = [p for p in work.glob('audio.*') if p.suffix.lower() in MEDIA and p.is_file()]
    receipt = work/'download.json'
    if media:
        if len(media)!=1 or not media[0].stat().st_size: raise ValueError('Ambiguous cached audio')
        expected = {'id':job['id'], 'sha256':fingerprint(media[0])}
        if receipt.is_file() and read_json(receipt)==expected: return media[0], 'media'
        raise ValueError('Unverified cached audio; use a new output directory or inspect cache')
    info = json.loads(execute(YTDLP + ['--dump-single-json', '--skip-download', '--no-playlist', '--', job['source']], log, True))
    if str(info.get('id')) != job['id']: raise ValueError('Resolved video ID changed')
    # Prefer provided subtitle tracks, not automatic_captions. This is not
    # proof of human authorship or semantic accuracy.
    langs = [s for s in (info.get('subtitles') or {}) if s.lower().startswith(args.lang.lower())]
    if langs:
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            try:
                execute(YTDLP + ['--no-playlist', '--skip-download', '--write-subs', '--sub-langs', langs[0], '--sub-format', 'srt/vtt/json', '-o', str(Path(tmp)/'subtitle.%(ext)s'), '--', job['source']], log)
                for p in sorted(Path(tmp).iterdir()):
                    if p.suffix.lower() in {'.srt','.vtt','.json'}:
                        rows = rows_from(p)
                        ends = [r['end_ms'] for r in rows if r['end_ms'] is not None]
                        if job.get('duration') and (not ends or max(ends) < 0.8*job['duration']*1000): continue
                        target = work/'subtitle.json'; checked_publish(target, json_text(rows)); return target, 'provided_subtitle'
            except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError): pass
    execute(YTDLP + ['--no-playlist', '--write-info-json', '-f', 'bestaudio/best', '-o', str(work/'audio.%(ext)s'), '--', job['source']], log)
    media = [p for p in work.glob('audio.*') if p.suffix.lower() in MEDIA and p.is_file()]
    if len(media)!=1 or str(read_json(work/'audio.info.json').get('id')) != job['id'] or not media[0].stat().st_size: raise ValueError('Download identity or file check failed')
    publish(work/'download.json', json_text({'id':job['id'], 'sha256':fingerprint(media[0])})); return media[0], 'media'


def recognize(source, args, work, log):
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        raw = Path(tmp)/'raw.json'
        if args.asr_repo and args.lang == 'zh':
            try:
                cmd = [sys.executable, str(HERE/'study_pipeline.py'), 'asr', str(source), str(raw), '--repo', args.asr_repo, '--python', args.asr_python]
                if args.hotwords: cmd += ['--hotwords', args.hotwords]
                if args.speakers: cmd += ['--speakers', str(args.speakers)]
                if args.device != 'auto': cmd += ['--device', 'cuda:0' if args.device=='cuda' else 'cpu']
                execute(cmd, log); return rows_from(raw), 'funasr'
            except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError): raw.unlink(missing_ok=True)
        for device in (['auto','cpu'] if args.device=='auto' else [args.device]):
            try:
                execute([sys.executable, str(HERE/'transcribe.py'), str(source), '--out', str(raw), '--model', args.model, '--lang', args.lang, '--device', device] + (['--no-gpu-fallback'] if device=='cuda' else []), log)
                return rows_from(raw), 'faster-whisper'
            except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError):
                raw.unlink(missing_ok=True)
                if device != 'auto': raise


def draft(job, rows, backend):
    heading = f"# {job['title']}\n\nSource: {job['source']}\n\nBackend: {backend}; raw transcript, not semantically reviewed.\n\n"
    return heading + '\n'.join(fmt(r['start_ms']) + (f"Speaker {r['speaker']}: " if r['speaker'] is not None else '') + r['text'] for r in rows) + '\n'


def safe_title(title):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', title).strip(' .')[:80] or 'untitled'


def process(job, out, args, log):
    work = out/'.work'/job['key']; raw = out/'raw'/f"{job['key']}.json"
    md = out/f"\u5e95\u7a3f-\u7b2c{job['number']}\u96c6-{safe_title(job['title'])}-{job['key']}.md"
    if job['kind'] != 'online':
        for key, digest in [('source','sha256'), ('sidecar','sidecar_sha256')]:
            if key in job and fingerprint(Path(job[key])) != job[digest]: raise ValueError('Input changed since manifest was frozen')
    if raw.exists():
        data = read_json(raw)
        if data['source'] != job: raise ValueError('Raw source identity mismatch')
        rows, backend = rows_from(raw), data['backend']
    else:
        src, backend = acquire(job, work, args, log)
        if backend == 'media': rows, backend = recognize(src, args, work, log)
        else: rows = rows_from(src)
        publish(raw, json_text(dict(source=job, backend=backend, segments=rows)))
    checked_publish(md, draft(job, rows, backend))
    # Mechanical equality only; no claim about speech accuracy.
    if md.read_bytes() != draft(job, rows, backend).encode('utf-8'): raise ValueError('Draft integrity mismatch')
    return dict(key=job['key'], status='RAW_READY', draft=str(md), raw=str(raw), segments=len(rows), backend=backend)


def comments_for(jobs, out, args, log):
    result = []
    if not args.comments: return result
    ids = sorted({m[0] for j in jobs if j['kind']=='online' for m in [BV.search(j['source'])] if m})
    for bvid in ids:
        p = out/'comments'/f'{bvid}.json'
        try:
            if not p.exists():
                if not args.bili_repo: raise ValueError('--bili-repo required for comments')
                execute([sys.executable, str(HERE/'study_pipeline.py'), 'comments', bvid, str(p), '--repo', args.bili_repo, '--hot', str(args.hot), '--recent', str(args.recent)], log)
            data = read_json(p); result.append(dict(bvid=bvid, status=data['status'], path=str(p), count=data['unique_comments']))
            if data['status'] != 'sampled': break
        except Exception as exc:
            result.append(dict(bvid=bvid, status='unavailable', error=type(exc).__name__)); break
    for bvid in ids[len(result):]: result.append(dict(bvid=bvid, status='not_attempted_after_failure'))
    if not ids: result.append(dict(status='no_bilibili_id'))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source'); p.add_argument('--out', required=True); p.add_argument('--model', default='large-v3', choices=['tiny','base','small','medium','large-v3']); p.add_argument('--lang', default='zh'); p.add_argument('--device', default='auto', choices=['auto','cuda','cpu'])
    p.add_argument('--asr-repo', default=os.getenv('VIDEO_ASR_REPO')); p.add_argument('--asr-python', default=os.getenv('VIDEO_ASR_PYTHON',sys.executable)); p.add_argument('--hotwords'); p.add_argument('--speakers', type=int); p.add_argument('--reuse-sidecars', action='store_true'); p.add_argument('--comments', action='store_true'); p.add_argument('--bili-repo', default=os.getenv('VIDEO_BILI_REPO')); p.add_argument('--hot', type=int, default=120); p.add_argument('--recent', type=int, default=240)
    a = p.parse_args(); out = Path(a.out).resolve(); out.mkdir(parents=True, exist_ok=True)
    log = out/'pipeline.log'; manifest = out/'manifest.json'; lock = out/'.running'
    source = a.source if online(a.source) else str(Path(a.source).expanduser().resolve())
    if not online(a.source) and Path(source).is_dir() and (out == Path(source) or out.is_relative_to(Path(source))): p.error('Use an output directory outside the input folder')
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        print(json_text({'status':'BLOCKED','reason':'output locked; inspect .running before manual removal'}).strip()); return 2
    try:
        try:
            if manifest.exists():
                plan = read_json(manifest)
                if plan['source'] != source: raise ValueError('Output belongs to another source')
            else:
                plan = dict(source=source, jobs=enumerate_jobs(source,a,log)); publish(manifest,json_text(plan))
            states=[]
            for j in plan['jobs']:
                try: states.append(process(j,out,a,log))
                except Exception as e:
                    with log.open('a',encoding='utf-8') as f: f.write(f"\n{j['key']}: {type(e).__name__}: {e}\n")
                    states.append(dict(key=j['key'],status='FAILED',error=type(e).__name__))
            comments = comments_for(plan['jobs'],out,a,log)
            ready = sum(s['status']=='RAW_READY' for s in states)
            report = dict(status='RAW_READY' if ready==len(states) else 'PARTIAL',total=len(states),ready=ready,comments=comments,items=states)
        except Exception as e:
            with log.open('a',encoding='utf-8') as f: f.write(f"\n{type(e).__name__}: {e}\n")
            report = dict(status='BLOCKED',error=type(e).__name__)
        # A new report for every invocation; never overwrite earlier evidence.
        with tempfile.NamedTemporaryFile(dir=out,prefix='status-',suffix='.json',delete=False,mode='w',encoding='utf-8') as f:
            f.write(json_text(report)); name=f.name
        print(json.dumps(dict(status=report['status'],ready=report.get('ready',0),total=report.get('total'),report=name,log=str(log),comments=dict((x,sum(c['status']==x for c in report.get('comments',[]))) for x in sorted({c['status'] for c in report.get('comments',[])}))) ,ensure_ascii=False))
        return 0 if report['status']=='RAW_READY' else 1
    finally: lock.unlink(missing_ok=True)


if __name__ == '__main__':
    raise SystemExit(main())

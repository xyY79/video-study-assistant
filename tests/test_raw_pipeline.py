import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import raw_pipeline as p
import study_pipeline as adapters


class RawTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.out=self.root/'out'

    def cli(self, src, *flags):
        buf=io.StringIO()
        with patch.object(sys,'argv',['raw_pipeline.py',str(src),'--out',str(self.out),*flags]), contextlib.redirect_stdout(buf):
            rc=p.main()
        status=json.loads(buf.getvalue()); return rc,status,p.read_json(Path(status['report'])) if 'report' in status else None

    def test_text_roundtrip_resume_conflict(self):
        src=self.root/'lecture.txt'; src.write_text('[00:00:01.250] um, exact text\n[00:00:03] next\n',encoding='utf-8')
        rc,status,rep=self.cli(src); self.assertEqual(rc,0)
        item=rep['items'][0]; raw=Path(item['raw']); md=Path(item['draft']); before=raw.read_bytes()
        self.assertEqual(p.read_json(raw)['segments'][0]['start_ms'],1250)
        self.assertIn('um, exact text',md.read_text(encoding='utf-8'))
        self.assertNotIn('exact text',json.dumps(status)); self.assertEqual(self.cli(src)[0],0); self.assertEqual(raw.read_bytes(),before)
        md.unlink(); self.assertEqual(self.cli(src)[0],0)
        md.write_text('user edited',encoding='utf-8'); self.assertEqual(self.cli(src)[0],1); self.assertEqual(md.read_text(), 'user edited')
        src.write_text('changed',encoding='utf-8'); self.assertEqual(self.cli(src)[0],1); self.assertEqual(raw.read_bytes(),before)

    def test_json_and_subtitle(self):
        j=self.root/'r.json'; j.write_text(json.dumps([dict(text='test',start_ms=12,end_ms=34,speaker=2)]))
        r=p.rows_from(j)[0]; self.assertEqual((r['start_ms'],r['end_ms'],r['speaker']),(12,34,2))
        v=self.root/'r.vtt'; v.write_text('WEBVTT\n\n00:01.000 --> 00:03.500\nexact words\n')
        self.assertEqual(p.rows_from(v)[0]['end_ms'],3500)
        s=self.root/'r.srt'; s.write_text('1\n00:00:01,000 --> 00:00:03,500\nexact words\n')
        self.assertEqual(p.rows_from(s)[0]['text'],'exact words')
        j.write_text('[]'); self.assertRaises(ValueError,p.rows_from,j)

    def test_batch_sidecar_order(self):
        d=self.root/'input'; d.mkdir()
        for n in (10,2):
            (d/f'episode{n}.mp4').write_bytes(b'fake-media')
            (d/f'episode{n}.txt').write_text(f'text {n}')
        with patch.object(p,'recognize',side_effect=AssertionError('ASR not needed')):
            rc,_,rep=self.cli(d,'--reuse-sidecars')
        self.assertEqual(rc,0); self.assertEqual(rep['ready'],2)
        self.assertEqual(p.read_json(self.out/'manifest.json')['jobs'][0]['title'],'episode2')

    def test_partial_resume(self):
        d=self.root/'input'; d.mkdir()
        (d/'1.mp4').write_bytes(b'media1'); (d/'2.mp4').write_bytes(b'media2')
        rows=[dict(text='raw',start_ms=0,end_ms=1000,speaker=None)]
        with patch.object(p,'recognize',side_effect=[(rows,'fake'),RuntimeError('fail')]):
            self.assertEqual(self.cli(d)[0],1)
        with patch.object(p,'recognize',return_value=(rows,'fake')) as fake:
            self.assertEqual(self.cli(d)[0],0); self.assertEqual(fake.call_count,1)

    def test_funasr_cuda_fallback(self):
        src=self.root/'x.mp4'; src.write_bytes(b'media'); work=self.root/'work'; log=self.root/'log'
        args=SimpleNamespace(asr_repo='mock',lang='zh',asr_python=sys.executable,hotwords=None,speakers=None,device='auto',model='large-v3')
        calls=[]
        def fake(cmd, log):
            calls.append(cmd)
            if 'asr' in cmd or cmd[-1]=='auto': raise subprocess.CalledProcessError(1,cmd)
            Path(cmd[cmd.index('--out')+1]).write_text(json.dumps([dict(text='test',start_ms=0,end_ms=100)]))
        with patch.object(p,'execute',side_effect=fake):
            rows,backend=p.recognize(src,args,work,log)
        self.assertEqual(backend,'faster-whisper'); self.assertEqual(len(calls),3); self.assertEqual(calls[-1][-1],'cpu'); self.assertEqual(rows[0]['end_ms'],100)
        args.device='cuda'; args.asr_repo=None
        with patch.object(p,'execute',side_effect=subprocess.CalledProcessError(1,['mock'])) as call:
            self.assertRaises(subprocess.CalledProcessError,p.recognize,src,args,work,log); self.assertEqual(call.call_count,1)

    def test_online_subtitles_and_real_page_number(self):
        url='https://www.bilibili.com/video/BV1234567890?p=3'
        info=dict(id='BV1234567890_p3',title='third',webpage_url=url,duration=10,subtitles={'zh-CN':[{}]})
        def fake(cmd,log,capture=False):
            if capture: return json.dumps(info)
            self.assertIn('--write-subs',cmd)
            Path(cmd[cmd.index('-o')+1]).with_name('subtitle.zh-CN.srt').write_text('1\n00:00:00,000 --> 00:00:09,500\nwords\n')
        with patch.object(p,'execute',side_effect=fake),patch.object(p,'recognize',side_effect=AssertionError('ASR not needed')):
            rc,_,rep=self.cli(url,'--comments')
        self.assertEqual(rc,0); self.assertEqual(rep['items'][0]['backend'],'provided_subtitle'); self.assertEqual(rep['comments'][0]['status'],'unavailable')
        self.assertEqual(p.read_json(self.out/'manifest.json')['jobs'][0]['number'],3)

    def test_download_cache_and_ambiguous_playlist(self):
        url='https://www.bilibili.com/video/BV1234567890'
        info=dict(id='BV1234567890',title='first',webpage_url=url,duration=5)
        def fake(cmd,log,capture=False):
            if capture: return json.dumps(info)
            template=Path(cmd[cmd.index('-o')+1]); template.with_name('audio.m4a').write_bytes(b'audio'); template.with_name('audio.info.json').write_text(json.dumps(info))
        with patch.object(p,'execute',side_effect=fake),patch.object(p,'recognize',side_effect=RuntimeError('temporary')):
            self.assertEqual(self.cli(url)[0],1)
        with patch.object(p,'execute',side_effect=AssertionError('cached download should not call network')),patch.object(p,'recognize',return_value=([dict(text='raw',start_ms=0,end_ms=1000,speaker=None)],'fake')):
            self.assertEqual(self.cli(url)[0],0)
        with patch.object(p,'execute',return_value=json.dumps({'entries':[info,None]})):
            self.assertRaises(ValueError,p.enumerate_jobs,url,SimpleNamespace(),self.root/'log')

    def test_comments_merge(self):
        hot={'comments':[dict(rpid=1,content='hot',likes=99,location='private')]}
        time={'comments':[dict(rpid=1,content='hot'),dict(rpid=2,content='new',likes=0)]}
        data=adapters.merge_comments([('hot',120,hot),('time',240,time)])
        self.assertEqual(data['unique_comments'],2); self.assertNotIn('location',data['comments'][0]); self.assertEqual(data['comments'][0]['sorts'],['hot','time'])

    def test_exclusive_publish(self):
        f=self.root/'f'; p.publish(f,'old'); self.assertRaises(FileExistsError,p.publish,f,'new'); self.assertEqual(f.read_text(),'old')


if __name__=='__main__': unittest.main()

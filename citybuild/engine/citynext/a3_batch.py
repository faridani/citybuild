"""Tile generation runner: --tile (repeatable), --all, or the config's trial tiles; one worker process per tile."""
import argparse,concurrent.futures,os,signal,subprocess,sys,threading,time
from common import *
from a2_generate import TRIALS,safe_root
from a3_cache import fingerprint,current,geometry_current
from a3_adaptive import base_current
from a3_finish import complete_current,allocate
# Tile workers share the batch's process group, so stopping the job's group stops them; a SIGTERM to the batch alone,
# or Ctrl+C, ends the tiles in progress (unpublished: they are built in staging folders) and starts no other tile.
LIVE=set();STOPPING=threading.Event()
def stop(signum=None,frame=None):
    STOPPING.set();procs=list(LIVE)
    for proc in procs:
        try:proc.terminate()
        except OSError:pass
    for proc in procs:
        try:proc.wait(timeout=15)
        except (OSError,subprocess.TimeoutExpired):pass
    if signum is not None:raise SystemExit(128+signum)

def failures(path):
    records=[]
    for line in Path(path).read_text(encoding='utf8',errors='replace').splitlines():
        try:r=json.loads(line)
        except ValueError:continue
        if 'tile' in r and r.get('returncode',0):records.append(r['tile'])
    return sorted(set(records))
def _run_one(name,root,resume=False,profile=None):
    if resume and complete_current(name,root):return {'tile':name,'cached':True,'returncode':0,'seconds':0}
    input_key=fingerprint(name,[])['key']
    finish_only=resume and (root/name/'manifest.json').exists() and base_current(name,root)
    if finish_only:
        m=read_json(root/name/'manifest.json')
        # Both terminal passes consume finished geometry. A stale terminal
        # receipt needs fresh inputs, including on a worker copied without caches.
        if m.get('yard_finalization') or m.get('detail_finalization'):finish_only=False
    log=root/'Logs'/('generate-'+name+'.log');log.parent.mkdir(parents=True,exist_ok=True);start=time.time();phases=[]
    kwargs={'creationflags':subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name=='nt' else {}
    with log.open('w',encoding='utf8') as stream:
        code=0
        for script in (['a3_finish.py'] if finish_only else ['a4_generate.py','a3_finish.py']):
            if STOPPING.is_set():code=143;break
            command=[sys.executable,'-B']
            if profile==name and script=='a4_generate.py':command+=['-m','cProfile','-o',str(root/'Evidence'/(name+'.pstats'))]
            command+=[str(Path(__file__).parent/script),'--tile',name,'--output-root',str(root)]
            proc=subprocess.Popen(command,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,**kwargs);LIVE.add(proc)
            if os.name=='nt':
                import ctypes
                fn=ctypes.windll.kernel32.GetPriorityClass;fn.argtypes=[ctypes.c_void_p];fn.restype=ctypes.c_ulong;priority=fn(int(proc._handle))
            else:
                # POSIX may only raise niceness; never lower an already lower priority.
                if os.getpriority(os.PRIO_PROCESS,proc.pid)<10:os.setpriority(os.PRIO_PROCESS,proc.pid,10)
                priority=os.getpriority(os.PRIO_PROCESS,proc.pid)
            if STOPPING.is_set():proc.terminate()
            phases.append({'script':script,'pid':proc.pid,'priority':priority});code=proc.wait();LIVE.discard(proc)
            # Generation retains a complete checksummed package on budget-only
            # failure; the independent adaptive stage can then reduce its cost.
            if code and not (script=='a4_generate.py' and geometry_current(name,root)):break
    if code==0:
        if fingerprint(name,[])['key']!=input_key:return {'tile':name,'returncode':2,'reason':'Inputs changed during generation','seconds':round(time.time()-start,3)}
        from a3_budget import limit
        path=root/name/'manifest.json';m=read_json(path);assets={r['asset'] for r in read_json(root/name/'kit-instances.json.gz')};m['cache']=fingerprint(name,assets);m['accepted']=m['stats']['near_with_kit_triangles']<=limit(name) and m['stats']['far_triangles']<=20000;m['budgets']['near_cap_triangles']=limit(name);m['budgets']['exception']=limit(name)>1500000;write_json(path,m,True)
        if m['stats']['near_with_kit_triangles']>2000000 or m['stats']['far_triangles']>20000:code=1
    return {'tile':name,'returncode':code,'seconds':round(time.time()-start,3),'log':rel(log),'phases':phases}
def run_one(name,root,resume=False,profile=None):
    if STOPPING.is_set():return {'tile':name,'returncode':143,'reason':'stopped','seconds':0}
    if resume and complete_current(name,root):return {'tile':name,'cached':True,'returncode':0,'seconds':0}
    from a4_packages import stage,publish
    work=stage(name,root);result=_run_one(name,work,resume,profile)
    if result['returncode']==0:publish(name,work,root)
    return result

def main():
    ap=argparse.ArgumentParser();g=ap.add_mutually_exclusive_group();g.add_argument('--all',action='store_true');g.add_argument('--tile',action='append');g.add_argument('--failed-log',type=Path);ap.add_argument('--include-proof',action='store_true');ap.add_argument('--workers',type=int,default=4);ap.add_argument('--resume',action='store_true');ap.add_argument('--profile');ap.add_argument('--output-root',type=Path,default=NEXT);a=ap.parse_args();root=safe_root(a.output_root)
    if not 1<=a.workers<=max(1,(os.cpu_count() or 1)*2):ap.error('workers must be between 1 and twice the CPU count')
    if signal.getsignal(signal.SIGTERM)==signal.SIG_DFL:signal.signal(signal.SIGTERM,stop)  # left alone if the launcher ignores it
    names=[t['id'] for t in read_json(DATA/'index.json')['tiles']] if a.all else failures(a.failed_log) if a.failed_log else a.tile or TRIALS
    if a.include_proof:names=sorted(set(names+TRIALS))
    from a3_budget import detail_selection
    from a4_budget import prepare
    detail_selection()  # A worker copy must include the measured selection before any tile is published.
    from a2_architecture import register_palette
    from mesh import PALETTE
    register_palette();write_json(root/'palette.json',{'schema':'citybuild-city-palette/2','materials':{k:{'base_color_linear':c,'roughness':r} for k,(c,r) in PALETTE.items()}},True)  # the renderers' material table
    for part in prepare().values():
        for lod in part['lods']:
            if sha(NEXT/'Kit'/lod['file'])!=lod['sha256']:raise ValueError('Kit checksum mismatch')
    started=time.time();results=[];ledger=root/'Evidence'/('run-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'.jsonl');ledger.parent.mkdir(parents=True,exist_ok=True)
    with ledger.open('w',encoding='utf8') as stream,concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
        futures=[pool.submit(run_one,name,root,a.resume,a.profile) for name in names]
        try:
            for future in concurrent.futures.as_completed(futures):
                r=future.result();results.append(r);stream.write(dumps(r)+'\n');stream.flush();print(dumps(r),flush=True)
        except KeyboardInterrupt:
            stop();raise SystemExit(130)
    exceptions=allocate(root)
    from a4_packages import ledger as omission_ledger
    omission_ledger(root)
    report={'workers':a.workers,'all_requested':a.all,'seconds':round(time.time()-started,3),'exceptions':exceptions,'results':results};write_json(ledger.with_suffix('.json'),report,True)
    return int(any(r['returncode'] for r in results))
if __name__=='__main__':raise SystemExit(main())

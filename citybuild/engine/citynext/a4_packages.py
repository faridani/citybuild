"""Build beside live packages; publish only complete checksummed directories."""
import os,shutil,time,uuid
from common import *

def stage(name,root=NEXT):
    work=root/'.cache/a4-work'/str(uuid.uuid4());work.mkdir(parents=True)
    if (root/name).exists():shutil.copytree(root/name,work/name)
    for kind in ['adaptive','entries','mapped','secondary','paint','portals','parking']:
        source=root/'.cache'/kind/name
        if source.exists():shutil.copytree(source,work/'.cache'/kind/name)
    return work

def publish(name,work,root=NEXT):
    folder=work/name;m=read_json(folder/'manifest.json')
    if not all(sha(folder/f)==h for f,h in m['payload_sha256'].items()):raise ValueError('Incomplete staged payload '+name)
    for kind in ['adaptive','entries','mapped','secondary','paint','portals','parking']:
        source=work/'.cache'/kind/name
        if source.exists():shutil.copytree(source,root/'.cache'/kind/name,dirs_exist_ok=True)
    old=root/'.cache/a4-previous'/(name+'-'+str(uuid.uuid4()));old.parent.mkdir(parents=True,exist_ok=True);live=root/name
    # Windows cannot exchange two populated directories. Both visible versions
    # are complete; a reader in the short rename interval gets ENOENT, never a
    # half-written new payload. Keep the old version for in-flight readers.
    if live.exists():os.rename(live,old)
    try:os.rename(folder,live)
    except BaseException:
        if old.exists():os.rename(old,live)
        raise
    return {'tile':name,'near':m['stats']['near_with_kit_triangles'],'omissions':m.get('omissions',[]),'previous':old.relative_to(root).as_posix()}

def ledger(root=NEXT):
    rows=[r for p in sorted(root.glob('e*/manifest.json')) for r in read_json(p).get('omissions',[])]
    write_json(root/'Evidence/A4-omissions.json',{'omissions':rows,'count':len(rows)},True);return rows

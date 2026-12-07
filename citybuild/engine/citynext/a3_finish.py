"""Independent finishing stages, reusable after a budget or portal-only change."""
import argparse
from common import *
import a3_adaptive,a3_portals
from a3_budget import detail_selection,detail_target,limit
from a3_cache import current

def complete_current(name,root=NEXT):
    if not current(name,root):return False
    m=read_json(root/name/'manifest.json')
    from a4_budget import current as detail_current
    if detail_target(name,m['stats']['near_with_kit_triangles']) is not None or not detail_current(m):return False
    receipt=m.get('detail_finalization')
    if receipt or m.get('yard_finalization'):
        yard_tile=name in detail_selection()['yard_tiles']
        if m.get('yard_finalization') and not yard_tile:return False
        if yard_tile and receipt and not receipt.get('opaque_panes_only'):return False
    from a4_yard_seams import upstream
    m=upstream(m)
    if m is None:return False
    from a3_parking import valid_receipt
    if not valid_receipt(m,root/name/'parking-slots.json.gz'):return False
    from a3_paint import current as paint_current
    if not paint_current(m,root/name):return False
    from a3_entries import current as entries_current
    if not entries_current(m,root/name):return False
    from a3_mapped import current as mapped_current
    if not mapped_current(m,root/name):return False
    from a3_secondary import current as secondary_current
    if not secondary_current(m,root/name):return False
    if m.get('adaptive_finalization',{}).get('script_sha256')!=a3_adaptive.finish_key():return False
    return a3_portals.current(m)

def finish(name,root=NEXT):
    from a3_parking import finalize
    if not a3_adaptive.base_current(name,root):raise ValueError('Stale or changed package '+name)
    old=read_json(root/name/'manifest.json')
    if old.get('yard_finalization'):
        if complete_current(name,root):return old['adaptive_finalization']
        raise ValueError('Rebuild the stale terminal terrain pass with a3_batch.py --tile '+name)
    finalize(name,root);a3_portals.finalize(name,root);result=a3_adaptive.finalize(name,root)
    path=root/name/'manifest.json';m=read_json(path)
    empty=[role for role,stats in m['stats']['meshes'].items() if not stats['triangles']]
    for role in empty:
        if role in m['near_roles']:m['near_roles'].remove(role)
        if role=='far':m['far']=None
        file=role+'.glb.gz'
        if file in m['files']:m['files'].remove(file)
        m['payload_sha256'].pop(file,None)
        m['stats']['meshes'].pop(role)
        # The file goes with its record: an empty mesh left in the folder is not part of the package.
        (root/name/file).unlink(missing_ok=True)
    if empty:m['omitted_empty_mesh_roles']=empty;write_json(path,m,True)
    # Earlier independent stages may retain valid transport or entry meshes
    # across an adaptive-only update. Count those actual mesh records again.
    m=read_json(path);m['stats']['near_triangles']=sum(s['triangles'] for role,s in m['stats']['meshes'].items() if role!='far');m['stats']['near_with_kit_triangles']=m['stats']['near_triangles']+m['stats']['kit_triangles_lod0'];write_json(path,m,True)
    from a3_mapped import finalize as finish_mapped
    finish_mapped(name,root)
    from a3_paint import finalize as finish_paint
    finish_paint(name,root)
    from a3_entries import finalize as finish_entries
    finish_entries(name,root)
    from a3_secondary import finalize as finish_secondary
    finish_secondary(name,root)
    m=read_json(path);target=detail_target(name,m['stats']['near_with_kit_triangles'])
    if target is not None:
        from a4_budget import prepare,finalize as finish_detail,PANE_WINDOWS,pane_savings
        cat=prepare();allowed=None
        if name in detail_selection()['yard_tiles']:
            from a4_yard_seams import finalize as finish_yards
            allowed=PANE_WINDOWS;s=m['stats'];need=s['near_with_kit_triangles']-target-pane_savings(cat,s['kit_parts'])
            # Yards first; when they cannot cover the whole need (measured roofs and levels add geometry the selection
            # was not made for), the rest comes from the general facade detail reduction.
            if need>0 and not finish_yards(name,root,need,partial=True):allowed=None
        if read_json(path)['stats']['near_with_kit_triangles']>target:finish_detail(name,root,target,allowed)
    if name=='ep001_nm002' and not m.get('seam_finalization'):
        from a4_seam import finalize as finish_seam
        finish_seam(name,root)
    return result

BUDGET=CONFIG.get('budget',{})
def allocate(root=NEXT):
    candidates=[];manifests={}
    for path in root.glob('e*/manifest.json'):
        m=read_json(path)
        if not m.get('adaptive_finalization') or not a3_adaptive.base_current(path.parent.name,root):continue
        manifests[path.parent.name]=(path,m);cost=m['stats']['near_with_kit_triangles']
        if cost>2000000:
            if BUDGET.get('enforce'):raise ValueError(path.parent.name+' exceeds absolute 2 M cap: '+str(cost))
            print('WARNING',path.parent.name,'exceeds the 2 M triangle cap:',cost,flush=True)
        if cost>1500000:candidates.append(path.parent.name)
    maximum=int(len(read_json(DATA/'index.json')['tiles'])*BUDGET.get('exception_fraction',.05))
    if len(candidates)>maximum:
        if BUDGET.get('enforce'):raise ValueError(f'{len(candidates)} exceptional tiles; maximum {maximum}; further detail adaptation required')
        print(f'NOTE {len(candidates)} tiles exceed the 1.5 M near-triangle budget (a real-time engine target, not enforced: config budget.enforce)',flush=True);maximum=len(candidates)
    candidates.sort();exception_tiles=set(candidates)
    write_json(root/'Evidence/A4-budget-selection.json',detail_selection(),True)
    write_json(root/'Evidence/budget-exceptions.json',{'tiles':candidates,'indexed_tiles':len(read_json(DATA/'index.json')['tiles']),'maximum':maximum,'policy':'Measured near meshes plus every used kit instance at LOD0; no CityLibrary cost included.'},True)
    for name,(path,m) in manifests.items():
        cap=limit(name,exception_tiles);exception=name in exception_tiles;accepted=bool(m.get('parking_finalization') and m['stats']['near_with_kit_triangles']<=cap and m['stats']['far_triangles']<=20000)
        if (m['budgets'].get('near_cap_triangles'),m['budgets'].get('exception'),m.get('accepted'))!=(cap,exception,accepted):
            m['budgets']['near_cap_triangles']=cap;m['budgets']['exception']=exception;m['accepted']=accepted;write_json(path,m,True)
    return candidates

if __name__=='__main__':
    from a2_generate import safe_root
    p=argparse.ArgumentParser();p.add_argument('--tile',action='append');p.add_argument('--allocate',action='store_true');p.add_argument('--output-root',type=Path,default=NEXT);a=p.parse_args();root=safe_root(a.output_root)
    for name in a.tile or []:finish(name,root)
    if a.allocate:print(dumps({'exceptions':allocate(root)}))

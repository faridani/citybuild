"""Feature-local omissions. These never suppress package-integrity errors."""
import copy,math
import numpy as np

def omission(m,tile,kind,source,reason,fallback,details=None):
    row={'tile':tile,'kind':kind,'source_id':source,'reason':reason,'fallback':fallback,'details':details or {}}
    rows=m.setdefault('omissions',[])
    rows[:]=[r for r in rows if (r['kind'],r['source_id'])!=(kind,source)];rows.append(row)
    return row

def ground_entry(entry,records,support):
    # A door an earlier run of the pass already set at grade counts too, so finishing a tile again gives the same result.
    c=np.asarray(entry['door_enu_m']);z=float(support(*c[:2]))
    matches=[r for r in records if r['id'].startswith(entry['building']+'/') and r['asset'].endswith('/entry') and np.linalg.norm(np.asarray(r['position_enu_m'][:2])-c[:2])<.001 and min(abs(r['position_enu_m'][2]-c[2]),abs(r['position_enu_m'][2]-z))<.001]
    if len(matches)!=1:raise ValueError('Cannot identify unique entry kit part: '+entry['building'])
    r=matches[0];before=copy.deepcopy(r);r['position_enu_m'][2]=z
    # Preserve the original door proportions; the underlying wall closes above.
    return {'instance_id':r['id'],'before':before,'after':copy.deepcopy(r),'runtime_traversal_allowed':False}

def close_stair(graph,ident):
    closed=[]
    for r in graph['roads']:
        if r['id']==ident or r['id'].startswith(ident+'/clip/'):
            r['runtime_traversal_allowed']=False;r['traversable']=False;r['a4_closed_stair']=True;r['geometry_review_reason']='Closed: no safe supported mapped stair layout';closed.append(r['id'])
    return closed

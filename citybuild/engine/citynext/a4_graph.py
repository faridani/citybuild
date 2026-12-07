"""Same source-ID graph construction, with local unsupported-join omissions."""
from a3_landmarks import *
def graph(self,graph,core):
   # City graph is clipped spatially, then explicit source node references make
   # the short boundary-to-node joins. No plan-view intersection creates a join.
   from reduce import lines
   if self.area.is_empty:return graph
   roads=[];joins=[];fragments=[]
   for r in graph['roads']:
       points=np.asarray(r['points_enu_m'])
       if len(points)<2:continue
       line=LineString(points[:,:2]);s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(points[:,:2],axis=0),axis=1))]
       for k,part in enumerate(lines(line.difference(self.area))):
           if part.length<1e-6:continue
           xy=np.asarray(part.coords)[:,:2];station=np.array([line.project(Point(p)) for p in xy]);new=copy.deepcopy(r);new['id']=r['id']+'/cut/'+str(k);new['points_enu_m']=np.column_stack([xy,np.interp(station,s,points[:,2])]).tolist();roads.append(new)
   for receipt,pg,fragment in self.packages:
       name=receipt['id'];included=[]
       joined={}
       for k,r in enumerate(fragment['roads']):
           if not LineString(np.asarray(r['points_enu_m'])[:,:2]).intersects(core):continue
           if 'id' not in r:r=district_road(name,k,r)
           # Include the original immutable fragment once per overlapping tile;
           # stable IDs allow the importer to deduplicate across tile seams.
           new=copy.deepcopy(r);new['landmark_owner']=name;new['runtime_traversal_allowed']=bool(r.get('runtime_traversal_allowed') and receipt['done']);included.append(new)
       for conn in fragment.get('connections',[]):
           # District fragments (K1 road-fragment/1) name these point_enu_m / source_way_id.
           node=str(conn['source_node_id']);p=np.asarray(conn['position_enu_m'] if 'position_enu_m' in conn else conn['point_enu_m']);way=conn['external_way_id'] if 'external_way_id' in conn else conn['source_way_id']
           if not core.buffer(.05).covers(Point(p[:2])):continue
           # The reservation owns a wide toll fan. Keep the source connector's
           # actual bends through that owned surface, even when the entire way
           # lies in the cut; never replace it with a straight invented link.
           # A way that meets the landmark at both ends (a district street, K1) is one retained copy with both
           # ends on their nodes; a second copy would drop the first join's road.
           if way in joined:r=joined[way]
           else:
               originals=[r for r in graph['roads'] if r['source_id']==way and node in set(map(str,r['source_node_ids'])) and len(r['points_enu_m'])>1]
               if not originals:continue
               original=min(originals,key=lambda r:min(np.linalg.norm(np.asarray(r['points_enu_m'])[i,:2]-p[:2]) for i in [0,-1]));r=copy.deepcopy(original)
           q=np.asarray(r['points_enu_m']);end=min([0,-1],key=lambda i:np.linalg.norm(q[i,:2]-p[:2]));distance=float(np.linalg.norm(q[end,:2]-p[:2]));height_error=float(abs(q[end,2]-p[2]))
           if distance>.03:
                graph.setdefault('omissions',[]).append({'kind':'graph_join','source_id':way,'source_node_id':node,'reason':'Source node is not a connector endpoint','fallback':'unjoined dead end','endpoint_distance_m':distance,'landmark':name})
                for clipped in roads:
                    if clipped['source_id']==way:clipped['unjoined_landmark_dead_end']=True
                continue
           r['points_enu_m'][end]=p.tolist();r['landmark_surface_connector']=name
           if way not in joined:r['cut_owned_length_m']=LineString(q[:,:2]).intersection(pg).length;roads=[a for a in roads if a['source_id']!=way];roads.append(r);joined[way]=r
           r.setdefault('endpoint_node_ids',{})['start' if end==0 else 'end']=node
           linked=[a['id'] for a in included if node in set(map(str,a['source_node_ids']))]
           joins.append({'source_node_id':node,'city_road_id':r['id'],'landmark_road_ids':linked,'landmark':name,'position_enu_m':p.tolist(),'cut_connector_length_m':r['cut_owned_length_m'],'source_node_xy_error_m':distance,'prejoin_height_delta_m':height_error,'runtime_traversal_allowed':bool(receipt['done'] and linked)})
       fragments.extend(included)
   graph['roads']=roads+fragments;graph['landmark_connections']=joins;graph['landmark_packages']=[r for r,_,_ in self.packages]
   return graph

def district_road(owner,k,r):
   """K1 district fragments (citybuild-city-road-fragment/1) carry highway/motor_allowed and no
   city road fields. Give them the city record shape; the package's own done flag still gates traversal."""
   tags={'highway':r.get('highway','road')}
   if r.get('oneway') is not None:tags['oneway']=str(r['oneway'])
   return {'id':owner+'/'+r['source_id']+'/'+str(k),'source_id':r['source_id'],'source_node_ids':r['source_node_ids'],'source_points_enu_m':r.get('source_points_enu_m',[]),'points_enu_m':r['points_enu_m'],'class':r.get('highway','road'),'name':r.get('name'),'width_m':r.get('width_m'),'width_source':'landmark district fragment','lanes':None,'lanes_source':'landmark district fragment','oneway':r.get('oneway'),'speed':None,'speed_class':None,'surface':None,'bridge':False,'tunnel':False,'landmark_reserved':True,'layer':0,'tags':tags,'motor_allowed':r.get('motor_allowed'),'walking_allowed':r.get('walking_allowed'),'runtime_traversal_allowed':bool(r.get('motor_allowed')),'geometry_review_reason':'Landmark district fragment; integrate with the landmark package'}

def install():Cuts.graph=graph

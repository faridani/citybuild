"""Scientific plan-view evidence, using only the acquired datasets."""
import os
from pathlib import Path
os.environ.setdefault('MPLCONFIGDIR',str(Path(os.environ.get('CITYBUILD_WORKSPACE','.'))/'tmp/matplotlib'))
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import LightSource,LogNorm
from matplotlib.collections import PolyCollection,LineCollection
from shapely.geometry import shape
import shapely
from common import *
from reduce import polygons,lines

def main():
    idx=read_json(DATA/'index.json');features={}
    for t in idx['tiles']:
        d=read_json(DATA/'Tiles'/(t['id']+'.json.gz'))
        for layer in ['buildings','roads']:
            for f in d['layers'].get(layer,[]):features[(layer,f['id'])]=f
    buildings=[];roads=[]
    for (layer,ident),f in features.items():
        g=shape(f['geometry'])
        if layer=='buildings':
            for p in polygons(g):buildings.append((np.asarray(p.exterior.coords)[:,:2],f['properties']['height_m']))
        else:
            for l in lines(g):roads.append(np.asarray(l.coords)[:,:2])
    grid=np.load(DATA/'elevation-cm.npy',mmap_mode='r');land=shape(read_json(DATA/'coverage.geojson')['features'][0]['geometry']);out=DATA/'Review';out.mkdir(exist_ok=True)
    # The whole area plus the config's named districts (clipped to the workspace bounds; skipped when outside them).
    shots=[('whole-city',BOUNDS,CONFIG.get('city','City')+' | terrain, streets and building heights')]
    for d in CONFIG.get('overview_districts',[]):
        x0,y0,x1,y1=d['bounds_m'];b=(max(x0,BOUNDS[0]),max(y0,BOUNDS[1]),min(x1,BOUNDS[2]),min(y1,BOUNDS[3]))
        if b[2]-b[0]>=200 and b[3]-b[1]>=200:shots.append((d['name'],b,d['title']))
    for name,b,title in shots:
        x0,y0,x1,y1=b;stride=4 if name=='whole-city' else 1;i0=max(0,int((x0-BOUNDS[0])/2));i1=min(grid.shape[1],int((x1-BOUNDS[0])/2)+1);j0=max(0,int((y0-BOUNDS[1])/2));j1=min(grid.shape[0],int((y1-BOUNDS[1])/2)+1);h=grid[j0:j1:stride,i0:i1:stride].astype(float)/100+DATUM;h[h<-300]=0
        light=LightSource(azdeg=285,altdeg=25);rgb=light.shade(h,cmap=plt.get_cmap('gist_earth'),vert_exag=1.7,dx=stride*2,dy=stride*2,vmin=-60,vmax=420,blend_mode='soft')
        xx,yy=np.meshgrid(np.linspace(x0,x1,h.shape[1]),np.linspace(y0,y1,h.shape[0]));wet=~shapely.intersects_xy(land,xx,yy);rgb[wet,:3]=[.66,.72,.74]
        fig,ax=plt.subplots(figsize=(12,11 if name=='whole-city' else 9),dpi=160);fig.patch.set_facecolor('#efede5');ax.set_facecolor('#a8b9bf');ax.imshow(rgb,origin='lower',extent=(x0,x1,y0,y1),alpha=.8)
        bp=[];bh=[]
        for p,height in buildings:
            if p[:,0].max()<x0 or p[:,0].min()>x1 or p[:,1].max()<y0 or p[:,1].min()>y1:continue
            bp.append(p);bh.append(max(2,height))
        collection=PolyCollection(bp,array=np.array(bh),cmap='copper_r',norm=LogNorm(2,330),edgecolors='none',alpha=.9);ax.add_collection(collection)
        rp=[p for p in roads if p[:,0].max()>=x0 and p[:,0].min()<=x1 and p[:,1].max()>=y0 and p[:,1].min()<=y1];ax.add_collection(LineCollection(rp,colors='#fff2d8',linewidths=.20 if name=='whole-city' else .65,alpha=.85))
        if name=='whole-city':
            from matplotlib.patches import Rectangle
            for t in idx['tiles']:
                if t['pilot']:
                    x,y,_,_=t['bounds_m'];ax.add_patch(Rectangle((x,y),TILE,TILE,fill=False,ec='#793b38',lw=.65))
            if PROT>0:ax.add_patch(Rectangle((-PROT,-PROT),2*PROT,2*PROT,fill=False,ec='#264a66',lw=1.3,ls='--'));ax.text(-PROT+30,-PROT+50,'Protected square',fontsize=7,color='#173d5a')
        ax.set_xlim(x0,x1);ax.set_ylim(y0,y1);ax.set_aspect('equal');ax.set_title(title,loc='left',fontsize=16,pad=14);ax.set_xlabel('Metres east of the origin');ax.set_ylabel('Metres north of the origin');ax.tick_params(labelsize=8)
        cbar=fig.colorbar(collection,ax=ax,shrink=.65,pad=.025);cbar.set_label('Building height (m; logarithmic scale)',fontsize=9)
        fig.text(.1,.02,'USGS 3DEP · OpenStreetMap contributors (ODbL) · DataSF (PDDL) | 2 m samples; lidar / OSM heights',fontsize=8,color='#484b49');fig.tight_layout(rect=(0,.04,1,1));fig.savefig(out/(name+'.png'));plt.close(fig);print('OVERVIEW',name,flush=True)
if __name__=='__main__':main()

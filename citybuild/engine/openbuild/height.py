"""Canonical elevation field, and (only when a protected square is configured) its exact triangle interpolant."""
import numpy as np
from common import *
class Height:
 def __init__(self):
    self.grid=np.load(DATA/'elevation-cm.npy',mmap_mode='r');self.old=read_json(LEGACY_TERRAIN) if PROT>0 and LEGACY_TERRAIN else None
    if self.old is not None:self.og=np.array(self.old['values_m']);self.n=self.og.shape[1]-1;self.step=2*PROT/self.n
 def original(self,x,y):
    if np.isscalar(x) and np.isscalar(y):
        u=max(0,min(self.n,(x+PROT)/self.step));v=max(0,min(self.n,(y+PROT)/self.step));i=min(int(u),self.n-1);j=min(int(v),self.n-1);a=u-i;b=v-j;g=self.og
        return float(g[j,i]+(g[j,i+1]-g[j,i])*a+(g[j+1,i+1]-g[j,i+1])*b) if a>=b else float(g[j,i]+(g[j+1,i+1]-g[j+1,i])*a+(g[j+1,i]-g[j,i])*b)
    x,y=np.broadcast_arrays(np.asarray(x,dtype=float),np.asarray(y,dtype=float));u=np.clip((x+PROT)/self.step,0,self.n);v=np.clip((y+PROT)/self.step,0,self.n)
    i=np.minimum(u.astype(int),self.n-1);j=np.minimum(v.astype(int),self.n-1);a=u-i;b=v-j
    h00=self.og[j,i];h10=self.og[j,i+1];h11=self.og[j+1,i+1];h01=self.og[j+1,i]
    return np.where(a>=b,h00+(h10-h00)*a+(h11-h10)*b,h00+(h11-h01)*a+(h01-h00)*b)
 def raw(self,x,y):
    if np.isscalar(x) and np.isscalar(y):
        u=max(0,min(self.grid.shape[1]-1,(x-BOUNDS[0])/2));v=max(0,min(self.grid.shape[0]-1,(y-BOUNDS[1])/2));i=min(int(u),self.grid.shape[1]-2);j=min(int(v),self.grid.shape[0]-2);a=u-i;b=v-j;g=self.grid
        vals=[int(g[j,i]),int(g[j,i+1]),int(g[j+1,i+1]),int(g[j+1,i])]
        if -32768 in vals:raise ValueError('Missing elevation sample')
        return (vals[0]*(1-a)*(1-b)+vals[1]*a*(1-b)+vals[2]*a*b+vals[3]*(1-a)*b)/100
    x,y=np.broadcast_arrays(np.asarray(x,dtype=float),np.asarray(y,dtype=float));u=np.clip((x-BOUNDS[0])/2,0,self.grid.shape[1]-1);v=np.clip((y-BOUNDS[1])/2,0,self.grid.shape[0]-1)
    i=np.minimum(u.astype(int),self.grid.shape[1]-2);j=np.minimum(v.astype(int),self.grid.shape[0]-2);a=u-i;b=v-j
    vals=np.stack([self.grid[j,i],self.grid[j,i+1],self.grid[j+1,i+1],self.grid[j+1,i]]).astype(float)/100
    if np.any(vals<=-327):raise ValueError('Missing elevation sample; no silent zero-height fallback')
    return vals[0]*(1-a)*(1-b)+vals[1]*a*(1-b)+vals[2]*a*b+vals[3]*(1-a)*b
 def __call__(self,x,y):
    if self.old is None:return self.raw(x,y)
    if np.isscalar(x) and np.isscalar(y):
        d=max(abs(x),abs(y))-PROT
        if d<=0:return self.original(x,y)
        raw=self.raw(x,y)
        if d>=40:return raw
        bx=max(-PROT,min(PROT,x));by=max(-PROT,min(PROT,y));t=d/40;return raw+(self.original(bx,by)-self.raw(bx,by))*(1-t*t*(3-2*t))
    x,y=np.broadcast_arrays(np.asarray(x,dtype=float),np.asarray(y,dtype=float));raw=self.raw(x,y);d=np.maximum(np.abs(x),np.abs(y))-PROT
    if np.all(d>=40):return raw
    # Match the original triangle surface exactly at the square; decay correction over 40 m.
    bx=np.clip(x,-PROT,PROT);by=np.clip(y,-PROT,PROT);t=np.clip(d/40,0,1);weight=1-t*t*(3-2*t)
    corrected=raw+(self.original(bx,by)-self.raw(bx,by))*weight
    return np.where(d<=0,self.original(x,y),corrected)

"""Pure-Python camera footprint exclusion, also usable inside Blender."""
def in_ring(x,y,ring):
    inside=False
    for a,b in zip(ring,ring[1:]):
        if (a[1]>y)!=(b[1]>y) and x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]:inside=not inside
    return inside

class Footprints:
    def __init__(self,features):
        self.polygons=[]
        for f in features:
            g=f['geometry'];polys=[g['coordinates']] if g['type']=='Polygon' else g['coordinates'] if g['type']=='MultiPolygon' else []
            for rings in polys:
                xs=[p[0] for p in rings[0]];ys=[p[1] for p in rings[0]];self.polygons.append(((min(xs),min(ys),max(xs),max(ys)),rings))
    def occupied(self,x,y,margin=.40):
        for qx,qy in [(x,y),(x-margin,y),(x+margin,y),(x,y-margin),(x,y+margin)]:
            for (x0,y0,x1,y1),rings in self.polygons:
                if x0<=qx<=x1 and y0<=qy<=y1 and in_ring(qx,qy,rings[0]) and not any(in_ring(qx,qy,r) for r in rings[1:]):return True
        return False

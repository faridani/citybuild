"""A3 base generation with fail-local landmark connector construction."""
import argparse
from common import *
from a4_graph import install
from a2_generate import run
install()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile',required=True);p.add_argument('--output-root',type=Path,default=NEXT);a=p.parse_args()
    try:run(a.tile,a.output_root)
    finally:
        path=a.output_root/a.tile/'manifest.json';graph_path=a.output_root/a.tile/'roads.json.gz'
        if path.exists() and graph_path.exists():
            m=read_json(path);graph=read_json(graph_path)
            from a4_fallbacks import omission
            for r in graph.get('omissions',[]):omission(m,a.tile,r['kind'],r['source_id'],r['reason'],r['fallback'],r)
            if graph.get('omissions'):m['graph_fallback_sha256']=sha(Path(__file__).with_name('a4_graph.py'));write_json(path,m,True)

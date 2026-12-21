"""Compile the closed GEO4 extract into Road93 graph and coverage, without driver data."""
import hashlib, math, sqlite3, struct, sys, tempfile
from pathlib import Path
from collections import Counter, defaultdict
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'map-tools'))
import v3_road_artifact as v3
SECTORS = ROOT/'geo4-tools/source/taxihelper2_workspace/app/src/main/packaged-assets/lutsk-sectors.gpkg'

def rings():
    result=[]
    with sqlite3.connect(SECTORS.as_uri()+'?mode=ro',uri=True) as db:
        for fid,name,b in db.execute('select fid,name,geometry from sectors order by fid'):
            pos=8+[0,32,48,48,64][(b[3]>>1)&7]
            fmt='<' if b[pos] else '>'
            kind,n,size=struct.unpack_from(fmt+'III',b,pos+1)
            if kind!=3 or n!=1: raise ValueError('ROAD_SECTOR_RING')
            result.append((fid,name,[struct.unpack_from(fmt+'dd',b,pos+13+i*16) for i in range(size-1)]))
    if len(result)!=45: raise ValueError('ROAD_SECTOR_COUNT')
    return result

def anchors(graph,buildings):
    g=graph.read_bytes()
    N,E=struct.unpack_from('<ii',g,12)
    nodes=[(x/1e7,y/1e7) for _,y,x in struct.iter_unpack('<qii',g[24:24+16*N])]
    z=rings()
    main=set(range(1,30))-{18,28}
    def zones(pts):
     x,y=np.array(pts).T;out=np.zeros(len(x),int)
     for i,n,p in z:
      u,v=np.array(p).T;ix=np.where((x>=min(u))&(x<=max(u))&(y>=min(v))&(y<=max(v)))[0]
      X,Y=x[ix],y[ix];hit=np.zeros(len(ix),bool)
      for (l,t),(r,b) in zip(p,p[1:]+p[:1]):
       if t!=b:hit^=((t>Y)!=(b>Y))&(X<l+(Y-t)*(r-l)/(b-t))
      out[ix[hit]]=i
     return out
    def xy(p):return ((p[0]-25)*70350,(p[1]-50)*111200)
    def dist(p,q):return math.hypot(p[0]-q[0],p[1]-q[1])
    def cells(p,q):
     for i in range(int(min(p[0],q[0])//175),int(max(p[0],q[0])//175)+1):
      for k in range(int(min(p[1],q[1])//175),int(max(p[1],q[1])//175)+1):yield i,k
    def grid(pts):
     d=defaultdict(list)
     for i,p in enumerate(pts):d[next(cells(p,p))].append(i)
     return d
    def near(d,p,r):
     for c in cells((p[0]-r,p[1]-r),(p[0]+r,p[1]+r)):yield from d.get(c,())
    def sample(pts,num):
     assert len(pts)>=num
     w=list(map(xy,pts));d=grid(w);cost=np.full(len(w),700.);out=[]
     for _ in range(num):
      i=int(cost.argmax());p=w[i];out.append(pts[i])
      for k in near(d,p,cost[i]):cost[k]=min(cost[k],dist(p,w[k]))
      cost[i]=-1
     return out
    nodes=list(dict.fromkeys(nodes))
    Z=zones(nodes)
    homes=list(map(xy,buildings))
    hd=grid(homes)
    from functools import lru_cache
    @lru_cache(None)
    def home(p):
     q=xy(p);return any(dist(q,homes[i])<=100 for i in near(hd,q,100))
    sub=[p for p,i in zip(nodes,Z) if i not in main]
    sel=sample([p for p,i in zip(nodes,Z) if i in main],5738)+sample([p for p in sub if home(p)],1050)+sample([p for p in sub if not home(p)],384)
    assert len(set(sel))==7172
    nodes={(x/1e7,y/1e7):(id,y,x) for id,y,x in struct.iter_unpack('<qii',g[24:24+16*N])}
    parent=list(range(N))
    def root(i):
     while i!=parent[i]:
      parent[i]=parent[parent[i]]
      i=parent[i]
     return i
    start=24+16*N
    for u,v in struct.iter_unpack('<ii16x',g[start:start+24*E]):
     u,v=root(u),root(v)
     parent[max(u,v)]=min(u,v)
    global_ids={v:i for i,v in enumerate(sorted(set(map(root,range(N)))))}
    component={node:global_ids[root(i)] for i,(node,_,_) in enumerate(struct.iter_unpack('<qii',g[24:start]))}
    count=Counter()
    out=bytearray(struct.pack('<8sii',b'THAIV3',1,len(sel)))
    for p in sel:
     node,y,x=nodes[tuple(p)]
     cell=(math.floor(6378137*math.radians(p[0])*math.cos(math.radians(50.7472))/350),math.floor(6378137*math.radians(p[1])/350))
     out.extend(struct.pack('<iiiiqiii',*cell,count[cell],component[node],node,y,x,1))
     count[cell]+=1
    return bytes(out)

def compile_pair(pbf):
    import osmium
    homes=[]
    with tempfile.TemporaryDirectory(dir=pbf.parent) as tmp:
        xml=Path(tmp)/'roads.osm'
        with osmium.SimpleWriter(str(xml)) as writer:
            for item in osmium.FileProcessor(str(pbf)).with_locations():
                if item.is_node(): writer.add_node(item)
                elif item.is_way():
                    if 'highway' in item.tags: writer.add_way(item)
                    if 'building' in item.tags and item.nodes and item.nodes[0].location.valid():
                        homes.append((item.nodes[0].lon,item.nodes[0].lat))
                elif item.is_relation() and item.tags.get('type')=='restriction': writer.add_relation(item)
        graph=v3.parse_osm(xml,v3.DEFAULT_BBOX)
        if not (7172<=len(graph.nodes)<=100000 and 0<len(graph.edges)<=500000 and len(graph.restrictions)<=50000):
            raise ValueError(('ROAD_SIZE',len(graph.nodes),len(graph.edges)))
        path=Path(tmp)/'graph.bin'
        v3.write_graph(path,graph)
        return path.read_bytes(),anchors(path,homes)

def attach(file,pair):
    from contextlib import closing
    hashes=[hashlib.sha256(b).hexdigest() for b in pair]
    with closing(sqlite3.connect(file)) as db, db:
        db.execute("CREATE TABLE road93_meta(graph TEXT,anchors TEXT,graph_size INTEGER,anchor_size INTEGER)")
        db.execute("INSERT INTO road93_meta VALUES(?,?,?,?)",(*hashes,*map(len,pair)))
        db.execute("CREATE TABLE road93_parts(kind INTEGER,seq INTEGER,data BLOB,PRIMARY KEY(kind,seq)) WITHOUT ROWID")
        for k,b in enumerate(pair):
            step=131072
            db.executemany("INSERT INTO road93_parts VALUES(?,?,?)",((k,i//step,b[i:i+step]) for i in range(0,len(b),step)))
            if b!=b''.join(r[0] for r in db.execute("SELECT data FROM road93_parts WHERE kind=? ORDER BY seq",(k,))):
                raise ValueError('ROAD_STORE')
    return dict(graph=hashes[0],anchors=hashes[1],core=5738,outer=1434)

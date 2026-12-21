"""Trusted AUTO1 cloud adapter. Explicit modes; rehearsal never downloads GEO or mutates stable.
Production signing only in publish/rehearse-sign. Imports the unchanged pinned compiler.
"""
import argparse,base64,datetime as dt,hashlib,json,os,re,shutil,sqlite3,sys,time,urllib.request,urllib.error
from contextlib import closing
from pathlib import Path
HERE=Path(__file__).resolve().parent
CLOUD=HERE.parent if HERE.name=='auto1' else Path(os.environ.get('GEO4_TOOLS','geo4-tools'))
sys.path.insert(0,str(CLOUD));import stage5 as s
sys.path.insert(0,str(HERE));from auto1 import fingerprint,semantic_contract,semantic_equal,compatibility_summary
from auto1_sources import DEPENDENCY_REGIONS,EUROPE,discover,network_fetch,open_source,retry,transient
from transport import canonical,digest,validate,component,choose,reconstruct
REPO=s.REPO;STATUS_BRANCH='geo4-status';STATUS_PATH='geo4/status.json'
PUBLIC=s.read(CLOUD/'PUBLIC_KEY.json')

def now():return dt.datetime.now(dt.timezone.utc).isoformat().replace('+00:00','Z')
def save(p,obj):p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(canonical(obj))
def report_geofabrik_failure(root,phase,exc):
 code=exc.code if isinstance(exc,urllib.error.HTTPError) else None
 save(root/f'{phase}_FAILURE_RECEIPT.json',dict(
  phase=phase,category='TRANSIENT_SOURCE_EXHAUSTED' if transient(exc) else 'SOURCE_REVIEW_REQUIRED',
  exception_type=type(exc).__name__,http_status=code))

def bounded(url,limit):
 req=urllib.request.Request(url,headers={'User-Agent':'TaxiHelper-GEO4-AUTO1','Accept-Encoding':'identity'})
 for attempt in range(3):
  try:
   with urllib.request.urlopen(req,timeout=30) as r:
    body=r.read(limit+1)
    if len(body)>limit:raise ValueError('METADATA_BOUND')
    return body
  except (urllib.error.URLError,TimeoutError):
   if attempt==2:raise
   time.sleep(2**attempt)
def api(path,method='GET',obj=None):return s.api(path,method,obj,os.environ.get('GITHUB_TOKEN'))
def channel():
 ref=api('git/ref/heads/'+s.CHANNEL);head=ref['object']['sha']
 body=bounded('https://raw.githubusercontent.com/'+REPO+'/'+head+'/'+s.CHANNEL_FILE,32768)
 c=s.verify_signature(body,PUBLIC,s.CHANNEL_DOMAIN)
 if c['contract']!='GEO4_CHANNEL_1':raise ValueError('CHANNEL_CONTRACT')
 raw=bounded(c['manifest_url'],c['manifest_bytes'])
 if len(raw)!=c['manifest_bytes'] or digest(raw)!=c['manifest_sha256']:raise ValueError('EXACT_MANIFEST')
 m=s.verify_signature(raw,PUBLIC);validate(m,signed_predecessor=True)
 if m['sequence']!=c['sequence'] or m['logical_identity']!=c['logical_identity']:raise ValueError('CHANNEL_BINDING')
 tag=c['manifest_url'].split('/releases/download/',1)[1].split('/',1)[0]
 release=api('releases/tags/'+tag)
 if release is None or release['draft'] or release['tag_name']!=tag:raise ValueError('PUBLISHED_PREDECESSOR')
 return dict(head=head,channel=c,manifest=m,manifest_sha256=digest(raw),release_published_at=release['published_at'])
def read_status():
 ref=api('git/ref/heads/'+STATUS_BRANCH)
 if not ref:return None,None
 head=ref['object']['sha']
 return head,json.loads(bounded('https://raw.githubusercontent.com/'+REPO+'/'+head+'/'+STATUS_PATH,16384))
def road_sources():
 return HERE/'road93.py',CLOUD.parent/'map-tools/v3_road_artifact.py'

def build_road(target):
 import road93
 selected=target/'selected.osm.pbf'
 desc=target/'resolve1/descriptor.json'
 db=desc.with_name('evidence.sqlite')
 side=s.read(desc)
 if s.sha(selected)!=s.read(target/'EXTRACTION.json')['extract_sha256'] or s.sha(db)!=side['sha256'] or s.sha(road93.SECTORS)!=side['sector_sha256']:
  raise ValueError('ROAD93_SOURCE')
 result=road93.attach(db,road93.compile_pair(selected))
 side.update(sha256=s.sha(db),bytes=db.stat().st_size)
 save(desc,side)
 config=s.read(target/'CONFIG.json')
 for path in road_sources():
  config['pins'].append(dict(path=str(path.resolve()),role='compiler:'+path.name,bytes=path.stat().st_size,sha256=s.sha(path)))
 save(target/'CONFIG.json',config)
 save(target/'PHASE_ROAD93.json',result)

def inputs(cfg):
 # Immutable source lock covers all accepted compiler/ABI/policy/AOI bytes. Runtime paths excluded.
 lock=s.source_check();by={x['path']:x['sha256'] for x in lock['files']}
 def role(role,sha):return role,dict(sha256=sha)
 return dict(contract='GEO4_AUTO1_INPUTS_1',pins=dict([
 role('dated_osm',cfg['osm']['sha256']),role('additional_private_map_data',cfg['capsules'][0]['sha256']),
 role('historical_supplement',cfg.get('epoch_closure_policy',cfg['capsules'][1]['sha256'])),role('compiler',digest(canonical([s.sha(CLOUD/'SOURCE_LOCK.json'),*[s.sha(p) for p in road_sources()]]))),
 role('policy',next(v for k,v in by.items() if k.endswith('/INCLUSION_POLICY.json'))),
 role('aoi',next(v for k,v in by.items() if k.endswith('/AOI_PROPOSAL.geojson'))),
 role('sector',by['taxihelper2_workspace/app/src/main/packaged-assets/lutsk-sectors.gpkg']),
 role('capabilities',digest(canonical(channel_caps())))]))
def channel_caps():return dict(schema='GEO2_MASTER_1',reader='GEO3_DISK_1',normalizer='GEO2_NFKC_CASEFOLD_ALNUM_V1',evidence='RESOLVE1_COMPLETE_GEOMETRY_SOURCE_ALIAS_1',adapter='RESOLVE1_GEOMETRY_SOURCE_ALIAS_4',transport='GEO4_PACKED_ZLIB_1')
def plan(root,mode):
 root.mkdir(parents=True,exist_ok=False);s.source_check()
 prior=channel();_,status=read_status();cfg=s.config('osm261019.json')
 result=dict(contract='GEO4_AUTO1_CYCLE_1',started_at=now(),mode=mode,executable_sha=os.environ.get('GITHUB_SHA','LOCAL'),prior=prior,config=cfg,source_lock_sha256=s.sha(CLOUD/'SOURCE_LOCK.json'),legacy_release_id=cfg['legacy_release_id'])
 if api('releases/latest')['id']!=cfg['legacy_release_id']:raise ValueError('LEGACY_LATEST_CHANGED')
 if mode=='resume':result.update(action='RESUME')
 elif mode=='rehearse':
  if prior['manifest']['identity']['source_sha256']!=cfg['osm']['sha256']:raise ValueError('REHEARSAL_NOT_CURRENT_PIN')
  result.update(action='REHEARSAL_UNCHANGED',inputs=inputs(cfg))
 else:
  try:source=discover(network_fetch,dt.datetime.now(dt.timezone.utc).date())
  except Exception as exc:
   report_geofabrik_failure(root,'PLAN',exc);raise
  result['discovery']=source;cfg['epoch_closure_policy']=epoch_closure_policy()
  # Dated identity + stable supplier signals reuse only a previously exact acquired SHA receipt.
  old=(status or {}).get('acquired_source')
  stable_keys=['url','date','bytes','md5','etag','last_modified']
  if old and all(source.get(k)==old.get(k) for k in stable_keys) and re.fullmatch('[a-f0-9]{64}',old.get('sha256','')):
   cfg['osm']=dict(date=dt.date.fromisoformat(source['date']).strftime('%y%m%d'),url=source['url'],bytes=source['bytes'],sha256=old['sha256'])
   exact=inputs(cfg);result['inputs']=exact
   unchanged=status.get('checked_fingerprint')==fingerprint(exact) and status.get('last_successful_check')
   result['action']='UNCHANGED_INPUTS' if unchanged else 'BUILD_ONCE'
  else:result['action']='ACQUIRE_HASH_BUILD_ONCE'
 save(root/'CYCLE.json',result)
 output=os.environ.get('GITHUB_OUTPUT')
 if output:
  with open(output,'a',encoding='utf-8') as f:f.write('action='+result['action']+'\n')
 return result

def acquire(source,target):
 partial=target.with_suffix('.pbf.partial')
 if target.exists() or partial.exists():raise FileExistsError(target)
 size=source['bytes']
 h=hashlib.sha256();md5=hashlib.md5();n=0
 # Keep one exclusively created file and the exact streaming digest state for this job.
 with partial.open('xb') as out:
  def download():
   nonlocal h,md5,n
   if n==size:return
   try:
    response=open_source(source['url'],'GET',60,offset=n)
   except urllib.error.HTTPError as exc:
    if not n or exc.code!=416:raise
    exc.close()
    response=open_source(source['url'],'GET',60)
    if response.status!=200:
     response.close()
     raise ValueError('DATED_RANGE_FALLBACK')
   with response as r:
    if r.headers.get('Content-Encoding','identity') not in ('identity',''):raise ValueError('SOURCE_ENCODING')
    if r.status==206 and n:
     if r.headers.get('Content-Range')!=f'bytes {n}-{size-1}/{size}':raise ValueError('DATED_RANGE')
     print(f'Geofabrik resume at {n}/{size}',flush=True)
    elif r.status==200:
     if n:
      print('Geofabrik returned full response, restarting safely',flush=True)
      out.seek(0);out.truncate();n=0;h=hashlib.sha256();md5=hashlib.md5()
    else:raise ValueError('DATED_HTTP_STATUS')
    if int(r.headers.get('Content-Length','-1'))!=size-n:raise ValueError('DATED_SIZE_HEADER')
    for data in iter(lambda:r.read(1<<20),b''):
     if n+len(data)>size:raise ValueError('DATED_SIZE_OVERFLOW')
     if out.write(data)!=len(data):raise ValueError('DATED_LOCAL_WRITE')
     h.update(data);md5.update(data);n+=len(data)
   if n!=size:raise ConnectionError('DATED_TRANSFER_TRUNCATED')
  retry(download,"Geofabrik PBF")
  if n!=size or md5.hexdigest()!=source['md5']:raise ValueError('DATED_TRANSPORT_INTEGRITY')
 partial.rename(target)
 return h.hexdigest()

def save_missing_dependencies(root):
 master=root/'candidate/master.sqlite'
 if not master.is_file():return
 with closing(sqlite3.connect(master.resolve().as_uri()+'?mode=ro',uri=True)) as db:
  query='FROM members m LEFT JOIN objects o ON o.oid=m.child WHERE o.oid IS NULL'
  count=db.execute('SELECT COUNT(*) '+query).fetchone()[0]
  examples=db.execute('SELECT m.parent,m.child '+query+' ORDER BY m.parent,m.ordinal LIMIT 500').fetchall()
 before=root/'candidate/CLOSURE_PRIVATE.json'
 original=s.read(before) if before.is_file() else {}
 save(root/'DEPENDENCY_FAILURE_RECEIPT.json',dict(
  before_supplement=dict(missing_edges=original.get('reference_missing_count'),
                         examples=original.get('missing_examples',[])),
  after_failure=dict(missing_edges=count,examples=examples,example_limit=500)))
 print(f"Supplement closure: {count} missing edges; first examples: {examples[:12]}",flush=True)

def header_gate(path,source):
 import osmium
 with osmium.io.Reader(str(path),osmium.osm.NOTHING) as r:
  header=r.header();stamp=dt.datetime.fromisoformat(header.get('osmosis_replication_timestamp').replace('Z','+00:00'))
  date=dt.date.fromisoformat(source['date'])
  if not date-dt.timedelta(days=1)<=stamp.date()<=date:raise ValueError('DATED_HEADER_EPOCH')
  bounds=header.box()
  aoi=s.read(s.SOURCE/'docs/taxihelper_2_0/geo1/AOI_PROPOSAL.geojson')['features'][0]['geometry']['coordinates']
  points=[]
  def coordinates(value):
   if len(value)>=2 and all(isinstance(x,(int,float)) for x in value[:2]):points.append(value[:2])
   else:
    for item in value:coordinates(item)
  coordinates(aoi)
  if not bounds.valid() or not points or not all(bounds.bottom_left.lon<=lon<=bounds.top_right.lon and bounds.bottom_left.lat<=lat<=bounds.top_right.lat for lon,lat in points):raise ValueError('DATED_HEADER_COVERAGE')
def epoch_closure_policy():
 return digest(canonical(dict(contract='GEO4_SAME_EPOCH_CLOSURE_1',
  compiler=s.sha(HERE/'epoch_closure.py'),adapter=s.sha(__file__),transport=s.sha(HERE/'auto1_sources.py'),
  regions=DEPENDENCY_REGIONS)))

def dependency_epoch(url,size):
 import osmium
 def read():
  with open_source(url,'GET',30,prefix=True) as r:
   if r.status!=206 or r.headers.get('Content-Range')!=f'bytes 0-4095/{size}':raise ValueError('DEPENDENCY_EPOCH_RANGE')
   payload=r.read(4097)
  if len(payload)!=4096:raise ConnectionError('DEPENDENCY_HEADER_TRUNCATED')
  with osmium.io.Reader(osmium.io.FileBuffer(payload,'pbf'),osmium.osm.NOTHING) as reader:
   return reader.header().get('osmosis_replication_timestamp')
 return retry(read,'Geofabrik dependency header',delays=(10,30,60))

def epoch_sources(root,pbf,source,epoch,records):
 try:
  yield from _epoch_sources(root,pbf,source,epoch,records)
 except Exception as exc:
  if transient(exc):report_geofabrik_failure(root,'ACQUIRE',exc)
  raise

def _epoch_sources(root,pbf,source,epoch,records):
 yield pbf
 stamp=dt.date.fromisoformat(source['date']).strftime('%y%m%d')
 total=0
 for region in DEPENDENCY_REGIONS:
  name=region.rsplit('/',1)[-1]
  url=f'{EUROPE}{region}/{name}-{stamp}.osm.pbf'
  try:
   status,headers,_=network_fetch(url,'HEAD',0)
  except urllib.error.HTTPError as exc:
   if exc.code==404:continue
   raise
  size=int(headers.get('content-length','-1'))
  if status!=200 or size<=4096:raise ValueError('DEPENDENCY_SIZE')
  if total+size>4*1024**3:continue
  if epoch!=dependency_epoch(url,size):continue
  _,_,checksum=network_fetch(url+'.md5','GET',4096)
  match=re.match(rb'^([0-9a-f]{32})(?:\s|$)',checksum)
  if not match:raise ValueError('DEPENDENCY_MD5_FORMAT')
  s.guard(root,additional=size)
  target=root/(name+'.osm.pbf')
  exact=acquire(dict(url=url,bytes=size,md5=match[1].decode('ascii')),target)
  records.append(dict(url=url,epoch=epoch,bytes=size,sha256=exact))
  total+=size
  yield target

def close_epoch(root,pbf,source):
 from epoch_closure import IncompleteClosure,complete,geographic_selection
 target=root/'candidate';selected=target/'selected.osm.pbf'
 extract=s.read(target/'EXTRACTION.json');expected=extract['header']['osmosis_replication_timestamp']
 original=s.sha(selected)
 if original!=extract['extract_sha256']:raise ValueError('SELECTED_EXTRACT_HASH')
 records=[];expanded=target/'selected-closed.osm.pbf'
 scoped=target/'selected-geographic.osm.pbf'
 spatial=s.read(target/'SELECTION_IDS_PRIVATE.json')
 excluded=geographic_selection(selected,scoped,spatial,extract['root_settlements'])
 required=scoped if excluded else selected
 try:additions=complete(required,epoch_sources(root,pbf,source,expected,records),expected,expanded)
 except IncompleteClosure as exc:
  save(root/'EPOCH_CLOSURE_FAILURE_RECEIPT.json',dict(
   epoch=expected,source_sha256=extract['source_sha256'],selected_sha256=original,
   dependency_sources=records,unresolved_count=exc.count,unresolved_examples=exc.examples))
  raise
 payload=target/'selected-closed-dependencies.osm.pbf'
 if additions:expanded.replace(selected)
 elif excluded:scoped.replace(selected)
 final=s.sha(selected)
 receipt=dict(contract='GEO4_SAME_EPOCH_CLOSURE_1',epoch=expected,source_sha256=extract['source_sha256'],
   selected_sha256=original,closed_sha256=final,dependency_sources=records,added_count=len(additions),
   excluded_train_route_relations=excluded,
   dependency_payload_sha256=s.sha(payload) if additions else None,missing_after=0)
 for record in records:
  region=record['url'].rsplit('/',2)[1]
  (root/(region+'.osm.pbf')).unlink()
 proof=target/'EPOCH_CLOSURE_RECEIPT.json'
 save(proof,receipt);save(root/proof.name,receipt)
 extract['extract_sha256']=final
 save(target/'EXTRACTION.json',extract)
 config=s.read(target/'CONFIG.json')
 for path,role in [(HERE/'epoch_closure.py','compiler:epoch_closure.py'),(proof,'same_epoch_closure'),(selected,'same_epoch_closed_extract')]:
  config['pins'].append(dict(path=str(path.resolve()),role=role,bytes=path.stat().st_size,sha256=s.sha(path)))
 save(target/'CONFIG.json',config)
 return s.sha(proof)

def reconstruct_prior(root,prior):
 dest=root/'previous';dest.mkdir();assets=dest/'assets';assets.mkdir()
 for c in prior['manifest']['components']:
  s.guard(root,additional=c['full']['bytes']+c['raw_bytes'])
  asset=c['full'];s.fetch(prior['channel']['manifest_url'].rsplit('/',1)[0]+'/'+asset['name'],assets/asset['name'],asset['bytes'],asset['sha256'])
  target=dest/('mobile.sqlite' if c['role']=='base' else 'resolve1/evidence.sqlite');target.parent.mkdir(exist_ok=True)
  reconstruct(c,dest/'NO_BASE',assets,target,'full');(assets/asset['name']).unlink()
 return dest

def build(root):
 c=s.read(root/'CYCLE.json');cfg=c['config'];s.guard(root,minimum=16*1024**3);s.source_check()
 source=c['discovery'];pbf=root/'dated.osm.pbf';s.phase(root,'AUTO1_ACQUIRE')
 try:exact=acquire(source,pbf);header_gate(pbf,source)
 except Exception as exc:
  report_geofabrik_failure(root,'ACQUIRE',exc);raise
 cfg['osm']=dict(date=dt.date.fromisoformat(source['date']).strftime('%y%m%d'),url=source['url'],bytes=source['bytes'],sha256=exact)
 if cfg.get('epoch_closure_policy')!=epoch_closure_policy():raise ValueError('EPOCH_CLOSURE_POLICY_BINDING')
 asset=cfg['capsules'][0]
 s.fetch(asset['url'],root/asset['name'],asset['bytes'],asset['sha256'])
 sys.path.insert(0,str(s.TOOLS));from unpack_input import unpack
 unpack(root/asset['name'],asset['sha256'],root/'inputs')
 (root/'supplement').mkdir()
 s.command('prepare.py','--source',pbf,'--additional',root/'inputs/additional','--dependencies',root/'inputs/dependencies','--supplement',root/'supplement','--output',root/'candidate')
 for phase in ['extract','epoch_closure','build','verify','sidecar']:
  s.guard(root);s.phase(root,'AUTO1_'+phase)
  if phase=='epoch_closure':
   cfg['epoch_closure_receipt_sha256']=close_epoch(root,pbf,source)
  else:
   s.command('compiler.py','--config',root/'candidate/CONFIG.json','--phase',phase)
   if phase=='build':
    graph=s.read(root/'candidate/CLOSURE_PRIVATE.json')
    if graph['reference_missing_count'] or graph['relation_cycles']:
     save_missing_dependencies(root)
     raise ValueError('MASTER_GRAPH_CLOSURE')
 s.guard(root);s.phase(root,'AUTO1_road93')
 build_road(root/'candidate')
 from semantic_passport import passport
 target=root/'candidate';new=passport(target);previous=reconstruct_prior(root,c['prior'])
 m=c['prior']['manifest'];b=next(x for x in m['components'] if x['role']=='base');r=next(x for x in m['components'] if x['role']=='resolver')
 old_config=s.read(target/'CONFIG.json')
 for pin in old_config['pins']:
  if pin['role']=='dated_osm':pin['sha256']=m['identity']['source_sha256']
 save(previous/'CONFIG.json',old_config);save(previous/'MOBILE_COMPLETE.json',dict(sha256=b['raw_sha256'],revision=b['version']))
 save(previous/'resolve1/descriptor.json',dict(geo_sha256=b['raw_sha256'],geo_version=b['version']))
 old=passport(previous)
 # Before parity exclusions, old raw policy binding must match the pinned policy exactly.
 policy=next(Path(x['path']) for x in old_config['pins'] if x['role']=='contract:INCLUSION_POLICY.json')
 with sqlite3.connect((previous/'mobile.sqlite').resolve().as_uri()+'?mode=ro',uri=True) as db:meta=dict(db.execute('SELECT key,value FROM meta'))
 can_compare=m['identity']['sector_sha256']==inputs(cfg)['pins']['sector']['sha256'] and meta.get('policy')==s.sha(policy) and m['capabilities']==channel_caps() and m['identity']['aoi_sha256']==next(x['sha256'] for x in old_config['pins'] if x['role']=='aoi')
 c.update(config=cfg,inputs=inputs(cfg),acquired_source=dict(source,sha256=exact),semantic_contract=semantic_contract(inputs(cfg)))
 save(root/'SEMANTIC_NEW.json',new);save(root/'SEMANTIC_OLD.json',old)
 if can_compare and semantic_equal(old,new):c['action']='UNCHANGED_CONTENT'
 else:
  bundle=root/'bundle';bundle.mkdir();s.guard(root,additional=6*1024**3)
  manifest=s.package(target,bundle,m['sequence']+1,previous)
  dependency_payload=target/'selected-closed-dependencies.osm.pbf'
  if dependency_payload.is_file():shutil.copyfile(dependency_payload,bundle/'epoch-dependencies.osm.pbf')
  checks=[]
  for spec in manifest['components']:
   prior_file=previous/('mobile.sqlite' if spec['role']=='base' else 'resolve1/evidence.sqlite')
   for mode in ['full','compact']:
    path=root/'reconstruct-test.sqlite';s.guard(root,additional=spec['raw_bytes']);checks.append(dict(role=spec['role'],**reconstruct(spec,prior_file,bundle,path,mode)));path.unlink()
  save(bundle/'BUILD_RECEIPT.json',dict(status='PASS',contract='GEO4_AUTO1_BUILD_1',source_lock_sha256=c['source_lock_sha256'],config_sha256=digest(canonical(cfg)),logical_identity=manifest['logical_identity'],prior_head=c['prior']['head'],prior_manifest_sha256=c['prior']['manifest_sha256'],exact_reconstruction=checks,semantic_sha256=digest(canonical(new))))
  save(bundle/'SEMANTIC.json',new);shutil.copyfile(CLOUD/'INPUT_NOTICE.txt',bundle/'NOTICE.txt');save(bundle/'CYCLE.json',c)
  c['action']='VERIFIED_RELEASE'
 save(root/'CYCLE.json',c)
 output=os.environ.get('GITHUB_OUTPUT')
 if output:
  with open(output,'a',encoding='utf-8') as f:f.write('action='+c['action']+'\n')

def verify_bundle(bundle):
 m=s.read(bundle/'manifest.unsigned.json');validate(m);receipt=s.read(bundle/'BUILD_RECEIPT.json');cycle=s.read(bundle/'CYCLE.json')
 if cycle.get('executable_sha')!=os.environ.get('GITHUB_SHA','LOCAL'):raise ValueError('RESUME_EXECUTABLE_REF')
 if m['identity']['sector_sha256']!=cycle['inputs']['pins']['sector']['sha256'] or m['identity']['aoi_sha256']!=cycle['inputs']['pins']['aoi']['sha256']:raise ValueError('RESUME_GEOGRAPHY')
 if receipt['contract']!='GEO4_AUTO1_BUILD_1' or receipt['status']!='PASS' or receipt['source_lock_sha256']!=s.sha(CLOUD/'SOURCE_LOCK.json'):raise ValueError('RESUME_SOURCE_LOCK')
 if receipt['config_sha256']!=digest(canonical(cycle['config'])) or receipt['logical_identity']!=m['logical_identity'] or m['sequence']!=cycle['prior']['manifest']['sequence']+1:raise ValueError('RESUME_CONFIG_SEQUENCE')
 if m['identity']['source_sha256']!=cycle['config']['osm']['sha256']:raise ValueError('RESUME_SOURCE')
 if receipt['prior_head']!=cycle['prior']['head'] or receipt['prior_manifest_sha256']!=cycle['prior']['manifest_sha256']:raise ValueError('RESUME_PREDECESSOR')
 if digest(canonical(s.read(bundle/'SEMANTIC.json')))!=receipt['semantic_sha256']:raise ValueError('RESUME_SEMANTICS')
 checks=receipt['exact_reconstruction']
 for spec in m['components']:
  for mode in ['full','compact']:
   matching=[x for x in checks if x.get('role')==spec['role'] and x.get('mode')==mode and x.get('sha256')==spec['raw_sha256'] and x.get('raw_bytes')==spec['raw_bytes']]
   if len(matching)!=1:raise ValueError('RESUME_RECONSTRUCTION')
  for asset in [spec['full'],*spec['packs']]:
   p=bundle/asset['name']
   if p.stat().st_size!=asset['bytes'] or s.sha(p)!=asset['sha256']:raise ValueError('RESUME_PAYLOAD')
 proof=s.read(bundle/'completeness.json')
 if (bundle/'completeness.json').stat().st_size!=m['proof']['bytes'] or s.sha(bundle/'completeness.json')!=m['proof']['sha256'] or proof['logical_identity']!=m['logical_identity']:raise ValueError('RESUME_PROOF_BINDING')
 base=next(x for x in m['components'] if x['role']=='base');resolver=next(x for x in m['components'] if x['role']=='resolver')
 closure=proof.get('same_epoch_closure')
 if cycle['config'].get('epoch_closure_policy'):
  if cycle['config']['epoch_closure_policy']!=epoch_closure_policy() or not closure or closure['missing_after']!=0 or closure['source_sha256']!=m['identity']['source_sha256'] or digest(canonical(closure))!=cycle['config'].get('epoch_closure_receipt_sha256'):
   raise ValueError('RESUME_EPOCH_CLOSURE')
  dependency_sha=closure['dependency_payload_sha256']
  if m['identity'].get('dependency_payload_sha256')!=(dependency_sha or digest(b'')) or closure['epoch']!=proof['source_epoch']['osmosis_replication_timestamp']:
   raise ValueError('RESUME_EPOCH_IDENTITY_BINDING')
  if dependency_sha and s.sha(bundle/'epoch-dependencies.osm.pbf')!=dependency_sha:
   raise ValueError('RESUME_EPOCH_PAYLOAD')
 if proof['base_sha256']!=base['raw_sha256'] or proof['base_version']!=base['version'] or proof['resolver_sha256']!=resolver['raw_sha256']:raise ValueError('RESUME_BASE_SIDECAR_BINDING')
 for key in ['raw_to_master','master_to_mobile','postal_units','name_fields']:
  if proof[key]['status']!='PASS' or proof[key].get('errors') or proof[key].get('unexplained_omissions',0):raise ValueError('RESUME_COMPLETENESS')
 return m

def rehearse_sign(root):
 from cryptography.hazmat.primitives.serialization import load_pem_private_key,Encoding,PublicFormat
 key=load_pem_private_key(os.environ['GEO4_SIGNING_KEY_PEM'].encode(),password=None)
 if digest(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw))!=PUBLIC['fingerprint_sha256'] or os.environ['GEO4_SIGNING_KEY_ID']!=PUBLIC['key_id']:raise ValueError('KEY_MISMATCH')
 c=s.read(root/'CYCLE.json');message=canonical(dict(contract='GEO4_AUTO1_READINESS_1',run=os.environ['GITHUB_RUN_ID'],head=c['prior']['head']))
 domain=b'TaxiHelper-GEO4-AUTO1-READINESS-1\0';signature=key.sign(domain+message);key.public_key().verify(signature,domain+message)
 if channel()['head']!=c['prior']['head']:raise ValueError('REHEARSAL_CHANNEL_CHANGED')
 save(root/'READINESS.json',dict(status='PASS',key_id=PUBLIC['key_id'],signature_verified=True,stable_unchanged=True,new_release=False,payload_download_bytes=0))

def resume_origin(run_id):
 if not re.fullmatch('[1-9][0-9]{0,19}',run_id):raise ValueError('RESUME_RUN_ID')
 run=api('actions/runs/'+run_id)
 if run['head_sha']!=os.environ['GITHUB_SHA'] or run['head_branch']!='main' or run['event'] not in ['schedule','workflow_dispatch'] or run['path']!='.github/workflows/geo4-auto1.yml' or run['head_repository']['full_name']!=REPO:raise ValueError('RESUME_RUN_ORIGIN')
 jobs=api('actions/runs/'+run_id+'/jobs?per_page=100')['jobs']
 if not any(x['name']=='GEO4 build' and x['conclusion']=='success' for x in jobs):raise ValueError('RESUME_BUILD_NOT_VERIFIED')

def publish(root):
 c=s.read(root/'bundle/CYCLE.json');os.environ['GEO4_EXPECTED_CHANNEL']=c['prior']['head'];s.publish(root,c['config'],verify_bundle,True)
 save(root/'CYCLE.json',dict(c,action='PUBLISHED',published=verify_bundle(root/'bundle')['logical_identity']))

def status(root,outcome):
 if not (root/'CYCLE.json').exists():
  root.mkdir(parents=True,exist_ok=True);save(root/'CYCLE.json',dict(prior=channel()))
 c=s.read(root/'CYCLE.json');head,previous=read_status();previous=previous or {}
 success=outcome in ['UNCHANGED_INPUTS','UNCHANGED_CONTENT','PUBLISHED']
 record=dict(contract='GEO4_CLOUD_STATUS_1',checked_at=now(),outcome=outcome,last_successful_check=now() if success else previous.get('last_successful_check',c['prior'].get('release_published_at')),last_published=c.get('published',previous.get('last_published',c['prior']['manifest']['logical_identity'])),error_category=None if success or outcome=='REHEARSAL_UNCHANGED' else 'CYCLE_FAILED',run_url='https://github.com/'+REPO+'/actions/runs/'+os.environ['GITHUB_RUN_ID'])
 for key in ['checked_fingerprint','acquired_source','semantic_contract']:
  if key in previous:record[key]=previous[key]
 if success:
  record['checked_fingerprint']=fingerprint(c['inputs']);record['semantic_contract']=semantic_contract(c['inputs'])
  if 'acquired_source' in c:record['acquired_source']=c['acquired_source']
 if len(canonical(record))>16384:raise ValueError('STATUS_BOUND')
 blob=api('git/blobs','POST',dict(content=base64.b64encode(canonical(record)).decode(),encoding='base64'))
 tree_arg=dict(tree=[dict(path=STATUS_PATH,mode='100644',type='blob',sha=blob['sha'])])
 if head:tree_arg['base_tree']=api('git/commits/'+head)['tree']['sha']
 tree=api('git/trees','POST',tree_arg);commit=api('git/commits','POST',dict(message='GEO4 real cycle '+outcome,tree=tree['sha'],parents=[head] if head else []))
 if head:api('git/refs/heads/'+STATUS_BRANCH,'PATCH',dict(sha=commit['sha'],force=False))
 else:api('git/refs','POST',dict(ref='refs/heads/'+STATUS_BRANCH,sha=commit['sha']))
 actual=bounded('https://raw.githubusercontent.com/'+REPO+'/'+commit['sha']+'/'+STATUS_PATH,16384)
 if actual!=canonical(record):raise ValueError('STATUS_READBACK')
 save(root/'STATUS_RECEIPT.json',dict(status='PASS',commit=commit['sha'],stable_head=channel()['head'],outcome=outcome))

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('mode',choices=['plan','build','publish','rehearse-sign','status','resume-origin']);p.add_argument('--root',type=Path,required=True);p.add_argument('--cycle-mode',choices=['rehearse','cycle','resume'],default='rehearse');p.add_argument('--outcome',default='FAILED');a=p.parse_args()
 if a.mode=='plan':plan(a.root,a.cycle_mode)
 elif a.mode=='build':build(a.root)
 elif a.mode=='publish':publish(a.root)
 elif a.mode=='rehearse-sign':rehearse_sign(a.root)
 elif a.mode=='resume-origin':resume_origin(os.environ['GEO4_RESUME_RUN'])
 else:status(a.root,a.outcome)

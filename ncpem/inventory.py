# -*- coding: utf-8 -*-
"""NCAI-QGIS 1.0.0 — national coastal administrative inventory.
QGIS Processing script; QGIS 3.40 target. No third-party Python dependencies.
Screening, not an official coastal-village designation. See README.
"""
import csv
import hashlib
import json
import math
import os
import re
import sqlite3
from collections import Counter, defaultdict, OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    Qgis, QgsProcessing, QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingFeatureSource,
    QgsProcessingParameterFeatureSource, QgsProcessingParameterField,
    QgsProcessingParameterNumber, QgsProcessingParameterBoolean,
    QgsProcessingParameterFile, QgsProcessingParameterFolderDestination,
    QgsProcessingOutputString, QgsFeatureRequest, QgsFeature, QgsFields, QgsField,
    QgsGeometry, QgsPointXY, QgsRectangle, QgsSpatialIndex, QgsCoordinateReferenceSystem,
    QgsCoordinateTransform, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes,
)

VERSION = '1.0.0'
THRESHOLDS = (0, 50, 100, 200)
LEVELS = ('KDEPUM', 'KDCPUM', 'KDPKAB', 'KDPPUM')
NAMES = ('WADMKD', 'WADMKC', 'WADMKK', 'WADMPR')
PATTERNS = (r'\d{2}\.\d{2}\.\d{2}\.\d{4}', r'\d{2}\.\d{2}\.\d{2}', r'\d{2}\.\d{2}', r'\d{2}')
REGIONS = {'11':'Sumatra','12':'Sumatra','13':'Sumatra','14':'Sumatra','15':'Sumatra','16':'Sumatra','17':'Sumatra','18':'Sumatra','19':'Sumatra','21':'Sumatra','31':'Java','32':'Java','33':'Java','34':'Java','35':'Java','36':'Java','51':'Bali and Nusa Tenggara','52':'Bali and Nusa Tenggara','53':'Bali and Nusa Tenggara','61':'Kalimantan','62':'Kalimantan','63':'Kalimantan','64':'Kalimantan','65':'Kalimantan','71':'Sulawesi','72':'Sulawesi','73':'Sulawesi','74':'Sulawesi','75':'Sulawesi','76':'Sulawesi','81':'Maluku','82':'Maluku','91':'Papua','92':'Papua','93':'Papua','94':'Papua','95':'Papua','96':'Papua'}


def clean(v):
    if v is None: return ''
    s = str(v).strip()
    return '' if s.upper() in ('NULL','NONE','NAN','<NULL>') else s


def canonical(code):
    if not re.fullmatch(PATTERNS[0], code): return None
    return (code, code[:8], code[:5], code[:2])


def classify(intersects, distance, confirmed, usable, tol, support):
    if confirmed: return 'DIRECT_CONFIRMED'
    if not usable: return 'UNKNOWN'
    if intersects: return 'DIRECT_INTERSECT'
    if distance is not None and distance <= tol and tol > 0: return 'DIRECT_TOLERANCE'
    if distance is not None and support > 0 and distance <= support: return 'SUPPORT'
    return 'INLAND_SCREENED'


def direct_at(row, t):
    if row['status']=='UNKNOWN': return False
    return bool(row['confirmed'] or row['intersects'] or (t>0 and row['distance_m'] is not None and row['distance_m']<=t))


def csv_write(path, rows, fields):
    tmp = str(path)+'.tmp'
    with open(tmp,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore'); w.writeheader(); w.writerows(rows)
    os.replace(tmp,path)


def read_confirm(path):
    out={}
    if not path: return out
    with open(path,encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if not {'KDEPUM','verified','source'} <= set(reader.fieldnames or []):
            raise ValueError('Confirmation CSV must contain KDEPUM, verified and source')
        for r in reader:
            code=clean(r['KDEPUM']); src=clean(r['source'])
            if clean(r['verified']).lower() in ('true','1','yes','ya','verified'):
                if not canonical(code) or not src: raise ValueError('Invalid confirmation code or source: '+code)
                out[code]=src if code not in out else out[code]+'; '+src
    return out


def read_old(path):
    if not path: return None
    with open(path,encoding='utf-8-sig',newline='') as f:
        r=csv.DictReader(f)
        if 'KDCPUM' not in (r.fieldnames or []): raise ValueError('The NCT CSV must contain KDCPUM')
        return {clean(x['KDCPUM']) for x in r if re.fullmatch(PATTERNS[1],clean(x['KDCPUM']))}


def merge_villages(records, confirms, tol, support):
    """Group by valid village code. Inconsistent hierarchy is not silently accepted."""
    groups=defaultdict(list); invalid=[]
    for r in records:
        if canonical(r['KDEPUM']): groups[r['KDEPUM']].append(r)
        else: invalid.append(r)
    out=[]
    for code, rr in sorted(groups.items()):
        keys=canonical(code)
        identity_ok=all(r['identity_ok'] for r in rr)
        name_options=[sorted({r[n] for r in rr if r[n]}) for n in NAMES]
        name_conflict=any(len(x)>1 for x in name_options)
        usable=[r for r in rr if r['usable'] and r['identity_ok']]
        all_usable=len(usable)==len(rr)
        hit=any(r['intersects'] for r in usable)
        ds=[r['distance_m'] for r in usable if r['distance_m'] is not None]
        distance=min(ds) if ds else None
        confirmed=code in confirms and identity_ok
        # Positive evidence from a valid part can establish screening; incomplete negative cannot.
        positive=hit or (distance is not None and distance<=tol and tol>0)
        eligible=identity_ok and (all_usable or positive)
        status=classify(hit,distance,confirmed,eligible,tol,support)
        flags=sorted({flag for r in rr for flag in r['qa'].split(';') if flag})
        if len(rr)>1: flags.append('MULTIPLE_RECORDS_REVIEW')
        if name_conflict: flags.append('NAME_CONFLICT_REVIEW')
        if not identity_ok: flags.append('PARENT_CONFLICT_UNKNOWN')
        if not all_usable: flags.append('INCOMPLETE_GEOMETRY_PARTS')
        if status=='DIRECT_TOLERANCE': flags.append('PROXIMITY_ONLY_REVIEW')
        if confirmed and not hit: flags.append('CONFIRMED_SOURCE_NO_INTERSECTION')
        row=dict(zip(LEVELS,keys)); row.update({n:' | '.join(vals) for n,vals in zip(NAMES,name_options)})
        row.update(n_records=len(rr),n_usable_parts=len(usable),identity_ok=int(identity_ok),intersects=int(hit),distance_m=distance,
                   confirmed=int(confirmed),confirmation_source=confirms.get(code,''),status=status,
                   qa=';'.join(sorted(set(flags))),region=REGIONS.get(keys[3],'UNMAPPED'))
        for t in THRESHOLDS: row['direct_'+str(t)+'m']=int(direct_at(row,t))
        out.append(row)
    return out,invalid


def aggregate(villages, level):
    ix=LEVELS.index(level); groups=defaultdict(list)
    for r in villages: groups[r[level]].append(r)
    result=[]
    for code, rr in sorted(groups.items()):
        c=Counter(r['status'] for r in rr)
        n=len(rr); direct=sum(v for k,v in c.items() if k.startswith('DIRECT_'))
        n_unknown=c['UNKNOWN']; support=c['SUPPORT']; inland=c['INLAND_SCREENED']
        status='COASTAL_SCREENED' if direct else ('UNKNOWN' if n_unknown else ('SUPPORT_ONLY' if support else 'INLAND_SCREENED'))
        row={k:rr[0][k] for k in LEVELS[ix:]}
        for j in range(ix,4): row[NAMES[j]]=' | '.join(sorted({r[NAMES[j]] for r in rr if r[NAMES[j]]}))
        row.update(region=rr[0]['region'],n_villages=n,n_direct=direct,n_direct_confirmed=c['DIRECT_CONFIRMED'],
                   n_direct_intersect=c['DIRECT_INTERSECT'],n_direct_tolerance=c['DIRECT_TOLERANCE'],n_support=support,
                   n_inland_screened=inland,n_unknown=n_unknown,status=status,n_subdistricts=len({r['KDCPUM'] for r in rr}),
                   n_regencies=len({r['KDPKAB'] for r in rr}),screened_share_pct=100*(n-n_unknown)/n,
                   P01_screened_pct=100*direct/n,P01_if_all_unknown_direct_pct=100*(direct+n_unknown)/n,
                   P01_final_pct='',qa='SCREENING_ONLY'+(';UNKNOWN_VILLAGES' if n_unknown else ''))
        for t in THRESHOLDS: row['n_direct_'+str(t)+'m']=sum(r['direct_'+str(t)+'m'] for r in rr)
        result.append(row)
    return result


def source_fingerprint(src):
    uri=src.sourceName() if not hasattr(src,'source') else src.source()
    # ProcessingFeatureSource may expose name only; actual parameter vector layer is passed here.
    path=uri.split('|')[0]; p=Path(path); info=[]
    if p.exists():
        candidates=list(p.rglob('*')) if p.is_dir() else (list(p.parent.glob(p.stem+'.*')) if p.suffix.lower()=='.shp' else [p])
        for x in sorted(candidates):
            if x.is_file():
                st=x.stat(); info.append([str(x),st.st_size,st.st_mtime_ns])
    return {'uri':uri,'crs':src.crs().authid(),'count':src.featureCount(),'fields':[f.name() for f in src.fields()], 'file_stats':info,
            'subset':src.subsetString() if hasattr(src,'subsetString') else ''}


def file_digest(p):
    if not p: return ''
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()


class NCAIAlgorithm(QgsProcessingAlgorithm):
    def name(self): return 'ncai_coastal_inventory_v1'
    def displayName(self): return 'NCAI v1.0 | National Coastal Administrative Inventory'
    def group(self): return 'NCAI — Coastal Research'
    def groupId(self): return 'ncai_coastal_research'
    def createInstance(self): return NCAIAlgorithm()
    def shortHelpString(self):
        return ('Build a national inventory of villages, districts, regencies or cities, and provinces. Use the complete village layer with no selection or filters. The main outputs are CSV files. Optional GeoPackage footprints cover DIRECT villages only, not entire regencies. The tolerance is a screening criterion, not an official designation. UNKNOWN records are retained. Resume from a SQLite checkpoint using the same inputs and settings.')
    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource('ADMIN','National village boundaries (polygons)',[QgsProcessing.TypeVectorPolygon]))
        self.addParameter(QgsProcessingParameterFeatureSource('COAST','Coastline (lines)',[QgsProcessing.TypeVectorLine]))
        for k in LEVELS:
            self.addParameter(QgsProcessingParameterField(k,'Field '+k,k,'ADMIN',QgsProcessingParameterField.Any))
        self.addParameter(QgsProcessingParameterNumber('TOL','DIRECT screening tolerance (m)',QgsProcessingParameterNumber.Double,100,False,0,500))
        self.addParameter(QgsProcessingParameterNumber('SUPPORT','SUPPORT distance (km, 0 disables it)',QgsProcessingParameterNumber.Double,10,False,0,50))
        self.addParameter(QgsProcessingParameterBoolean('REPAIR','Attempt to repair invalid geometries (results logged, source unchanged)',True))
        self.addParameter(QgsProcessingParameterFile('CONFIRMED','Confirmed coastal villages CSV (optional)',extension='csv',optional=True))
        self.addParameter(QgsProcessingParameterFile('OLD_NCT','Previous NCT DIRECT districts CSV (optional)',extension='csv',optional=True))
        self.addParameter(QgsProcessingParameterBoolean('GPKG','Export DIRECT geometries and footprints at four levels (requires additional processing)',False))
        self.addParameter(QgsProcessingParameterFolderDestination('OUTPUT','Parent output folder'))
        self.addParameter(QgsProcessingParameterFile('RESUME','Previous run folder to resume (optional)',behavior=QgsProcessingParameterFile.Folder,optional=True))
        self.addOutput(QgsProcessingOutputString('RUN_FOLDER','Run folder'))
        self.addOutput(QgsProcessingOutputString('MANIFEST','Manifest'))

    def processAlgorithm(self, parameters, context, feedback):
        admin=self.parameterAsSource(parameters,'ADMIN',context); coast=self.parameterAsSource(parameters,'COAST',context)
        al=self.parameterAsVectorLayer(parameters,'ADMIN',context); cl=self.parameterAsVectorLayer(parameters,'COAST',context)
        if not admin or not coast or not al or not cl: raise QgsProcessingException('Invalid input layer.')
        if not admin.sourceCrs().isValid() or not coast.sourceCrs().isValid(): raise QgsProcessingException('Invalid input coordinate reference system.')
        # Selected-only inputs or subsets undermine a national inventory; reject when detectable.
        for key, layer, source in [('ADMIN',al,admin),('COAST',cl,coast)]:
            if layer.subsetString(): raise QgsProcessingException(key+' has a subset or filter. Remove it before running.')
            if layer.featureCount()>=0 and source.featureCount()>=0 and source.featureCount()!=layer.featureCount(): raise QgsProcessingException(key+' excludes some features. Disable selected features only and remove any feature limit.')
        fieldmap={k:self.parameterAsString(parameters,k,context) for k in LEVELS}
        if len(set(fieldmap.values()))!=4 or any(admin.fields().indexFromName(x)<0 for x in fieldmap.values()): raise QgsProcessingException('Select four distinct code fields present in the layer.')
        tol=self.parameterAsDouble(parameters,'TOL',context); support=self.parameterAsDouble(parameters,'SUPPORT',context)*1000
        if support and support<tol: raise QgsProcessingException('SUPPORT distance must be zero or at least the DIRECT tolerance.')
        repair=self.parameterAsBool(parameters,'REPAIR',context); write_gpkg=self.parameterAsBool(parameters,'GPKG',context)
        confpath=self.parameterAsFile(parameters,'CONFIRMED',context); oldpath=self.parameterAsFile(parameters,'OLD_NCT',context)
        try: confirms=read_confirm(confpath); old=read_old(oldpath)
        except Exception as e: raise QgsProcessingException(str(e))
        fingerprint={'version':VERSION,'admin':source_fingerprint(al),'coast':source_fingerprint(cl),'fieldmap':fieldmap,
                     'tolerance_m':tol,'support_m':support,'repair':repair,'confirmed_sha256':file_digest(confpath),'old_nct_sha256':file_digest(oldpath),'sensitivity_m':list(THRESHOLDS)}
        signature=hashlib.sha256(json.dumps(fingerprint,sort_keys=True).encode()).hexdigest()
        resume=self.parameterAsFile(parameters,'RESUME',context)
        if resume:
            run=Path(resume); dbpath=run/'checkpoint.sqlite'
            if not dbpath.is_file(): raise QgsProcessingException('No checkpoint found in the selected resume folder.')
        else:
            root=Path(self.parameterAsFileOutput(parameters,'OUTPUT',context)); root.mkdir(parents=True,exist_ok=True)
            run=root/('NCAI_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')); run.mkdir(); dbpath=run/'checkpoint.sqlite'
        feedback.pushInfo('Run folder: '+str(run))
        manifest={'version':VERSION,'signature':signature,'inputs':fingerprint,'status':'RUNNING','started_utc':datetime.now(timezone.utc).isoformat(),
                  'caution':'Screening; coastline age, coverage and legal status not validated. P01_screened_pct is not final P01.'}
        def save_manifest():
            p=run/'09_manifest.json'; tmp=p.with_suffix('.tmp'); tmp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8'); os.replace(tmp,p)
        db=sqlite3.connect(str(dbpath)); db.execute('PRAGMA journal_mode=WAL'); previous=None
        try:
            db.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY,value TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS observations (fid INTEGER PRIMARY KEY, data TEXT NOT NULL)')
            previous=db.execute("SELECT value FROM meta WHERE key='signature'").fetchone()
            if resume and (not previous or previous[0]!=signature): raise QgsProcessingException('Inputs or settings have changed. Start a new run instead of resuming.')
            db.execute('INSERT OR IGNORE INTO meta VALUES (?,?)',('signature',signature)); db.commit()
            if resume and (run/'09_manifest.json').exists():
                try:
                    prior=json.loads((run/'09_manifest.json').read_text(encoding='utf-8'))
                    for key in ('coast_features','coast_failed_features','coast_index_chunks','coast_attribute_metadata'):
                        if key in prior: manifest[key]=prior[key]
                except (ValueError,OSError): pass
            save_manifest()
            done={r[0] for r in db.execute('SELECT fid FROM observations')}
            feedback.pushInfo('Checkpoint: %d features already saved.'%len(done))
            if admin.featureCount()<80000: feedback.pushWarning('Fewer than 80,000 features. Verify national coverage or label this run as a pilot. This is not an official validity threshold.')
            if len(done)!=admin.featureCount() or not done:
                self.scan(admin,coast,fieldmap,context,feedback,db,done,tol,support,repair,manifest)
            db.commit()
            if feedback.isCanceled():
                manifest['status']='CANCELED_RESUMABLE'; manifest['n_processed']=db.execute('SELECT COUNT(*) FROM observations').fetchone()[0]; save_manifest()
                return {'OUTPUT':str(run),'RUN_FOLDER':str(run),'MANIFEST':str(run/'09_manifest.json')}
            records=[json.loads(x[0]) for x in db.execute('SELECT data FROM observations ORDER BY fid')]
            if admin.featureCount()>=0 and len(records)!=admin.featureCount(): raise QgsProcessingException('Checkpoint record count differs from the input feature count.')
            villages,invalid=merge_villages(records,confirms,tol,support)
            kec=aggregate(villages,'KDCPUM'); kab=aggregate(villages,'KDPKAB'); prov=aggregate(villages,'KDPPUM')
            self.export_tables(run,records,villages,invalid,kec,kab,prov,old,confirms,manifest,tol)
            manifest['status']='COMPLETED_SCREENING'; manifest['finished_utc']=datetime.now(timezone.utc).isoformat(); save_manifest()
            if write_gpkg and not feedback.isCanceled():
                try:
                    self.export_geometry(run,admin,fieldmap,villages,context,feedback)
                    manifest['gpkg_status']='COMPLETED' if not feedback.isCanceled() else 'CANCELED_OR_PARTIAL'
                except Exception as e:
                    manifest['gpkg_status']='FAILED_OR_PARTIAL'; manifest['gpkg_error']=str(e); feedback.reportError('CSV files are available. GeoPackage export failed: '+str(e))
                save_manifest()
            feedback.setProgress(100); feedback.pushInfo('Completed: '+str(run))
            return {'OUTPUT':str(run),'RUN_FOLDER':str(run),'MANIFEST':str(run/'09_manifest.json')}
        except Exception as e:
            db.commit()
            if not resume or (previous and previous[0]==signature):
                manifest['status']='FAILED_RESUMABLE'; manifest['error']=str(e); save_manifest()
            raise QgsProcessingException(str(e))
        finally: db.close()

    def scan(self,admin,coast,fieldmap,context,feedback,db,done,tol,support,repair,manifest):
        wgs=QgsCoordinateReferenceSystem('EPSG:4326'); tc=context.transformContext()
        ct=QgsCoordinateTransform(coast.sourceCrs(),wgs,tc); at=QgsCoordinateTransform(admin.sourceCrs(),wgs,tc)
        index=QgsSpatialIndex(); chunks={}; cid=0; coast_bad=0; coast_n=0
        feedback.pushInfo('Building the coastline index (up to 64 segments per chunk)...')
        meta_fields=[k for k in ('YEAR','SCALE','SOURCE') if coast.fields().indexFromName(k)>=0]
        meta_values={k:set() for k in meta_fields}
        for f in coast.getFeatures(QgsFeatureRequest().setSubsetOfAttributes(meta_fields,coast.fields()), Qgis.ProcessingFeatureSourceFlag.SkipGeometryValidityChecks):
            if feedback.isCanceled(): return
            coast_n+=1
            for k in meta_fields:
                if clean(f[k]): meta_values[k].add(clean(f[k]))
            try:
                g=QgsGeometry(f.geometry())
                if g.isEmpty(): raise ValueError('empty')
                if g.transform(ct)!=Qgis.GeometryOperationResult.Success: raise ValueError('COAST_TRANSFORM_FAILED')
                if QgsWkbTypes.isCurvedType(g.wkbType()): g.convertToStraightSegment()
                parts=g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
                if not parts or not any(len(p)>=2 for p in parts): raise ValueError('empty line')
                for p in parts:
                    for start in range(0,len(p)-1,64):
                        line=QgsGeometry.fromPolylineXY(p[start:start+65]); cid+=1
                        q=QgsFeature(cid); q.setGeometry(line)
                        if not index.addFeature(q): raise ValueError('index insertion failed')
                        chunks[cid]=line
            except Exception: coast_bad+=1
        if not chunks: raise QgsProcessingException('No valid coastline geometry found.')
        manifest.update(coast_features=coast_n,coast_failed_features=coast_bad,coast_index_chunks=len(chunks),coast_attribute_metadata={k:sorted(v) for k,v in meta_values.items()})
        if coast_bad: feedback.reportError('%d coastline features failed. Negative results are treated as UNKNOWN.'%coast_bad)
        fields=list(fieldmap.values())+[n for n in NAMES if admin.fields().indexFromName(n)>=0]
        req=QgsFeatureRequest().setSubsetOfAttributes(fields,admin.fields())
        # Disable processing-context geometry skipping: inventory every row and record own QA.
        try: req.setInvalidGeometryCheck(QgsFeatureRequest.GeometryNoCheck)
        except AttributeError: pass
        transforms={}; cache=OrderedDict(); maxcache=10000; radius=max(tol,support,max(THRESHOLDS)); n=admin.featureCount(); processed=len(done)
        for f in admin.getFeatures(req, Qgis.ProcessingFeatureSourceFlag.SkipGeometryValidityChecks):
            if feedback.isCanceled(): break
            fid=int(f.id())
            if fid in done: continue
            row={k:clean(f[fieldmap[k]]) for k in LEVELS}; row.update({k:clean(f[k]) if k in fields else '' for k in NAMES})
            code=canonical(row['KDEPUM']); identity_ok=code is not None and tuple(row[k] for k in LEVELS)==code
            flags=[]; hit=False; distance=None; usable=False
            if not identity_ok: flags.append('INVALID_OR_INCONSISTENT_CODE')
            try:
                g=QgsGeometry(f.geometry())
                if g.isEmpty(): raise ValueError('EMPTY_GEOMETRY')
                if QgsWkbTypes.geometryType(g.wkbType())!=QgsWkbTypes.PolygonGeometry: raise ValueError('NOT_POLYGON')
                if not g.isGeosValid():
                    if not repair: raise ValueError('INVALID_GEOMETRY')
                    g=g.makeValid(); flags.append('GEOMETRY_REPAIRED_REVIEW')
                    if g.isEmpty() or QgsWkbTypes.geometryType(g.wkbType())!=QgsWkbTypes.PolygonGeometry or not g.isGeosValid(): raise ValueError('REPAIR_FAILED')
                if g.transform(at)!=Qgis.GeometryOperationResult.Success: raise ValueError('ADMIN_TRANSFORM_FAILED')
                bb=g.boundingBox()
                if bb.xMinimum()<-180 or bb.xMaximum()>180 or bb.yMinimum()<-80 or bb.yMaximum()>84 or bb.width()>180: raise ValueError('OUTSIDE_UTM_OR_DATELINE')
                # Conservative geographic envelope for screening radius in Indonesia.
                lat=max(abs(bb.yMinimum()),abs(bb.yMaximum()))+radius/100000+0.01
                if lat>=89: raise ValueError('POLAR_ENVELOPE')
                dy=radius/100000+0.00001; dx=radius/(100000*math.cos(math.radians(lat)))+0.00001
                box=QgsRectangle(bb.xMinimum()-dx,bb.yMinimum()-dy,bb.xMaximum()+dx,bb.yMaximum()+dy)
                candidates=index.intersects(box)
                for i in candidates:
                    if chunks[i].boundingBox().intersects(bb) and g.intersects(chunks[i]): hit=True; distance=0.0; break
                if not hit and candidates:
                    center=bb.center(); zone=min(60,max(1,int((center.x()+180)//6)+1)); epsg=(32600 if center.y()>=0 else 32700)+zone
                    if epsg not in transforms: transforms[epsg]=QgsCoordinateTransform(wgs,QgsCoordinateReferenceSystem('EPSG:'+str(epsg)),tc)
                    tr=transforms[epsg]; gm=QgsGeometry(g)
                    if gm.transform(tr)!=Qgis.GeometryOperationResult.Success: raise ValueError('METRIC_TRANSFORM_FAILED')
                    if bb.width()>6: flags.append('WIDE_GEOMETRY_UTM_REVIEW')
                    best=float('inf')
                    for i in candidates:
                        key=(epsg,i)
                        if key in cache: lm=cache.pop(key); cache[key]=lm
                        else:
                            lm=QgsGeometry(chunks[i])
                            if lm.transform(tr)!=Qgis.GeometryOperationResult.Success: raise ValueError('COAST_METRIC_TRANSFORM_FAILED')
                            cache[key]=lm
                            if len(cache)>maxcache: cache.popitem(last=False)
                        d=gm.distance(lm)
                        if not math.isfinite(d) or d<0: raise ValueError('DISTANCE_FAILED')
                        best=min(best,d)
                    if best<=radius: distance=best
                    if distance is not None and any(abs(distance-t)<=max(2,t*.01) for t in set(THRESHOLDS+(tol,support)) if t>0): flags.append('NEAR_DISTANCE_THRESHOLD_REVIEW')
                usable=(coast_bad==0 or hit or (distance is not None and distance<=tol and tol>0))
                if coast_bad and not usable: flags.append('INCOMPLETE_COAST_INDEX')
            except Exception as e: flags.append('GEOMETRY_OR_DISTANCE_ERROR:'+str(e)[:160]); usable=False; hit=False; distance=None
            row.update(fid=fid,identity_ok=int(identity_ok),usable=int(usable),intersects=int(hit),distance_m=distance,qa=';'.join(flags))
            db.execute('INSERT OR REPLACE INTO observations VALUES (?,?)',(fid,json.dumps(row,ensure_ascii=False)))
            processed+=1
            if processed%100==0:
                db.commit(); feedback.setProgress(min(90,90*processed/max(1,n)))
            if processed%1000==0: feedback.pushInfo('Processed %d of %d village features'%(processed,n))
        db.commit()

    def export_tables(self,run,records,villages,invalid,kec,kab,prov,old,confirms,manifest,tol):
        vf=list(LEVELS+NAMES)+['region','n_records','n_usable_parts','identity_ok','intersects','distance_m','confirmed','confirmation_source','status','qa']+['direct_'+str(t)+'m' for t in THRESHOLDS]
        csv_write(run/'01_desa_coastal_inventory.csv',villages,vf)
        for fn,rows,level in [('02_kecamatan_coastal_inventory.csv',kec,'KDCPUM'),('03_kabupaten_coastal_inventory.csv',kab,'KDPKAB'),('04_provinsi_coastal_inventory.csv',prov,'KDPPUM')]:
            cols=list(LEVELS[LEVELS.index(level):]+NAMES[LEVELS.index(level):])+['region','status','n_villages','n_subdistricts','n_regencies','n_direct','n_direct_confirmed','n_direct_intersect','n_direct_tolerance','n_support','n_inland_screened','n_unknown','screened_share_pct','P01_screened_pct','P01_if_all_unknown_direct_pct','P01_final_pct','qa']+['n_direct_'+str(t)+'m' for t in THRESHOLDS]
            csv_write(run/fn,rows,cols)
        summary=[]
        for region in sorted(set(r['region'] for r in villages))+['Indonesia']:
            row={'region':region}
            for label,rs in [('desa',villages),('kecamatan',kec),('kabupaten',kab),('provinsi',prov)]:
                subset=[r for r in rs if region=='Indonesia' or r['region']==region]
                row[label+'_total']=len(subset)
                row[label+'_direct']=sum(r['status'].startswith('DIRECT_') if label=='desa' else r['status']=='COASTAL_SCREENED' for r in subset)
                row[label+'_unknown']=sum(r['status']=='UNKNOWN' for r in subset)
                row[label+'_support']=sum(r['status'] in ('SUPPORT','SUPPORT_ONLY') for r in subset)
                row[label+'_inland_screened']=sum(r['status']=='INLAND_SCREENED' for r in subset)
            summary.append(row)
        sf=list(summary[0]); csv_write(run/'05_national_summary.csv',summary,sf)
        qa=[]
        for r in records:
            if r['qa']: qa.append(dict(r,qa_level='FEATURE'))
        for r in villages:
            if r['qa']: qa.append(dict(r,qa_level='VILLAGE'))
        for code in sorted(set(confirms)-{r['KDEPUM'] for r in villages}): qa.append({'KDEPUM':code,'qa':'CONFIRMED_CODE_NOT_IN_ADMIN','qa_level':'CONFIRMATION'})
        csv_write(run/'06_administrative_qa.csv',qa,['qa_level','fid']+list(LEVELS+NAMES)+['identity_ok','usable','n_records','status','qa'])
        sens=[]
        for t in sorted(set(THRESHOLDS+(tol,))):
            selected=[r for r in villages if direct_at(r,t)]
            for region in sorted(set(r['region'] for r in villages))+['Indonesia']:
                rr=[r for r in selected if region=='Indonesia' or r['region']==region]
                sens.append({'tolerance_m':t,'region':region,'desa_direct':len(rr),'kecamatan_direct':len({r['KDCPUM'] for r in rr}),'kabupaten_direct':len({r['KDPKAB'] for r in rr}),'provinsi_direct':len({r['KDPPUM'] for r in rr})})
        csv_write(run/'07_coastline_sensitivity.csv',sens,['tolerance_m','region','desa_direct','kecamatan_direct','kabupaten_direct','provinsi_direct'])
        comp=[]
        if old is not None:
            mapping={r['KDCPUM']:r for r in kec}
            for code in sorted(set(mapping)|old):
                r=mapping.get(code,{}); new=r.get('status')=='COASTAL_SCREENED'
                label='BOTH' if code in old and new else ('OLD_ONLY_REVIEW' if code in old else ('NEW_ONLY_REVIEW' if new else 'NEITHER'))
                comp.append({'KDCPUM':code,'WADMKC':r.get('WADMKC',''),'old_direct':int(code in old),'new_screened_direct':int(new),'new_status':r.get('status','NOT_IN_ADMIN'),'comparison':label})
        csv_write(run/'08_nct_comparison.csv',comp,['KDCPUM','WADMKC','old_direct','new_screened_direct','new_status','comparison'])
        manifest.update(n_source_records=len(records),n_invalid_village_code_records=len(invalid),n_unique_villages=len(villages),
                        n_duplicate_extra_records=sum(r['n_records']-1 for r in villages),n_confirmed_input=len(confirms),
                        n_confirmed_unmatched=len(set(confirms)-{r['KDEPUM'] for r in villages}),national_summary=summary[-1],
                        distance_method='WGS84 exact intersection; nearest candidate line planar distance in village bbox-centre UTM; search radius '+str(max(tol,manifest['inputs']['support_m'],max(THRESHOLDS)))+' m; blank distance means censored or unavailable, distinguish via QA/status.',
                        hierarchy_method='Valid KDEPUM prefix establishes group; parent mismatch marked UNKNOWN. Invalid village codes excluded and logged. Multiple features counted once per village.',
                        sensitivity_note='Fixed 0/50/100/200 m plus configured tolerance; incomplete-part negative evidence excluded; confirmed source included at every threshold.',
                        old_nct_comparison='AVAILABLE' if old is not None else 'NOT_SUPPLIED')

    def export_geometry(self,run,admin,fieldmap,villages,context,feedback):
        import processing
        direct={r['KDEPUM']:r for r in villages if r['status'].startswith('DIRECT_')}
        path=str(run/'10_coastal_inventory.gpkg')
        if os.path.exists(path): os.remove(path)
        fields=QgsFields()
        for k in LEVELS+NAMES+('status','qa'): fields.append(QgsField(k,QVariant.String))
        opt=QgsVectorFileWriter.SaveVectorOptions(); opt.driverName='GPKG'; opt.layerName='desa_pesisir'
        writer=QgsVectorFileWriter.create(path,fields,QgsWkbTypes.MultiPolygon,admin.sourceCrs(),context.transformContext(),opt)
        if writer.hasError()!=QgsVectorFileWriter.NoError: raise RuntimeError(writer.errorMessage())
        try:
            req=QgsFeatureRequest().setSubsetOfAttributes([fieldmap['KDEPUM']],admin.fields())
            for f in admin.getFeatures(req, Qgis.ProcessingFeatureSourceFlag.SkipGeometryValidityChecks):
                if feedback.isCanceled(): return
                r=direct.get(clean(f[fieldmap['KDEPUM']]))
                if not r: continue
                g=QgsGeometry(f.geometry())
                if g.isEmpty(): continue
                if not g.isGeosValid(): g=g.makeValid()
                if g.isEmpty() or not g.isGeosValid() or QgsWkbTypes.geometryType(g.wkbType())!=QgsWkbTypes.PolygonGeometry: continue
                g.convertToMultiType(); out=QgsFeature(fields); out.setGeometry(g); out.setAttributes([r[k] for k in LEVELS+NAMES+('status','qa')])
                if not writer.addFeature(out): raise RuntimeError(writer.errorMessage())
        finally: del writer
        layer=QgsVectorLayer(path+'|layername=desa_pesisir','desa_pesisir','ogr')
        if not layer.isValid(): raise RuntimeError('Could not open the village layer.')
        for key,nm in [('KDCPUM','kecamatan_direct_footprint'),('KDPKAB','kabupaten_direct_footprint'),('KDPPUM','provinsi_direct_footprint')]:
            if feedback.isCanceled(): return
            tmp=str(run/('_tmp_'+key+'.gpkg'))
            if os.path.exists(tmp): os.remove(tmp)
            res=processing.run('native:dissolve',{'INPUT':layer,'FIELD':[key],'OUTPUT':tmp},context=context,feedback=feedback)
            lyr=QgsVectorLayer(res['OUTPUT'],nm,'ogr'); opt=QgsVectorFileWriter.SaveVectorOptions(); opt.driverName='GPKG'; opt.layerName=nm; opt.actionOnExistingFile=QgsVectorFileWriter.CreateOrOverwriteLayer
            if not lyr.isValid(): raise RuntimeError('Invalid dissolve output: '+nm)
            ix=LEVELS.index(key); keep=LEVELS[ix:]+NAMES[ix:]
            opt.attributes=[lyr.fields().indexFromName(k) for k in keep if lyr.fields().indexFromName(k)>=0]
            result=QgsVectorFileWriter.writeAsVectorFormatV3(lyr,path,context.transformContext(),opt)
            del lyr
            if result[0]!=QgsVectorFileWriter.NoError: raise RuntimeError(str(result))
            try: os.remove(tmp)
            except OSError: pass

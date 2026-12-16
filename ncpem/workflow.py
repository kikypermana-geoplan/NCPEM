# SPDX-License-Identifier: GPL-2.0-or-later
import csv, json, hashlib, tempfile
from collections import Counter
from pathlib import Path
from .core import PROFILES, load

FILES = ['NCPEM_Skor_Bukti_Nasional_v2_2.csv','NCPEM_National_Village_Audit_v2_1.csv',
         'PPKT_111_Titik_Audit.csv','ReCZ_Evidence_Register.csv','ReCZ_Audit_38_Provinsi.csv']
SCORE = {'SE':100,'ME':70,'IE':40,'NE':'','NA':''}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f, strict=True))


def index(rows, field):
    result = {r[field]:r for r in rows}
    check(result and len(result)==len(rows) and all(result), 'Duplicate or missing '+field)
    return result


def run(folder, destination, inventory=None):
    paths = [Path(folder)/s for s in FILES]
    load(paths[0])
    baseline, villages, points, register, changes = map(read, paths)
    provinces = index(baseline,'Kode_BIG')
    audit = index(changes,'Kode_BIG')
    evidence = index(register,'ID_bukti')
    check(provinces.keys()==audit.keys(),'Province sets differ')
    village_map = index(villages,'KDEPUM')
    if inventory:
        paths.append(Path(inventory))
        raw = index([r for r in read(paths[-1]) if r['direct_100m']=='1'],'KDEPUM')
        check(raw.keys()==village_map.keys(),'Inventory and QA codes differ')
        for k,r in raw.items():
            check(all(village_map[k].get(f)==v for f,v in r.items()),'Inventory mismatch '+k)
    counts = Counter()
    flags = Counter()
    for r in villages:
        code = r['KDPPUM']
        flag = r['geo_audit']
        check(code in provinces and flag in ('SCREENING_ONLY','ESTUARY_RIVER_REVIEW','LANDLOCKED_EXCLUDE_DIRECT'),'Invalid village QA')
        flags[flag]+=1
        if flag!='LANDLOCKED_EXCLUDE_DIRECT':
            counts[code,{'PERKOTAAN':'U','PERDESAAN':'R','':'Belum_cocok'}[r['BPS_class_final']]]+=1
    index(points,'fid')
    islands = Counter(r['Kode_BIG'] for r in points)
    check(set(islands)<=set(provinces),'Unknown PPKT province')
    cells, stats, log = [], [], []
    for code,r in provinces.items():
        a = audit[code]
        u,b,m = (counts[code,k] for k in ('U','R','Belum_cocok'))
        n = u+b+m
        check([n,u,b,m]==[int(r[k]) for k in ('N_kandidat_QA','U','R','Belum_cocok')], 'BPS mismatch '+code)
        check(islands[code]==int(a['PPKT_total']), 'PPKT mismatch '+code)
        old,new = a['Status_lama'],a['Status_baru']
        ids = list(filter(None,a['Bukti_ID'].split(';')))
        check(old==r['ReCZ_status'] and new in SCORE and (new=='NA')==(n==0),'Status mismatch '+code)
        check(all(evidence[i]['Kode_BIG']==code for i in ids),'Source mismatch '+code)
        check(old==new or (ids and a['Alasan'].strip()),'Missing justification '+code)
        if old!=new:
            log.append(a)
        r.update(ReCZ_status=new,ReCZ_skor_bukti=SCORE[new],PPKT_total=islands[code],ReCZ_before=old,Bukti_ID=a['Bukti_ID'])
        supported, strong = [], []
        for t in PROFILES:
            s = r[t+'_status']
            check((s=='NA')==(not n) and str(r[t+'_skor_bukti'])==str(SCORE[s]),'ESS mismatch '+code+t)
            if s=='SE':
                strong.append(t)
            if s in ('SE','ME'):
                supported.append(t)
            if n:
                cells.append(dict(code=code,region=r['Wilayah'],profile=t,status=s,ready=100*(u+b)>=90*n,
                                  thesis=t=='ReCZ' and bool({'R13','R14'} & set(ids)) and s=='ME' and old not in ('SE','ME')))
        r.update(Jumlah_profil_didukung=len(supported),Profil_didukung_SE_ME=';'.join(supported),
                 Profil_SE_saja=';'.join(strong),Profil_bukti_tertinggi=';'.join(strong or supported or [t for t in PROFILES if r[t+'_status']=='IE']))
        stats.append(dict(code=code,N=n,U=u,R=b,unmatched=m,coverage=round(100*(u+b)/n,2) if n else '',PPKT=islands[code]))
    check(cells,'No applicable cells')
    groups = {t:{c['code'] for c in cells if c['profile']==t and c['status'] in ('SE','ME')} for t in PROFILES}
    def summary(label,subset):
        values = {t:sum(c['profile']==t for c in subset) for t in PROFILES}
        return dict(group=label,**values,total=sum(values.values()))
    accepted = [c for c in cells if c['status'] in ('SE','ME')]
    scenarios = [summary(k,[c for c in accepted if (k not in 'BD' or c['status']=='SE') and
                 (k not in 'CD' or c['ready']) and (k!='E' or not c['thesis'])]) for k in 'ABCDE']
    regions = [summary(k,[c for c in accepted if c['region']==k]) for k in sorted({c['region'] for c in cells})]
    multi = sum(r['Jumlah_profil_didukung']>1 for r in baseline)
    result = dict(version='1.1.0',inputs={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
                  flags=dict(flags),applicable=len(cells),statuses=dict(Counter(c['status'] for c in cells)),
                  multi=multi,changes=len(log),scenarios=scenarios)
    Path(destination).mkdir(exist_ok=True,parents=True)
    out=Path(tempfile.mkdtemp(prefix='NCPEM_',dir=destination))
    def save(name,rows):
        with (out/name).open('w',encoding='utf-8-sig',newline='') as stream:
            w=csv.DictWriter(stream,fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    save('matrix.csv',baseline)
    save('village_summary.csv',stats)
    save('cells.csv',cells)
    save('regions.csv',regions)
    save('scenarios.csv',scenarios)
    save('cooccurrence.csv',[dict(profile=t,**{u:len(groups[t]&groups[u]) for u in PROFILES}) for t in PROFILES])
    save('decisions.csv',changes)
    save('register.csv',register)
    (out/'manifest.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    denominator=len(cells)//5
    html='<meta charset="utf-8"><title>NCPEM</title><main style="max-width:680px;margin:5% auto;font:18px system-ui;color:#164753"><h1>NCPEM | Evidence support</h1>'
    html+=f'<p>{len(accepted)} / {len(cells)} pairs supported · {multi} multi-profile provinces · {len(log)} revisions</p>'
    for t in PROFILES:
        html+=f'<p>{t} &nbsp; <meter style="width:60%" max="{denominator}" value="{len(groups[t])}"></meter> {len(groups[t])}/{denominator}</p>'
    html+='<h2>Sensitivity</h2>'+''.join(f'<p>{label} — {r["total"]}</p>' for label,r in zip(['A · SE + ME','B · SE','C · A with BPS ≥90%','D · B with BPS ≥90%','E · A excluding R13/R14 upgrades'],scenarios))
    (out/'report.html').write_text(html+'<p>Evidence support does not measure spatial dominance.</p></main>',encoding='utf8')
    return out

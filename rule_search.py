"""本命のオッズ帯×買い目の人気で、3連複・3連単の回収率を総当たりで調べる。

2018〜2022年で選んだ条件が、2023〜2024年と2025〜2026年でも続くかを見る。
使い方: python3 rule_search.py （cache/horses.jsonl が必要。fetch_horses.py が作る）
"""
import json
import numpy as np,pandas as pd,features as F
from itertools import product
d=F.load(); d=d[d.surf<2]
pays={}
for l in open('cache/horses.jsonl'):
    j=json.loads(l); pays[j['race_id']]=j['pays']
d=d.sort_values(['race_id','odds','num']); d['pr']=d.groupby('race_id').cumcount()+1
rows=[]
for rid,g in d.groupby('race_id'):
    p=pays[rid]
    if 'Fuku3' not in p or 'Tan3' not in p: continue
    m=dict(zip(g.num.astype(int),g.pr)); o=g.odds.values
    for c,y in p['Fuku3']:
        try: t=sorted(m[h] for h in c)
        except KeyError: continue
        rows.append((rid,g.year.iloc[0] if 'year' in g else int(rid[:4]),g.surf.iloc[0],g.lv.iloc[0],len(g),o[0],o[1],o[2],'trio',*t,y/100))
    for c,y in p['Tan3']:
        try: t=[m[h] for h in c]
        except KeyError: continue
        rows.append((rid,int(rid[:4]),g.surf.iloc[0],g.lv.iloc[0],len(g),o[0],o[1],o[2],'tri',*t,y/100))
h=pd.DataFrame(rows,columns='rid year surf lv n o1 o2 o3 kind a b c pay'.split())
h.to_pickle('cache/hits.pkl'); R=h.drop_duplicates('rid'); print(len(R))
fb=[(1,1.1),(1.2,1.3),(1.4,1.5),(1.6,1.9),(2,2.9),(3,99)]
print('本命オッズ帯ごと：同じ3頭(1,2,x番人気)を1点ずつ買った回収率 3連複 / 3連単1→2→x / 1→x→2')
for lo,hi in fb:
    r=R[(R.o1>=lo)&(R.o1<=hi)]; q=h[h.rid.isin(r.rid)]
    for x in(3,4,5,6):
        f=lambda k,t:(q[(q.kind==k)&(q.a==t[0])&(q.b==t[1])&(q.c==t[2])].pay,(r.n>=x).sum())
        s=[]
        for k,t in(('trio',(1,2,x)),('tri',(1,2,x)),('tri',(1,x,2)),('tri',(2,1,x))):
            v,n=f(k,t); s.append(f'{v.sum()/n:6.1%}±{1.96*np.sqrt((v**2).sum())/n:5.1%}')
        print(lo,hi,'x',x,len(r),*s)
# 総当たり: 条件×買い目。2018-22で選び 23-24で確認 25-26で採点
conds={}
for lo,hi in fb:
    conds[f'本命{lo}-{hi}']=(lambda z,lo=lo,hi=hi:(z.o1>=lo)&(z.o1<=hi))
for (k1,f1) in list(conds.items()):
    for s,nm in((0,'芝'),(1,'ダ')):
        conds[k1+nm]=(lambda z,f1=f1,s=s:f1(z)&(z.surf==s))
    for a,b in((5,10),(11,14),(15,18)): conds[f'{k1} {a}-{b}頭']=(lambda z,f1=f1,a=a,b=b:f1(z)&z.n.between(a,b))
    for a,b in((1,3.5),(3.6,5.9),(6,99)): conds[f'{k1} 2番人気{a}-{b}']=(lambda z,f1=f1,a=a,b=b:f1(z)&z.o2.between(a,b))
    for v in(0,1,2,3,4,5): conds[f'{k1} 級{v}']=(lambda z,f1=f1,v=v:f1(z)&(z.lv==v))
P={'A':(2018,2022),'B':(2023,2024),'C':(2025,2026)}; res=[]
for cn,cf in conds.items():
    r=R[cf(R)]; q=h[cf(h)]
    N={k:np.array([((r.year.between(*v))&(r.n>=x)).sum() for x in range(19)]) for k,v in P.items()}
    for kind,g in q.groupby('kind'):
        g=g[(g[['a','b','c']].max(axis=1)<=10)]
        for t,z in g.groupby(['a','b','c']):
            e=[cn,kind,t]
            for k,v in P.items():
                n=N[k][max(t)]; e+=[n,z[z.year.between(*v)].pay.sum()/n if n else np.nan,(z.year.between(*v)).sum()]
            res.append(e)
x=pd.DataFrame(res,columns='cond kind t nA A hA nB B hB nC C hC'.split()); print('候補',len(x))
ok=x[(x.nA>=200)&(x.hA>=15)]
print('十分な的中数の候補',len(ok)); 
for th in(1.0,1.1,1.2):
    s=ok[ok.A>=th]; f=lambda c:(s[c]*s['n'+c]).sum()/s['n'+c].sum()
    print('A>=',th,len(s),'A',f('A'),'→B',f('B'),'→C',f('C'))
s=ok[(ok.A>=1)&(ok.B>=1)]; print('A,B両方100%超',len(s),'→C',(s.C*s.nC).sum()/s.nC.sum(),'期待される偶然一致との比較: C>=1の割合',(s.C>=1).mean(),'全候補',(ok.C>=1).mean())
print(s.sort_values('B',ascending=False).head(15).to_string())

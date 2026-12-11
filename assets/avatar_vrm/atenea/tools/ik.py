import os
HERE = os.path.dirname(os.path.abspath(__file__))
import numpy as np, pickle
from scipy.optimize import least_squares
from scipy.spatial import cKDTree
D=pickle.load(open(os.path.join(HERE,'body.pkl'),'rb')); L=D['L']; fb=D['fb']; obst=D['obst']; tree=cKDTree(obst)
def Rx(a): c,s=np.cos(a),np.sin(a); return np.array([[1,0,0],[0,c,-s],[0,s,c]])
def Ry(a): c,s=np.cos(a),np.sin(a); return np.array([[c,0,s],[0,1,0],[-s,0,c]])
def Rz(a): c,s=np.cos(a),np.sin(a); return np.array([[c,-s,0],[s,c,0],[0,0,1]])
def eul(v,order):
    m={'X':Rx(v[0]),'Y':Ry(v[1]),'Z':Rz(v[2])}; R=np.eye(3)
    for ch in order: R=R@m[ch]
    return R
S0=L['rShoulder']; E0=L['rElbow0']; W0=L['rWrist0']
U=E0-S0; F=W0-E0                                   # reposo: a lo largo de -X
FING={k:[np.array(p)-W0 for p in v] for k,v in fb.items()}   # base, int, dist relativos a la muñeca (reposo)
UNIT=np.array([0.25,0.35,0.2]); MULT={'Index':0.7,'Middle':1.0,'Ring':1.0,'Little':1.2}
TIPLEN=0.02
N0=np.array([0,-1,0])
NAMES=['Index','Middle','Ring','Little']
def fk(q,curl=(1,1,1,1)):
    """q=[upper(3) ZYX, lower(3) XYZ, hand(3) XYZ]; curl=(index,middle,ring,little) multiplicadores (1=relajado, 5=puño)"""
    Ru=eul(q[0:3],'ZYX'); Rl=eul(q[3:6],'XYZ'); Rh=eul(q[6:9],'XYZ')
    elbow=S0+Ru@U; wrist=elbow+Ru@Rl@F; RH=Ru@Rl@Rh
    out={'shoulder':S0,'elbow':elbow,'wrist':wrist,'RH':RH}
    mid_base=wrist+RH@FING['Middle'][0]
    out['palm']=wrist+RH@(0.6*FING['Middle'][0])
    out['palm_n']=RH@N0
    for k,c in zip(NAMES,curl):
        v0,v1,v2=FING[k]; a=c*UNIT*MULT[k]            # ángulos por segmento (right: +z)
        base=wrist+RH@v0; R1=Rz(a[0]); R2=R1@Rz(a[1]); R3=R2@Rz(a[2])
        p1=base+RH@R1@(v1-v0); p2=p1+RH@R2@(v2-v1); d=(v2-v1)/np.linalg.norm(v2-v1); tip=p2+RH@R3@(d*TIPLEN)
        out[k]=[base,p1,p2,tip]
    return out
# puntos de colisión
# distancia mínima (m) al cuerpo exigida a cada punto; calibrada con el reposo (los brazos ya rozan la chaqueta)
THR_U,THR_F,THR_P,THR_T=0.008,0.012,0.02,0.006
def samples(o):
    pts=[];thr=[]
    for s in (0.4,0.65,0.9): pts.append(o['shoulder']+(o['elbow']-o['shoulder'])*s); thr.append(THR_U)
    for s in (0.1,0.3,0.5,0.7,0.9): pts.append(o['elbow']+(o['wrist']-o['elbow'])*s); thr.append(THR_F)
    pts.append(o['palm']); thr.append(THR_P)
    for k in NAMES: pts.append(o[k][3]); thr.append(THR_T)
    return np.array(pts),np.array(thr)
def clearance(q,curl=(1,1,1,1),thr_scale=1.0):
    o=fk(q,curl); p,t=samples(o); d,_=tree.query(p); return d-t*thr_scale
LIM=dict(lo=np.array([-1.9,-0.6,-1.7, -0.3,0.0,-0.3, -1.75,-0.7,-1.2]),hi=np.array([1.9,1.9,1.7, 0.3,2.6,0.3, 1.75,0.7,1.2]))
IDLE=np.array([0,0.10,1.32, 0,0.52,0, 0,0,0.04])   # brazo DERECHO en reposo (como procedural.js)
def residuals(q,spec,curl):
    o=fk(q,curl); r=[]
    for name,(tgt,w) in spec.get('pos',{}).items():
        pt=o['palm'] if name=='palm' else (o['wrist'] if name=='wrist' else (o['elbow'] if name=='elbow' else o[name][3]))
        r+=list((pt-np.array(tgt))*w)
    if 'palm_n' in spec:
        n,w=spec['palm_n']; r+=list((o['palm_n']-np.array(n)/np.linalg.norm(n))*w)
    for k,(dirv,w) in spec.get('dir',{}).items():                   # dirección del dedo (base->punta)
        d=o[k][3]-o[k][0]; d=d/np.linalg.norm(d); r+=list((d-np.array(dirv)/np.linalg.norm(dirv))*w)
    if 'elbow_y_max' in spec:
        r.append(max(0,o['elbow'][1]-spec['elbow_y_max'])*20)
    if 'elbow_out' in spec:                                          # codo hacia afuera (x mas negativo)
        tgt,w=spec['elbow_out']; r.append(max(0,o['elbow'][0]-tgt)*w)
    cl=clearance(q,curl); r+=list(np.maximum(0,spec.get('margin',0.012)-cl)*25)
    r+=[max(0,abs(q[6])-1.45)*0.35, max(0,abs(q[8])-0.75)*0.35, max(0,abs(q[7])-0.5)*0.35]   # muñeca: preferir rangos naturales
    r+=list((q-spec.get('prior',IDLE))*0.02)                         # preferir poses cercanas al reposo
    return np.array(r)
def solve(spec,curl=(1,1,1,1),starts=40,seed=1,verbose=False):
    rng=np.random.default_rng(seed); best=None
    for s in range(starts):
        q0=rng.uniform(LIM['lo'],LIM['hi']) if s else spec.get('prior',IDLE).copy()
        try: res=least_squares(residuals,q0,args=(spec,curl),bounds=(LIM['lo'],LIM['hi']),max_nfev=200)
        except Exception as e: continue
        if best is None or res.cost<best.cost: best=res
    q=best.x; o=fk(q,curl)
    rep={'q':q,'cost':best.cost,'clear_min':float(clearance(q,curl).min())}
    for name,(tgt,w) in spec.get('pos',{}).items():
        pt=o['palm'] if name=='palm' else (o['wrist'] if name=='wrist' else (o['elbow'] if name=='elbow' else o[name][3]))
        rep['err_'+name]=float(np.linalg.norm(pt-np.array(tgt)))
    if 'palm_n' in spec: rep['palm_n']=o['palm_n']; rep['palm_n_err_deg']=float(np.degrees(np.arccos(np.clip(o['palm_n']@(np.array(spec['palm_n'][0])/np.linalg.norm(spec['palm_n'][0])),-1,1))))
    for k,(dv,w) in spec.get('dir',{}).items():
        d=o[k][3]-o[k][0]; d/=np.linalg.norm(d); rep['dir_err_'+k]=float(np.degrees(np.arccos(np.clip(d@(np.array(dv)/np.linalg.norm(dv)),-1,1))))
    rep['o']=o; return rep
# ---------- interpolación PCHIP (igual que en JS)
def pchip(ts,vs,t):
    ts=np.asarray(ts,float); vs=np.asarray(vs,float); n=len(ts)
    if t<=ts[0]: return vs[0]
    if t>=ts[-1]: return vs[-1]
    h=np.diff(ts); dl=np.diff(vs,axis=0)/h[:,None]
    m=np.zeros_like(vs)
    for i in range(1,n-1):
        for c in range(vs.shape[1]):
            if dl[i-1,c]*dl[i,c]<=0: m[i,c]=0
            else:
                w1=2*h[i]+h[i-1]; w2=h[i]+2*h[i-1]; m[i,c]=(w1+w2)/(w1/dl[i-1,c]+w2/dl[i,c])
    def ends(i0,i1,d0,d1,h0,h1):
        out=np.zeros(vs.shape[1])
        for c in range(vs.shape[1]):
            v=((2*h0+h1)*d0[c]-h0*d1[c])/(h0+h1)
            if np.sign(v)!=np.sign(d0[c]): v=0
            elif np.sign(d0[c])!=np.sign(d1[c]) and abs(v)>abs(3*d0[c]): v=3*d0[c]
            out[c]=v
        return out
    if n>2:
        m[0]=ends(0,1,dl[0],dl[1],h[0],h[1]); m[-1]=ends(n-1,n-2,dl[-1],dl[-2],h[-1],h[-2])
    else: m[0]=m[-1]=dl[0]
    i=np.searchsorted(ts,t)-1; x=(t-ts[i])/h[i]
    h00=2*x**3-3*x**2+1; h10=x**3-2*x**2+x; h01=-2*x**3+3*x**2; h11=x**3-x**2
    return h00*vs[i]+h10*h[i]*m[i]+h01*vs[i+1]+h11*h[i]*m[i+1]

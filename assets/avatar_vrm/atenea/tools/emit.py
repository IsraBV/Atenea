import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
import sys; sys.path.insert(0,HERE)
from gdef import *
import json
NEG=[1,2,4,5,7,8]
def fmt(x): 
    v=round(float(x),4); return ('%g'%v)
def arm_keys(keys,side):
    out=[]
    for k in keys:
        q=k['q'].copy(); shz=k['shz']
        if side=='L':
            for i in NEG: q[i]=-q[i]
            shz=-shz
        out.append([round(k['t'],3)]+[round(float(x),4) for x in q]+[round(shz,4)]+[round(float(c),3) for c in k['curl']])
    return out
OSCMAP={'R.u':'rU','R.l':'rL','R.h':'rH'}
obj={}
for name,gd in G.items():
    o={'dur':gd['dur'],'desc':gd['desc'],'triggers':gd['triggers']}
    arms={}
    if gd['R']: arms['right']=arm_keys(gd['R'],'R')
    if gd['L']: arms['left']=arm_keys(gd['L'],'L')
    if arms: o['arms']=arms
    for k in ('head','torso'):
        if gd[k]: o[k]=[[round(x,4) for x in row] for row in gd[k]]
    if gd['shrug']: o['shrug']=[[round(x,4) for x in row] for row in gd['shrug']]
    if gd['osc']: o['osc']=[{k:(round(v,4) if isinstance(v,float) else v) for k,v in d.items()} for d in gd['osc']]
    if gd['emo']: o['emo']=list(gd['emo'])
    if gd['gaze']: o['gaze']=list(gd['gaze'])
    obj[name]=o
js='// GENERADO por gt/emit.py — poses resueltas con cinemática inversa contra la malla de Atenea_v2_4.vrm.\n'
js+='// Brazos: cada clave = [t, u0,u1,u2, l0,l1,l2, h0,h1,h2, hombroZ, curlÍndice, curlMedio, curlAnular, curlMeñique]\n'
js+='//   u = brazo (orden ZYX), l = antebrazo, h = mano (XYZ). Valores YA en el sistema de cada hueso (izquierdo ya espejado).\n'
js+='// head / torso: [t, pitch, yaw, roll] aditivos · shrug: [t, elevación] · osc: oscilaciones aditivas sobre un canal.\n'
js+='export const GESTURES = '+json.dumps(obj,ensure_ascii=False,separators=(',',':'))+';\n'
open(os.path.join(HERE,'..','src','gestures_data.js'),'w').write(js)
print('gestures_data.js:',len(js),'bytes,',len(obj),'gestos')
# muestras para verificar la paridad Python↔JS de la interpolación
import random
ts=[k['t'] for k in G['saludo']['R']]; V=np.array([np.r_[k['q'],k['shz'],k['curl']] for k in G['saludo']['R']])
samples=[(t,pchip(ts,V,t).tolist()) for t in (0.1,0.3,0.55,1.0,2.0,2.85,3.1,3.39)]
ts2=[r[0] for r in G['aplaudir']['R'] and [[k['t']] for k in G['aplaudir']['R']]]; V2=np.array([np.r_[k['q'],k['shz'],k['curl']] for k in G['aplaudir']['R']])
samples2=[(t,pchip(ts2,V2,t).tolist()) for t in (0.2,0.6,0.75,1.1,1.5,1.9,2.3)]
json.dump({'saludo':samples,'aplaudir':samples2},open(os.path.join(HERE,'pchip_ref.json'),'w'))

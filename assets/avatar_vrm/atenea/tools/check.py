import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
import sys; sys.path.insert(0,HERE)
from gdef import *
CH={'u':0,'l':3,'h':6}
def arm_track(keys,osc,side,dur,fps=60):
    ts=[k['t'] for k in keys]; V=np.array([np.r_[k['q'],k['shz'],k['curl']] for k in keys])
    out=[]; n=int(dur*fps)+1
    for i in range(n):
        t=i/fps; v=pchip(ts,V,t).copy()
        for o in osc:
            if o['ch'][0]==side and o['ch'][1]=='.' and o['ch'][2] in CH:
                idx=CH[o['ch'][2]]+int(o['ch'][3])
                if o['t0']<=t<=o['t1']:
                    ramp=min(1,(t-o['t0'])/o['ramp'],(o['t1']-t)/o['ramp']); ramp=max(0,ramp); ramp=ramp*ramp*(3-2*ramp)
                    v[idx]+=o['amp']*ramp*np.sin(2*np.pi*o['hz']*(t-o['t0'])+o['ph'])
        out.append(v)
    return np.array(out)
if __name__=='__main__':
    print('%-13s %-3s %8s %9s %10s %9s %s'%('gesto','brz','claro mín','en t (s)','vel máx','acel máx','inicio/fin = reposo?'))
    for name,gd in G.items():
        for side,keys in (('R',gd['R']),('L',gd['L'])):
            if not keys: continue
            tr=arm_track(keys,gd['osc'],side,gd['dur'])
            cl=np.array([clearance(v[:9],tuple(v[10:14])).min() for v in tr])
            vel=np.abs(np.diff(tr[:,:9],axis=0))*60; acc=np.abs(np.diff(tr[:,:9],2,axis=0))*3600
            i=int(np.argmin(cl)); idle=Q['idle_'+side.lower()]
            rest=np.abs(tr[0,:9]-idle).max()<1e-6 and np.abs(tr[-1,:9]-idle).max()<1e-6
            flag=''
            if cl.min()<-0.012: flag+=' CHOQUE'
            if vel.max()>9: flag+=' RÁPIDO'
            print('%-13s %-3s %+8.3f %9.2f %8.1f r/s %7.0f   %s%s'%(name,side,cl.min(),i/60,vel.max(),acc.max(),'sí' if rest else 'NO',flag))

import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
import sys; sys.path.insert(0,HERE)
from ik import *
import json, time
P=lambda x,y,z: np.array([x,y,z],float)
OPEN=(0.3,0.3,0.3,0.3); RELAX=(1,1,1,1); FIST=(5,5,5,5); POINT=(0.2,5,5,5)
# nombre -> (spec, curl)
POSES={
 # --- manos al rostro / cuerpo
 'chin':      ({'pos':{'Index':(P(-0.025,1.392,0.090),5)},'dir':{'Index':(P(0,1,-0.15),0.8)},'elbow_y_max':1.17,'margin':0.012}, (0.3,4,4.5,4.5)),
 'chest':     ({'pos':{'palm':(P(-0.045,1.17,0.168),3)},'palm_n':(P(0,0,-1),0.6),'elbow_out':(-0.22,3)}, (0.5,0.5,0.6,0.7)),
 'hip':       ({'pos':{'palm':(P(-0.228,0.985,0.03),3)},'palm_n':(P(1,0,0),0.6),'elbow_out':(-0.34,3)}, (0.8,0.9,1.0,1.1)),
 'facepalm':  ({'pos':{'palm':(P(-0.012,1.49,0.128),3)},'palm_n':(P(0,0,-1),0.6),'dir':{'Middle':(P(0,1,0.15),0.5)}}, (0.4,0.4,0.5,0.5)),
 'shh':       ({'pos':{'Index':(P(-0.004,1.402,0.100),5)},'dir':{'Index':(P(0,1,0),1.0)},'palm_n':(P(0.7,0,-0.3),0.3),'elbow_y_max':1.2}, (0.2,5,5,5)),
 'giggle':    ({'pos':{'palm':(P(-0.035,1.405,0.118),3)},'palm_n':(P(0.4,0,-1),0.6),'dir':{'Middle':(P(0.2,1,0),0.4)}}, (1.8,2.0,2.2,2.4)),
 # --- señalar
 'point_you': ({'pos':{'Index':(P(-0.09,1.30,0.44),3)},'dir':{'Index':(P(0,0,1),1.0)}}, POINT),
 'point_side':({'pos':{'Index':(P(-0.62,1.27,0.20),3)},'dir':{'Index':(P(-0.92,0,0.38),1.0)}}, POINT),
 # --- manos abiertas
 'explain_a': ({'pos':{'palm':(P(-0.17,1.10,0.27),4)},'palm_n':(P(0,0.85,0.5),0.6),'elbow_y_max':1.12}, (0.5,0.5,0.6,0.7)),
 'explain_b': ({'pos':{'palm':(P(-0.20,1.14,0.33),4)},'palm_n':(P(0,0.8,0.55),0.6),'elbow_y_max':1.14}, (0.4,0.4,0.5,0.6)),
 'strike_up': ({'pos':{'palm':(P(-0.20,1.26,0.23),3)},'palm_n':(P(1,0,0),0.6),'dir':{'Middle':(P(0,0.2,1),0.5)}}, (0.6,0.6,0.7,0.8)),
 'strike':    ({'pos':{'palm':(P(-0.21,1.12,0.32),3)},'palm_n':(P(1,0,0),0.6),'dir':{'Middle':(P(0,-0.2,1),0.5)}}, (0.5,0.5,0.6,0.7)),
 'shrug':     ({'pos':{'palm':(P(-0.30,1.03,0.20),4)},'palm_n':(P(0,0.75,0.65),0.6),'elbow_out':(-0.27,3)}, (0.4,0.4,0.5,0.6)),
 'welcome':   ({'pos':{'palm':(P(-0.44,1.12,0.28),3)},'palm_n':(P(0,1,0.35),0.8)}, (0.4,0.4,0.5,0.6)),
 'surprise':  ({'pos':{'palm':(P(-0.20,1.36,0.22),3)},'palm_n':(P(0,0,1),0.7),'dir':{'Middle':(P(0,1,0.1),0.5)}}, (0.2,0.2,0.2,0.3)),
 'clap_closed':({'pos':{'palm':(P(-0.012,1.19,0.27),4)},'palm_n':(P(1,0,0),0.8),'dir':{'Middle':(P(0,0.6,0.8),0.6)}}, (0.5,0.5,0.5,0.5)),
 'clap_open': ({'pos':{'palm':(P(-0.10,1.19,0.25),3)},'palm_n':(P(1,0,0),0.8),'dir':{'Middle':(P(0,0.6,0.8),0.6)}}, (0.5,0.5,0.5,0.5)),
 'fist_low':  ({'pos':{'palm':(P(-0.19,1.30,0.25),3)},'palm_n':(P(1,0,0),0.5)}, FIST),
 'fist_high': ({'pos':{'palm':(P(-0.18,1.45,0.27),3)},'palm_n':(P(1,0,0),0.5)}, FIST),
 'sosoa':     ({'pos':{'palm':(P(-0.17,1.14,0.31),3)},'palm_n':(P(0,-1,0),0.8)}, (0.6,0.6,0.7,0.8)),
}
if __name__=='__main__':
    res={}; t0=time.time()
    for name,(spec,curl) in POSES.items():
        r=solve(spec,curl,starts=30,seed=3); res[name]=r
        errs=' '.join('%s %.1fcm'%(k[4:],v*100) for k,v in r.items() if k.startswith('err_'))
        extra=''
        if 'palm_n_err_deg' in r: extra+=' | palma %.0f°'%r['palm_n_err_deg']
        for k,v in r.items():
            if k.startswith('dir_err_'): extra+=' | dir %s %.0f°'%(k[8:],v)
        ok='OK ' if r['clear_min']>=-0.004 and all(v<0.025 for k,v in r.items() if k.startswith('err_')) else 'REVISAR'
        print('%-12s %-7s err: %s%s | claro mín %+.3f | codo y=%.2f x=%.2f'%(name,ok,errs,extra,r['clear_min'],r['o']['elbow'][1],r['o']['elbow'][0]))
    pickle.dump({k:{'q':v['q'].tolist(),'curl':POSES[k][1]} for k,v in res.items()},open(os.path.join(HERE,'solved.pkl'),'wb'))
    print('tiempo %.0fs'%(time.time()-t0))

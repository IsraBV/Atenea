import os
HERE = os.path.dirname(os.path.abspath(__file__))
import struct, json, numpy as np, pickle
from scipy.spatial import cKDTree
PATH=os.path.join(HERE,'..','model','Atenea_v2_4.vrm')
f=open(PATH,'rb').read(); jl=struct.unpack('<I',f[12:16])[0]; j=json.loads(f[20:20+jl]); bo=12+8+jl+8
nodes=j['nodes']; hb=j['extensions']['VRMC_vrm']['humanoid']['humanBones']
par={}
for i,n in enumerate(nodes):
    for c in n.get('children',[]): par[c]=i
def Rq(q):
    x,y,z,w=q; return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],[2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],[2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])
cache={}
def W(i):
    if i in cache: return cache[i]
    n=nodes[i]; M=np.eye(4); M[:3,:3]=Rq(n.get('rotation',[0,0,0,1]))*np.array(n.get('scale',[1,1,1])); M[:3,3]=n.get('translation',[0,0,0])
    if i in par: M=W(par[i])@M
    cache[i]=M; return M
pos=lambda b: W(hb[b]['node'])[:3,3].copy()
def acc(i):
    a=j['accessors'][i]; bv=j['bufferViews'][a['bufferView']]
    ct={5126:('f',4),5123:('H',2),5121:('B',1),5125:('I',4)}[a['componentType']]; n={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4}[a['type']]
    off=bo+bv.get('byteOffset',0)+a.get('byteOffset',0); st=bv.get('byteStride',ct[1]*n)
    return np.array([struct.unpack_from('<'+ct[0]*n,f,off+r*st) for r in range(a['count'])],dtype=float)
# descendientes de los hombros
def desc(i):
    out={i}; st=[i]
    while st:
        k=st.pop()
        for c in nodes[k].get('children',[]): out.add(c); st.append(c)
    return out
armset={'R':desc(hb['rightShoulder']['node']),'L':desc(hb['leftShoulder']['node'])}
joints=j['skins'][0]['joints']
obst=[];armv={'R':[],'L':[]};allface=[];faceskin=None
for mi,m in enumerate(j['meshes']):
    for p in m['primitives']:
        P=acc(p['attributes']['POSITION']); J=acc(p['attributes']['JOINTS_0']).astype(int); Wt=acc(p['attributes']['WEIGHTS_0'])
        dom=np.array([joints[J[r,np.argmax(Wt[r])]] for r in range(len(P))])
        mat=j['materials'][p['material']]['name']
        inR=np.array([d in armset['R'] for d in dom]); inL=np.array([d in armset['L'] for d in dom])
        keep=~(inR|inL)
        obst.append(P[keep]); armv['R'].append((P[inR],dom[inR])); armv['L'].append((P[inL],dom[inL]))
        if 'Face_00_SKIN' in mat: faceskin=P
obst=np.vstack(obst)
# landmarks
fs=faceskin; front=fs[fs[:,2]>0]
nose=fs[np.argmax(fs[:,2])]
mid=fs[np.abs(fs[:,0])<0.012]
chin=mid[np.argmin(mid[:,1])]
top=mid[np.argmax(mid[:,1])]
mouth_y=1.409
L={'nose':nose,'chin':chin,'top_face':top,'head':pos('head'),'neck':pos('neck'),'chest':pos('chest'),'upperChest':pos('upperChest'),'spine':pos('spine'),'hips':pos('hips'),
   'rShoulder':pos('rightUpperArm'),'rElbow0':pos('rightLowerArm'),'rWrist0':pos('rightHand'),'lShoulder':pos('leftUpperArm'),'rEye':pos('rightEye'),'lEye':pos('leftEye'),'rHip':pos('rightUpperLeg')}
# huesos de la mano derecha
fb={}
for f_ in ('Index','Middle','Ring','Little'):
    fb[f_]=[pos('right%s%s'%(f_,s)) for s in ('Proximal','Intermediate','Distal')]
# radios de brazo (percentil 90 de distancia al eje)
def radius(a,b,verts):
    ax=(b-a)/np.linalg.norm(b-a); v=verts-a; t=v@ax; ok=(t>0)&(t<np.linalg.norm(b-a)); perp=np.linalg.norm(v[ok]-np.outer(t[ok],ax),axis=1); return np.percentile(perp,90),ok.sum()
Rv=np.vstack([x[0] for x in armv['R']])
ru=radius(L['rShoulder'],L['rElbow0'],Rv); rf=radius(L['rElbow0'],L['rWrist0'],Rv)
tree=cKDTree(obst)
print('obstáculos:',len(obst),'| vértices del brazo derecho:',len(Rv))
print('radio brazo %.3f m (%d v) | antebrazo %.3f m (%d v)'%(ru[0],ru[1],rf[0],rf[1]))
for k,v in L.items(): print('  %-10s'%k,np.round(v,3))
print('  boca (y≈%.3f) | dedos mano der. (base→punta):'%mouth_y)
for k,v in fb.items(): print('  ',k,[np.round(x,3).tolist() for x in v])
# perfil del torso
print('\nPerfil del cuerpo (obstáculos con |x|<0.04): y -> z frontal, semiancho x')
for y in np.arange(0.95,1.46,0.05):
    s=obst[(np.abs(obst[:,1]-y)<0.02)]
    c=s[np.abs(s[:,0])<0.04]
    print('  y=%.2f  z_front=%.3f  z_back=%.3f  semiancho=%.3f'%(y,c[:,2].max(),c[:,2].min(),np.abs(s[:,0]).max()))
pickle.dump(dict(obst=obst,L=L,fb=fb,ru=ru[0],rf=rf[0],mouth_y=mouth_y),open(os.path.join(HERE,'body.pkl'),'wb'))

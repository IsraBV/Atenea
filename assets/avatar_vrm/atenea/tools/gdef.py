import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
import sys; sys.path.insert(0,HERE)
from ik import *
import pickle, json
SOL=pickle.load(open(os.path.join(HERE,'solved.pkl'),'rb'))
Q={k:np.array(v['q']) for k,v in SOL.items()}; C={k:tuple(v['curl']) for k,v in SOL.items()}
Q['saludo']=np.array([-0.6,0.55,1.0, 0,2.3,0, 1.2,0,0]); C['saludo']=(0.3,0.3,0.3,0.3)
IDLE_R=np.array([0,0.10,1.32, 0,0.52,0, 0,0,0.04]); IDLE_L=np.array([0,0.10,1.32, 0,0.405,0, 0,0,0.04])  # en marco "derecho equivalente"
Q['idle_r']=IDLE_R; Q['idle_l']=IDLE_L; C['idle_r']=C['idle_l']=(1,1,1,1)
SHZ_IDLE=0.05
def key(t,pose,shz=None,idle='r',curl=None):
    if pose=='idle': pose='idle_'+idle
    return dict(t=t,q=Q[pose].copy() if isinstance(pose,str) else np.array(pose),curl=tuple(curl or C[pose]),shz=SHZ_IDLE if shz is None else shz)
def seq(items,idle='r'):
    return [key(it[0],it[1],*(it[2:] and [it[2]]),idle=idle) if not isinstance(it[-1],dict) else key(it[0],it[1],idle=idle,**it[-1]) for it in items]
OFF=lambda *a:a
G={}
def g(name,dur,R=None,L=None,head=None,torso=None,shrug=None,osc=None,emo=None,gaze=None,desc='',triggers=''):
    G[name]=dict(dur=dur,R=R,L=L,head=head or [],torso=torso or [],shrug=shrug or [],osc=osc or [],emo=emo,gaze=gaze,desc=desc,triggers=triggers)
I='idle'
# --- saludos
g('saludo',3.4,R=seq([(0,I),(0.55,'saludo',{'shz':-0.10}),(2.85,'saludo',{'shz':-0.10}),(3.4,I)]),
  osc=[dict(ch='R.u0',amp=0.35,hz=2.2,ph=0,t0=0.5,t1=2.9,ramp=0.35),dict(ch='R.h2',amp=0.30,hz=2.2,ph=0.8,t0=0.5,t1=2.9,ramp=0.35)],
  head=[(0,0,0,0),(0.6,-0.03,0.04,-0.06),(2.8,-0.03,0.04,-0.06),(3.4,0,0,0)],emo=('smile_soft',0.8),desc='Saludo con la mano derecha',triggers='hola, buenas, hey, qué tal, bienvenido')
g('despedida',3.8,R=seq([(0,I),(0.6,'saludo',{'shz':-0.09}),(3.1,'saludo',{'shz':-0.09}),(3.8,I)]),
  osc=[dict(ch='R.u0',amp=0.28,hz=1.7,ph=0,t0=0.6,t1=3.2,ramp=0.4),dict(ch='R.h2',amp=0.35,hz=1.7,ph=0.8,t0=0.6,t1=3.2,ramp=0.4)],
  head=[(0,0,0,0),(0.7,0.02,0,-0.09),(3.0,0.02,0,-0.09),(3.8,0,0,0)],emo=('smile_soft',0.6),desc='Despedida con la mano, más lenta y con la cabeza ladeada',triggers='adiós, hasta luego, nos vemos, chao, cuídate')
# --- cabeza / torso
g('asentir',1.15,head=[(0,0,0,0),(0.22,0.20,0,0),(0.45,-0.02,0,0),(0.68,0.17,0,0),(1.0,0,0,0),(1.15,0,0,0)],torso=[(0,0,0,0),(0.3,0.015,0,0),(1.15,0,0,0)],desc='Asentir con la cabeza (dos veces)',triggers='sí, claro, por supuesto, exacto, de acuerdo')
g('negar',1.3,head=[(0,0,0,0),(0.2,0,0.24,0.03),(0.45,0,-0.24,-0.03),(0.68,0,0.20,0.025),(0.92,0,-0.17,-0.02),(1.2,0,0,0),(1.3,0,0,0)],desc='Negar con la cabeza',triggers='no, nunca, para nada, de ninguna manera')
g('curiosa',2.2,head=[(0,0,0,0),(0.5,-0.03,0.05,0.17),(1.7,-0.03,0.05,0.17),(2.2,0,0,0)],torso=[(0,0,0,0),(0.5,0,0,0.02),(1.7,0,0,0.02),(2.2,0,0,0)],emo=('doubt',0.5),desc='Cabeza ladeada, curiosidad',triggers='¿en serio?, ¿ah sí?, preguntas, curiosidad')
g('reverencia',2.6,torso=[(0,0,0,0),(0.8,0.38,0,0),(1.6,0.38,0,0),(2.5,0,0,0),(2.6,0,0,0)],head=[(0,0,0,0),(0.8,0.10,0,0),(1.6,0.10,0,0),(2.5,0,0,0),(2.6,0,0,0)],emo=('smile_soft',0.5),desc='Reverencia (agradecer, disculparse, presentarse)',triggers='gracias, perdón, disculpa, mucho gusto, encantada')
g('suspiro',3.0,torso=[(0,0,0,0),(0.9,-0.05,0,0),(1.7,0.07,0,0),(3.0,0,0,0)],head=[(0,0,0,0),(1.0,-0.04,0,0),(1.8,0.13,0,0),(3.0,0,0,0)],shrug=[(0,0),(0.9,0.05),(1.7,-0.03),(3.0,0)],emo=('sad',0.4),desc='Suspiro (cansancio, tristeza, resignación)',triggers='ay, uf, qué pena, lástima, cansada')
g('reir',2.6,torso=[(0,0,0,0),(0.3,-0.05,0,0),(2.1,-0.03,0,0),(2.6,0,0,0)],head=[(0,0,0,0),(0.3,-0.12,0,0.04),(2.1,-0.06,0,0.04),(2.6,0,0,0)],
  osc=[dict(ch='T.p',amp=0.022,hz=5.5,ph=0,t0=0.3,t1=2.2,ramp=0.3),dict(ch='S',amp=0.04,hz=5.5,ph=0.5,t0=0.3,t1=2.2,ramp=0.3),dict(ch='H.p',amp=0.03,hz=5.5,ph=1.0,t0=0.3,t1=2.2,ramp=0.3)],emo=('laugh',0.9),desc='Reír de buena gana (sacude hombros y torso)',triggers='jaja, jeje, qué risa, gracioso')
g('encoger',2.4,R=seq([(0,I),(0.5,'shrug',{'shz':-0.14}),(1.7,'shrug',{'shz':-0.14}),(2.4,I)]),L=seq([(0,I),(0.5,'shrug',{'shz':-0.14}),(1.7,'shrug',{'shz':-0.14}),(2.4,I)],idle='l'),
  head=[(0,0,0,0),(0.5,0.02,0,0.10),(1.7,0.02,0,0.10),(2.4,0,0,0)],shrug=[(0,0),(0.5,0.13),(1.7,0.13),(2.4,0)],emo=('doubt',0.6),desc='Encogerse de hombros con las palmas hacia arriba',triggers='no sé, quizá, tal vez, ni idea, qué más da')
# --- un brazo
g('pensar',4.2,R=seq([(0,I),(1.0,'chin'),(3.3,'chin'),(4.2,I)]),head=[(0,0,0,0),(1.0,0.05,-0.12,0.08),(3.3,0.05,-0.12,0.08),(4.2,0,0,0)],emo=('thinking',0.8),gaze=('away',3.0),desc='Mano en la barbilla, mirando a un lado',triggers='hmm, déjame pensar, veamos, a ver')
g('senalar_tu',2.2,R=seq([(0,I),(0.6,'point_you'),(1.6,'point_you'),(2.2,I)]),head=[(0,0,0,0),(0.6,0.04,0,0),(1.6,0.04,0,0),(2.2,0,0,0)],desc='Señalar al usuario con el índice',triggers='tú, usted, tú puedes, te lo digo a ti')
g('senalar_lado',2.6,R=seq([(0,I),(0.65,'point_side'),(1.9,'point_side'),(2.6,I)]),head=[(0,0,0,0),(0.65,0,-0.28,0),(1.9,0,-0.28,0),(2.6,0,0,0)],desc='Señalar hacia un lado',triggers='allá, ahí, mira eso, por allá, a la derecha')
g('enfasis',1.55,R=seq([(0,I),(0.45,'strike_up'),(0.70,'strike'),(1.0,'strike'),(1.55,I)]),head=[(0,0,0,0),(0.45,-0.03,0,0),(0.70,0.11,0,0),(1.05,0.02,0,0),(1.55,0,0,0)],torso=[(0,0,0,0),(0.70,0.04,0,0),(1.55,0,0,0)],desc='Golpe de mano para enfatizar una idea',triggers='importante, ojo, fíjate, muy importante, ¡atención!')
g('mano_pecho',3.4,R=seq([(0,I),(0.85,'chest'),(2.6,'chest'),(3.4,I)]),head=[(0,0,0,0),(0.85,0.05,0,0.08),(2.6,0.05,0,0.08),(3.4,0,0,0)],emo=('relaxed',0.6),desc='Mano en el pecho (sinceridad, gratitud, "yo")',triggers='de corazón, te lo agradezco, yo siento, sinceramente')
g('risita',2.2,R=seq([(0,I),(0.7,'giggle'),(1.7,'giggle'),(2.2,I)]),head=[(0,0,0,0),(0.7,0.05,0.0,0.10),(1.7,0.05,0,0.10),(2.2,0,0,0)],
  osc=[dict(ch='T.p',amp=0.012,hz=6.0,ph=0,t0=0.7,t1=1.8,ramp=0.25),dict(ch='S',amp=0.02,hz=6.0,ph=0.5,t0=0.7,t1=1.8,ramp=0.25)],emo=('shy',0.8),desc='Risita tímida tapándose la boca',triggers='ji ji, qué vergüenza, me da pena, ay qué lindo')
g('animo',2.3,R=seq([(0,I),(0.55,'fist_low'),(0.77,'fist_high'),(1.0,'fist_low'),(1.22,'fist_high'),(1.6,'fist_high'),(2.3,I)]),
  torso=[(0,0,0,0),(0.77,0.04,0,0),(1.0,0.0,0,0),(1.22,0.05,0,0),(2.3,0,0,0)],head=[(0,0,0,0),(0.77,0.08,0,0),(1.0,0,0,0),(1.22,0.09,0,0),(2.3,0,0,0)],emo=('excited',0.8),desc='Puño arriba para animar',triggers='tú puedes, ánimo, vamos, lo lograrás, ¡a por ello!')
g('facepalm',3.4,R=seq([(0,I),(0.85,'facepalm'),(2.5,'facepalm'),(3.4,I)]),head=[(0,0,0,0),(0.85,0.20,0,0.05),(2.5,0.20,0,0.05),(3.4,0,0,0)],torso=[(0,0,0,0),(0.85,0.07,0,0),(2.5,0.07,0,0),(3.4,0,0,0)],emo=('annoyed',0.6),desc='Mano en la frente (vergüenza ajena, "ay no")',triggers='ay no, qué desastre, lo olvidé, qué tonto')
g('shh',2.6,R=seq([(0,I),(0.7,'shh'),(1.9,'shh'),(2.6,I)]),head=[(0,0,0,0),(0.7,0.02,0,0.06),(1.9,0.02,0,0.06),(2.6,0,0,0)],emo=('smirk',0.7),desc='Dedo en los labios (secreto, silencio)',triggers='shh, es un secreto, silencio, entre nosotros')
g('asi_asi',2.6,R=seq([(0,I),(0.65,'sosoa'),(2.0,'sosoa'),(2.6,I)]),osc=[dict(ch='R.h0',amp=0.55,hz=1.6,ph=0,t0=0.6,t1=2.1,ramp=0.3)],head=[(0,0,0,0),(0.65,0.02,0,0.10),(2.0,0.02,0,0.10),(2.6,0,0,0)],emo=('doubt',0.6),desc='Mano que se balancea ("más o menos")',triggers='más o menos, así así, regular, depende')
# --- dos brazos
g('explicar',3.6,R=seq([(0,I),(0.7,'explain_a'),(1.55,'explain_b'),(2.4,'explain_a'),(3.6,I)]),L=seq([(0,I),(0.7,'explain_b'),(1.55,'explain_a'),(2.4,'explain_b'),(3.6,I)],idle='l'),
  head=[(0,0,0,0),(0.7,0.04,0.03,0),(1.55,0.04,-0.03,0),(2.4,0.04,0.02,0),(3.6,0,0,0)],torso=[(0,0,0,0),(0.7,0,0.03,0),(1.55,0,-0.03,0),(2.4,0,0.02,0),(3.6,0,0,0)],desc='Explicar con ambas manos abiertas',triggers='porque, es decir, o sea, déjame explicarte, imagina')
g('aplaudir',2.7,R=seq([(0,I),(0.5,'clap_open'),(0.68,'clap_closed'),(0.86,'clap_open'),(1.04,'clap_closed'),(1.22,'clap_open'),(1.40,'clap_closed'),(1.58,'clap_open'),(1.76,'clap_closed'),(2.0,'clap_closed'),(2.7,I)]),
  L=seq([(0,I),(0.5,'clap_open'),(0.68,'clap_closed'),(0.86,'clap_open'),(1.04,'clap_closed'),(1.22,'clap_open'),(1.40,'clap_closed'),(1.58,'clap_open'),(1.76,'clap_closed'),(2.0,'clap_closed'),(2.7,I)],idle='l'),
  head=[(0,0,0,0),(0.68,0.05,0,0),(1.04,0.04,0,0),(1.4,0.05,0,0),(1.76,0.04,0,0),(2.7,0,0,0)],emo=('happy',0.8),desc='Aplaudir (4 palmadas)',triggers='felicidades, bravo, qué bien, genial, lo lograste')
g('cadera',4.0,R=seq([(0,I),(0.9,'hip'),(3.1,'hip'),(4.0,I)]),L=seq([(0,I),(0.9,'hip'),(3.1,'hip'),(4.0,I)],idle='l'),head=[(0,0,0,0),(0.9,-0.07,0,0),(3.1,-0.07,0,0),(4.0,0,0,0)],emo=('proud',0.8),desc='Manos en la cadera (seguridad, orgullo)',triggers='yo puedo, tranquila, déjamelo a mí, soy la mejor')
g('sorpresa',2.6,R=seq([(0,I),(0.35,'surprise'),(1.9,'surprise'),(2.6,I)]),L=seq([(0,I),(0.35,'surprise'),(1.9,'surprise'),(2.6,I)],idle='l'),
  torso=[(0,0,0,0),(0.35,-0.07,0,0),(1.9,-0.05,0,0),(2.6,0,0,0)],head=[(0,0,0,0),(0.35,-0.09,0,0),(1.9,-0.06,0,0),(2.6,0,0,0)],shrug=[(0,0),(0.35,0.09),(1.9,0.05),(2.6,0)],emo=('surprised',0.9),desc='Sorpresa: manos arriba y un paso atrás',triggers='¡wow!, ¿en serio?, no puede ser, increíble')
g('bienvenida',3.2,R=seq([(0,I),(0.85,'welcome'),(2.4,'welcome'),(3.2,I)]),L=seq([(0,I),(0.85,'welcome'),(2.4,'welcome'),(3.2,I)],idle='l'),head=[(0,0,0,0),(0.85,-0.05,0,0),(2.4,-0.05,0,0),(3.2,0,0,0)],torso=[(0,0,0,0),(0.85,-0.03,0,0),(2.4,-0.03,0,0),(3.2,0,0,0)],emo=('happy',0.7),desc='Brazos abiertos (bienvenida, "mira esto")',triggers='bienvenido, pasa, adelante, mira lo que tengo')
if __name__=='__main__':
    print(len(G),'gestos')

// Vocabulario compartido: nombres canónicos, alias en español y coincidencia aproximada.
// Los modelos pequeños (Qwen 4B) se equivocan al escribir nombres: aquí se toleran alias,
// acentos, mayúsculas, guiones y errores de dedo (distancia de edición <= 2).
export const norm = (s) => String(s ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '')
  .toLowerCase().trim().replace(/[\s\-.]+/g, '_').replace(/[^a-z0-9_]/g, '');

export const GESTURE_ALIASES = {
  saludo: 'saludar saluda saludando hola wave hello hey',
  despedida: 'adios chao chau bye despedirse despide hasta_luego',
  asentir: 'asiente si afirmar afirma nod yes asentimiento',
  negar: 'niega no negativa nope negacion',
  curiosa: 'curiosidad ladear inclinar tilt pregunta intrigada',
  reverencia: 'inclinarse bow agradecer gracias disculpa perdon presentarse',
  suspiro: 'suspira suspirar sigh resignacion',
  reir: 'reirse se_rie rie risa laugh carcajada jaja riendo',
  encoger: 'encogerse se_encoge encoge hombros shrug no_se nose quiza encogimiento',
  pensar: 'piensa pensando pensativa think hmm reflexionar',
  senalar_tu: 'senalar senala apuntar tu usted point senalar_usuario',
  senalar_lado: 'lado alla ahi mirar_lado senalar_alla',
  enfasis: 'enfatizar enfatiza importante emphasis golpe',
  mano_pecho: 'pecho corazon sinceridad yo gratitud mano_corazon',
  risita: 'giggle rie_timida risa_timida risa_tonta',
  animo: 'animar fuerza puno fist vamos tu_puedes exito',
  facepalm: 'face_palm frente verguenza_ajena ay_no',
  shh: 'silencio secreto callar shush chiss',
  asi_asi: 'asi regular mas_o_menos depende asi_asi_mano',
  explicar: 'explica explicando explicacion manos_abiertas explain',
  aplaudir: 'aplaude aplaudiendo aplauso clap bravo felicitar',
  cadera: 'jarras brazos_en_jarra orgullo confianza akimbo manos_cadera',
  sorpresa: 'sorprenderse sorprendida wow asombro surprise',
  bienvenida: 'bienvenido abrir_brazos brazos_abiertos welcome adelante',
};
// Nombres internos (inglés) -> nombre en español para el prompt + alias
export const EMOTION_ES = {
  neutral: 'neutral', happy: 'alegre', laugh: 'risa', smile_soft: 'sonrisa', sad: 'triste', angry: 'enojada',
  annoyed: 'molesta', surprised: 'sorpresa', worried: 'preocupada', focused: 'concentrada', smirk: 'picara',
  doubt: 'duda', thinking: 'pensando', relaxed: 'relajada', shy: 'timida', excited: 'emocionada', proud: 'orgullosa',
  love: 'enamorada', scared: 'asustada', disgusted: 'asco', tired: 'cansada', confused: 'confundida',
  bored: 'aburrida', determined: 'decidida', wink: 'guino', listening: 'escuchando',
};
export const EMOTION_ALIASES = {
  happy: 'alegre feliz contenta contento alegria contenta_feliz',
  laugh: 'risa riendo carcajada jajaja divertida',
  smile_soft: 'sonrisa sonriendo amable carinosa sonrie',
  sad: 'triste tristeza melancolica deprimida llorando',
  angry: 'enojada enojado enojo furiosa ira rabia',
  annoyed: 'molesta molesto fastidiada irritada harta',
  surprised: 'sorpresa sorprendida asombrada asombro',
  worried: 'preocupada preocupacion nerviosa ansiosa inquieta',
  focused: 'concentrada enfocada seria atenta',
  smirk: 'picara sonrisa_ladeada traviesa coqueta burlona',
  doubt: 'duda dudosa esceptica incredula',
  thinking: 'pensando pensativa reflexiva',
  relaxed: 'relajada tranquila calma serena',
  shy: 'timida verguenza pena avergonzada sonrojada',
  excited: 'emocionada entusiasmada animada ilusionada euforica',
  proud: 'orgullosa segura confiada orgullo',
  love: 'enamorada amor carino ternura',
  scared: 'asustada miedo susto temerosa',
  disgusted: 'asco disgusto repugnancia',
  tired: 'cansada sueno agotada somnolienta',
  confused: 'confundida confusa perdida desconcertada',
  bored: 'aburrida aburrimiento',
  determined: 'decidida determinada firme',
  wink: 'guino guinar guinando',
  neutral: 'normal neutra',
  xd: 'ojos_xd risa_xd xd',
  heart_eyes: 'ojos_corazon corazones_ojos',
  star_eyes: 'ojos_estrella estrellas_ojos brillo_ojos',
  dizzy: 'mareada espiral ojos_espiral aturdida',
  blush: 'rubor sonrojada mejillas ruborizada',
  shy_pout: 'timida_molesta puchero_timido',
  tehepero: 'tehepero traviesa_lengua oops travesura',
  ninyari: 'ninyari picara_sly maliciosa astuta',
  wink_right: 'guino_der guino_derecho wink_r',
  wink_left: 'guino_izq guino_izquierdo wink_l',
  niko: 'niko sonrisa_cerrada apacible',
  nikkori: 'nikkori radiante feliz_cerrada',
  kiki: 'kiki encantada ilusionada',
  oooh: 'oooh asombrada impresionada wooow',
  jito: 'jito mirada_fija desinteresada sospecha',
  buchigire: 'buchigire furiosa colera iracunda',
  fuman: 'fuman inconforme descontenta grunona',
  smug_intense: 'malvada arrogante intensa sonrisa_malvada',
  akanbe: 'akanbe lengua burla sacando_lengua bleh',
  shock_blank: 'en_shock shock sorpresa_extrema impactada blanca',
  hazukashi: 'hazukashi avergonzada apenada penosa',
  iyaso: 'iyaso cringe asqueada incomoda',
  gloom: 'gloom sombria decaida oscura deprimida_sombra',
  deadpan_eh: 'indiferente seca inexpresiva eh',
};
export const EFFECT_ALIASES = {
  estrellas: 'estrellitas brillo brillos sparkles destellos',
  corazones: 'corazon amor hearts corazonsitos',
  notas: 'musica nota cantando tararear notes',
  sudor: 'gota gotas nervioso nerviosa sweat',
  vena: 'enojo ira furia anger',
  lagrimas: 'llorar llanto lagrima tears',
  pregunta: 'duda interrogacion question',
  exclamacion: 'alerta susto sorpresa_signo exclamation',
  zzz: 'sueno dormir dormida siesta',
  viento: 'brisa aire rafaga wind',
  salto: 'saltito brinco hop',
  temblor: 'tiembla escalofrio tremble',
};
export const STATE_ALIASES = { idle: 'reposo descanso idle', listening: 'escuchando escucha', thinking: 'pensando_estado procesando', speaking: 'hablando habla' };
export const GAZE_ALIASES = { camera: 'camara frente mirarme mirar_camara', away: 'lejos arriba lado desviar', wander: 'divagar vagar', down: 'abajo suelo bajar' };

export function lev(a, b) {
  const m = a.length, n = b.length; if (!m) return n; if (!n) return m;
  let prev = Array.from({ length: n + 1 }, (_, j) => j);
  for (let i = 1; i <= m; i++) {
    const cur = [i];
    for (let j = 1; j <= n; j++) cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    prev = cur;
  }
  return prev[n];
}
export function buildIndex(aliasTable, canonical) {
  const idx = new Map();
  for (const c of canonical) idx.set(norm(c), c);
  for (const [canon, list] of Object.entries(aliasTable)) if (canonical.includes(canon)) for (const a of list.split(/\s+/)) if (!idx.has(norm(a))) idx.set(norm(a), canon);
  return idx;
}
// Devuelve el nombre canónico o null. Exacto -> alias -> aproximado (<=2 ediciones, <=1 si es muy corto).
export function resolve(name, index) {
  const n = norm(name); if (!n) return null;
  if (index.has(n)) return index.get(n);
  const max = n.length <= 4 ? 1 : 2; let best = null, bd = 99;
  for (const k of index.keys()) { const d = lev(n, k); if (d < bd) { bd = d; best = k; } }
  return best !== null && bd <= max ? index.get(best) : null;
}

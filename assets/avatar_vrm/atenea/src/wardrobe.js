import * as THREE from 'three';

const MANIFEST_URL = '/overlay/vrm/wardrobe/wardrobe_manifest.json';
const STATE_URL = '/overlay/vrm/wardrobe/estado';
const STORAGE_KEY = 'atenea_wardrobe_state_v1';

const DEFAULT_EQUIPPED = {
  conjuntos: 'base_conjunto',
  arriba: 'base_top',
  pantalon: 'base_bottom',
  zapatos: 'base_shoes',
  accesorios: [],
};

// Mapea nombres de ranuras base de Atenea_def.vrm a sus nombres de material MToon
// Nota: N00_010_01_Onepiece_00_CLOTH (66 polys) es el cuello de tortuga negro superior -> pertenece a 'top'!
const BASE_MAT_MATCH = {
  top: ['002_01_tops_01_cloth', 'tops_01_cloth', '010_01_onepiece_00_cloth'],
  bottom: ['bottoms_01_cloth'],
  shoes: ['004_01_shoes_01_cloth', 'shoes_01_cloth'],
};

export class WardrobeManager {
  constructor({ scene, vrm, loader, showUi = true }) {
    this.scene = scene;
    this.vrm = vrm;
    this.loader = loader;
    this.showUi = !!showUi;

    this.manifest = null;
    this.itemsById = new Map();
    this.cache = new Map();       // itemId -> THREE.Group (template)
    this.mounted = new Map();     // itemId -> { root, item, parent }
    this.pets = [];               // { root, basePos, phase }

    this.equipped = { ...DEFAULT_EQUIPPED, accesorios: [] };
    this.activeTab = 'conjuntos';
    this.isOpen = false;
    this._stateSig = '';
    this._applying = false;
    this._t = 0;

    // Indexar huesos del VRM por nombre exacto y por nombre humanoid normalizado para re-bind instantáneo
    this.boneByName = new Map();
    this.vrm.scene.traverse((obj) => {
      if (obj.isBone || obj.type === 'Bone') {
        this.boneByName.set(obj.name, obj);
        this.boneByName.set(obj.name.toLowerCase(), obj);
      }
    });
    if (this.vrm.humanoid) {
      const stdBones = [
        'hips', 'spine', 'chest', 'upperChest', 'neck', 'head',
        'leftShoulder', 'leftUpperArm', 'leftLowerArm', 'leftHand',
        'rightShoulder', 'rightUpperArm', 'rightLowerArm', 'rightHand',
        'leftUpperLeg', 'leftLowerLeg', 'leftFoot', 'leftToes',
        'rightUpperLeg', 'rightLowerLeg', 'rightFoot', 'rightToes',
        'leftRingProximal', 'rightRingProximal', 'leftIndexProximal', 'rightIndexProximal',
      ];
      for (const bName of stdBones) {
        const raw = this.vrm.humanoid.getRawBoneNode(bName);
        if (raw) {
          this.boneByName.set(bName, raw);
          this.boneByName.set(bName.toLowerCase(), raw);
        }
      }
    }

    // Indexar mallas/materiales de ropa base en Atenea_def.vrm para ocultar solo la capa reemplazada
    this.baseSlotPrimitives = { top: [], bottom: [], shoes: [] };
    this.bodySkinMaterial = null;
    // VRoid Studio dejó 2 micro-triángulos flotantes de 1mm en las puntas del busto al borrar mallas transparentes;
    // los retraemos 2.5cm hacia adentro cuando se cambia de prenda superior (y se restauran con el top base).
    this._strayBustVerts = [];
    this.vrm.scene.traverse((obj) => {
      if (!obj.isMesh) return;
      const mats = Array.isArray(obj.material) ? obj.material : obj.material ? [obj.material] : [];
      mats.forEach((m, idx) => {
        const mn = String(m?.name || '').toLowerCase();
        if (mn.includes('body_00_skin')) {
          if (!this.bodySkinMaterial) this.bodySkinMaterial = m;
          const pos = obj.geometry?.attributes?.position;
          if (pos) {
            for (let vi = 0; vi < pos.count; vi++) {
              const vx = pos.getX(vi), vy = pos.getY(vi), vz = pos.getZ(vi);
              if (Math.abs(vx) <= 0.082 && vy >= 1.060 && vy <= 1.112 && Math.abs(vz) >= 0.128) {
                this._strayBustVerts.push({ pos, vi, ox: vx, oy: vy, oz: vz });
              }
            }
          }
        }
        for (const [slot, keys] of Object.entries(BASE_MAT_MATCH)) {
          if (keys.some((k) => mn.includes(k))) {
            this.baseSlotPrimitives[slot].push({ mesh: obj, mat: m, matIndex: idx, origVisible: m.visible !== false });
          }
        }
      });
    });

    this.rootEl = null;
    this.drawerEl = null;
    this.btnToggle = null;
  }

  async init() {
    if (this.showUi) this._createUi();
    try {
      const r = await fetch(`${MANIFEST_URL}?v=${Date.now()}`, { cache: 'no-store' });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      this.manifest = await r.json();
      for (const item of this.manifest.items || []) {
        this.itemsById.set(item.id, item);
      }
    } catch (err) {
      console.warn('[wardrobe] No se pudo cargar wardrobe_manifest.json:', err);
      return;
    }

    // Cargar estado guardado (servidor primero para sincronizar Esfera <-> Escritorio, luego localStorage)
    let loaded = null;
    try {
      const rs = await fetch(STATE_URL, { cache: 'no-store' });
      if (rs.ok) {
        const js = await rs.json();
        if (js && js.state && typeof js.state === 'object' && Object.keys(js.state).length) {
          loaded = js.state;
        }
      }
    } catch (_) {}
    if (!loaded) {
      try {
        const raw = localStorage.getItem(STORAGE_KEY);
        if (raw) loaded = JSON.parse(raw);
      } catch (_) {}
    }
    if (loaded) {
      this.equipped = {
        conjuntos: loaded.conjuntos || 'base_conjunto',
        arriba: loaded.arriba || 'base_top',
        pantalon: loaded.pantalon || 'base_bottom',
        zapatos: loaded.zapatos || 'base_shoes',
        accesorios: Array.isArray(loaded.accesorios) ? loaded.accesorios.slice() : [],
      };
    }

    if (this.showUi) this._renderDrawer();
    await this.applyEquipped(false);
  }

  /** Sincroniza cambios hechos desde Modo Esfera hacia el Overlay de Escritorio. */
  async syncFromServer(serverState) {
    if (!serverState || typeof serverState !== 'object' || !this.manifest) return;
    const sig = JSON.stringify(serverState);
    if (sig === this._stateSig) return;
    this._stateSig = sig;
    this.equipped = {
      conjuntos: serverState.conjuntos || 'base_conjunto',
      arriba: serverState.arriba || 'base_top',
      pantalon: serverState.pantalon || 'base_bottom',
      zapatos: serverState.zapatos || 'base_shoes',
      accesorios: Array.isArray(serverState.accesorios) ? serverState.accesorios.slice() : [],
    };
    if (this.showUi) this._renderDrawer();
    await this.applyEquipped(false);
  }

  _persistState() {
    const sig = JSON.stringify(this.equipped);
    this._stateSig = sig;
    try { localStorage.setItem(STORAGE_KEY, sig); } catch (_) {}
    fetch(STATE_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: sig,
    }).catch(() => {});
  }

  async selectItem(itemId) {
    const item = this.itemsById.get(itemId);
    if (!item) return;
    const cat = item.category;

    if (cat === 'accesorios') {
      const list = new Set(this.equipped.accesorios || []);
      if (list.has(itemId)) {
        list.delete(itemId);
      } else {
        // Si es del mismo sub-slot (ej. otros lentes de cara), reemplazar solo los lentes anteriores
        if (item.subcat === 'cara') {
          for (const prevId of [...list]) {
            if (this.itemsById.get(prevId)?.subcat === 'cara') list.delete(prevId);
          }
        }
        list.add(itemId);
      }
      this.equipped.accesorios = [...list];
    } else if (cat === 'conjuntos') {
      this.equipped.conjuntos = itemId;
      // Al elegir un conjunto completo, limpiar piezas sueltas de arriba/abajo para que luzca el conjunto íntegro
      this.equipped.arriba = itemId === 'base_conjunto' ? 'base_top' : null;
      this.equipped.pantalon = itemId === 'base_conjunto' ? 'base_bottom' : null;
      if (item.includesShoes) {
        this.equipped.zapatos = null;
      } else if (!this.equipped.zapatos) {
        this.equipped.zapatos = 'base_shoes';
      }
    } else if (cat === 'arriba') {
      this.equipped.arriba = itemId;
      // Si se pone una prenda superior suelta, salir de un conjunto completo personalizado (volver a base)
      if (this.equipped.conjuntos && this.equipped.conjuntos !== 'base_conjunto') {
        this.equipped.conjuntos = 'base_conjunto';
        if (!this.equipped.pantalon) this.equipped.pantalon = 'base_bottom';
      }
    } else if (cat === 'pantalon') {
      this.equipped.pantalon = itemId;
      if (this.equipped.conjuntos && this.equipped.conjuntos !== 'base_conjunto') {
        this.equipped.conjuntos = 'base_conjunto';
        if (!this.equipped.arriba) this.equipped.arriba = 'base_top';
      }
    } else if (cat === 'zapatos') {
      this.equipped.zapatos = itemId;
    }

    if (this.showUi) this._renderDrawer();
    await this.applyEquipped(true);
  }

  async resetToOriginal() {
    this.equipped = { ...DEFAULT_EQUIPPED, accesorios: [] };
    if (this.showUi) this._renderDrawer();
    await this.applyEquipped(true);
  }

  async applyEquipped(persist = true) {
    if (this._applying) return;
    this._applying = true;
    try {
      const desiredIds = new Set();
      if (this.equipped.conjuntos && this.equipped.conjuntos !== 'base_conjunto') desiredIds.add(this.equipped.conjuntos);
      if (this.equipped.arriba && this.equipped.arriba !== 'base_top') desiredIds.add(this.equipped.arriba);
      if (this.equipped.pantalon && this.equipped.pantalon !== 'base_bottom') desiredIds.add(this.equipped.pantalon);
      if (this.equipped.zapatos && this.equipped.zapatos !== 'base_shoes') desiredIds.add(this.equipped.zapatos);
      for (const accId of this.equipped.accesorios || []) desiredIds.add(accId);

      // 1) Desmontar prendas que ya no están seleccionadas
      for (const [id, entry] of [...this.mounted.entries()]) {
        if (!desiredIds.has(id)) {
          if (entry.root.parent) entry.root.parent.remove(entry.root);
          this.mounted.delete(id);
        }
      }
      this.pets = this.pets.filter((p) => desiredIds.has(p.id));

      // 2) Montar prendas nuevas
      const hiddenBaseSlots = new Set();
      for (const id of desiredIds) {
        const item = this.itemsById.get(id);
        if (!item) continue;
        for (const sl of item.hidesBase || []) hiddenBaseSlots.add(sl);
        if (!item.glb || this.mounted.has(id)) continue;
        await this._mountGlbItem(item);
      }

      // 3) Actualizar visibilidad de ropa base de Atenea_def.vrm (cero clipping entre ropa base y nueva)
      const hideTop = hiddenBaseSlots.has('top');
      if (this._strayBustVerts.length) {
        const touchedPos = new Set();
        for (const sv of this._strayBustVerts) {
          const nz = hideTop ? sv.oz - Math.sign(sv.oz) * 0.040 : sv.oz;
          sv.pos.setXYZ(sv.vi, sv.ox, sv.oy, nz);
          touchedPos.add(sv.pos);
        }
        for (const p of touchedPos) p.needsUpdate = true;
      }
      for (const [slot, entries] of Object.entries(this.baseSlotPrimitives)) {
        const hide = hiddenBaseSlots.has(slot);
        for (const e of entries) {
          e.mat.visible = !hide;
          // También ocultar el submesh completo si solo tiene ese material
          if (!Array.isArray(e.mesh.material)) {
            e.mesh.visible = !hide;
          }
        }
      }

      // 4) Capas de piel MToon anatómicas:
      //    - __torso_skin: cierra SIEMPRE el hueco del pecho/busto al ocultar el top original (evita pecho hueco/transparente)
      //    - __arms_skin: SOLO se activa si la prenda superior es sin mangas / manga corta (jamás asoma por mangas largas)
      let anyNoTorsoSkin = false;
      for (const id of desiredIds) {
        const it = this.itemsById.get(id);
        if (it && it.needsTorsoSkin === false) anyNoTorsoSkin = true;
      }
      const needTorsoSkin = hiddenBaseSlots.has('top') && !anyNoTorsoSkin && Boolean(this.manifest?.underlay?.torsoSkinGlb);
      if (needTorsoSkin) {
        if (!this.mounted.has('__torso_skin')) {
          await this._mountGlbItem({
            id: '__torso_skin',
            type: 'skinned',
            glb: this.manifest.underlay.torsoSkinGlb,
            hidesBase: [],
          });
        }
      } else if (this.mounted.has('__torso_skin')) {
        const te = this.mounted.get('__torso_skin');
        if (te?.root?.parent) te.root.parent.remove(te.root);
        this.mounted.delete('__torso_skin');
      }

      let anyNeedsArms = false;
      let anyInnerTank = false;
      for (const id of desiredIds) {
        const it = this.itemsById.get(id);
        if (it && it.needsArmsSkin) anyNeedsArms = true;
        if (it && it.innerTank) anyInnerTank = true;
      }
      const needInnerTank = hiddenBaseSlots.has('top') && anyInnerTank && Boolean(this.manifest?.underlay?.innerTankGlb);
      if (needInnerTank) {
        if (!this.mounted.has('__inner_tank')) {
          await this._mountGlbItem({
            id: '__inner_tank',
            type: 'skinned',
            glb: this.manifest.underlay.innerTankGlb,
            hidesBase: [],
          });
        }
      } else if (this.mounted.has('__inner_tank')) {
        const ke = this.mounted.get('__inner_tank');
        if (ke?.root?.parent) ke.root.parent.remove(ke.root);
        this.mounted.delete('__inner_tank');
      }

      const needArmsSkin = hiddenBaseSlots.has('top') && anyNeedsArms && Boolean(this.manifest?.underlay?.armsSkinGlb);
      if (needArmsSkin) {
        if (!this.mounted.has('__arms_skin')) {
          await this._mountGlbItem({
            id: '__arms_skin',
            type: 'skinned',
            glb: this.manifest.underlay.armsSkinGlb,
            hidesBase: [],
          });
        }
      } else if (this.mounted.has('__arms_skin')) {
        const ae = this.mounted.get('__arms_skin');
        if (ae?.root?.parent) ae.root.parent.remove(ae.root);
        this.mounted.delete('__arms_skin');
      }

      if (persist) this._persistState();
    } finally {
      this._applying = false;
    }
  }

  async _mountGlbItem(item) {
    let cached = this.cache.get(item.id);
    if (cached) {
      if (cached.type === 'pet') {
        this.vrm.scene.add(cached.root);
        this.mounted.set(item.id, { root: cached.root, item, parent: this.vrm.scene });
        this.pets.push({ id: item.id, root: cached.root, baseY: cached.baseY, phase: Math.random() * Math.PI * 2 });
      } else {
        cached.parent.add(cached.root);
        this.mounted.set(item.id, { root: cached.root, item, parent: cached.parent });
      }
      return;
    }

    let gltfScene = null;
    try {
      const gltf = await this.loader.loadAsync(`${item.glb}?v=${this.manifest?.version || 1}`);
      gltfScene = gltf.scene;
    } catch (err) {
      console.warn(`[wardrobe] Error cargando ${item.id}:`, err);
      return;
    }

    const root = gltfScene;
    root.visible = true;
    root.traverse((o) => {
      if (o.isMesh) {
        o.frustumCulled = false;
        if ((item.id === '__arms_skin' || item.id === '__torso_skin') && this.bodySkinMaterial) {
          o.material = this.bodySkinMaterial;
          return;
        }
        const mats = Array.isArray(o.material) ? o.material : o.material ? [o.material] : [];
        for (const m of mats) {
          if (!m) continue;
          if (m.side === THREE.FrontSide) m.side = THREE.DoubleSide;
        }
      }
    });

    if (item.type === 'pet') {
      const pos = item.offset || [0.42, 1.38, 0.08];
      const sc = item.scale ?? 1.0;
      root.position.set(pos[0], pos[1], pos[2]);
      root.scale.setScalar(sc);
      this.vrm.scene.add(root);
      this.cache.set(item.id, { type: 'pet', root, parent: this.vrm.scene, baseY: pos[1] });
      this.mounted.set(item.id, { root, item, parent: this.vrm.scene });
      this.pets.push({ id: item.id, root, baseY: pos[1], phase: Math.random() * Math.PI * 2 });
      return;
    }

    if (item.type === 'rigid') {
      const targetBone = this.boneByName.get(item.bone || 'head')
        || this.boneByName.get(String(item.bone || 'head').toLowerCase())
        || this.vrm.humanoid?.getRawBoneNode('head')
        || this.vrm.scene;
      const off = item.offset || [0, 0, 0];
      const rot = item.rot || [0, 0, 0];
      const sc = item.scale ?? 1.0;
      root.position.set(off[0], off[1], off[2]);
      root.rotation.set(rot[0], rot[1], rot[2]);
      root.scale.setScalar(sc);
      targetBone.add(root);
      this.cache.set(item.id, { type: 'rigid', root, parent: targetBone });
      this.mounted.set(item.id, { root, item, parent: targetBone });
      return;
    }

    // Skinned garment: re-enlazar cada SkinnedMesh al esqueleto vivo de Atenea_def.vrm
    this.vrm.scene.updateMatrixWorld(true);
    const vrmInv = new THREE.Matrix4().copy(this.vrm.scene.matrixWorld).invert();
    const skinnedMeshes = [];
    root.traverse((o) => {
      if (o.isSkinnedMesh && o.skeleton) skinnedMeshes.push(o);
    });

    if (skinnedMeshes.length) {
      const holder = new THREE.Group();
      holder.name = `Wardrobe_${item.id}`;
      for (const sm of skinnedMeshes) {
        const oldBones = sm.skeleton.bones;
        const oldInverses = sm.skeleton.boneInverses;
        const newBones = [];
        const newInverses = [];
        const fallbackBone = this.boneByName.get('hips') || this.boneByName.get('spine') || oldBones[0];

        for (let i = 0; i < oldBones.length; i++) {
          const ob = oldBones[i];
          const match = this.boneByName.get(ob.name) || this.boneByName.get(ob.name.toLowerCase()) || fallbackBone;
          newBones.push(match);
          if (oldInverses && oldInverses[i]) {
            newInverses.push(oldInverses[i].clone());
          } else {
            const inv = new THREE.Matrix4().copy(match.matrixWorld).premultiply(vrmInv).invert();
            newInverses.push(inv);
          }
        }
        sm.bind(new THREE.Skeleton(newBones, newInverses), new THREE.Matrix4());
        holder.add(sm);
      }
      this.vrm.scene.add(holder);
      this.cache.set(item.id, { type: 'skinned', root: holder, parent: this.vrm.scene });
      this.mounted.set(item.id, { root: holder, item, parent: this.vrm.scene });
    } else {
      // Fallback si el GLB no traía skinning: adjuntar a spine/hips
      const anchor = this.boneByName.get(item.bone || 'spine') || this.vrm.scene;
      anchor.add(root);
      this.cache.set(item.id, { type: 'rigid', root, parent: anchor });
      this.mounted.set(item.id, { root, item, parent: anchor });
    }
  }

  update(dt) {
    if (!this.pets.length) return;
    this._t += dt;
    for (const p of this.pets) {
      p.root.position.y = p.baseY + Math.sin(this._t * 2.1 + p.phase) * 0.055;
      p.root.rotation.y = Math.sin(this._t * 0.9 + p.phase) * 0.35;
    }
  }

  _createUi() {
    const style = document.createElement('style');
    style.textContent = `
      #wardrobe-toggle {
        position: fixed; top: 14px; left: 14px; z-index: 25;
        background: linear-gradient(135deg, rgba(139, 92, 246, 0.85), rgba(236, 72, 153, 0.72));
        color: #fff; border: 1px solid rgba(244, 114, 182, 0.65);
        border-radius: 999px; padding: 7px 14px; font-size: 12.5px; font-weight: 700;
        cursor: pointer; backdrop-filter: blur(10px);
        box-shadow: 0 6px 20px rgba(0, 0, 0, 0.42);
        transition: transform 0.15s ease, filter 0.15s ease;
        font-family: system-ui, -apple-system, sans-serif;
      }
      #wardrobe-toggle:hover { transform: translateY(-1px); filter: brightness(1.1); }
      #wardrobe-drawer {
        position: fixed; top: 54px; left: 14px; width: 320px; max-height: calc(100vh - 82px);
        display: flex; flex-direction: column; z-index: 26;
        background: rgba(14, 11, 26, 0.90); backdrop-filter: blur(14px);
        border: 1px solid rgba(167, 139, 250, 0.34); border-radius: 16px;
        box-shadow: 0 14px 38px rgba(0, 0, 0, 0.56);
        color: #ede9fe; font-family: system-ui, -apple-system, sans-serif;
        overflow: hidden;
      }
      #wardrobe-drawer[hidden] { display: none; }
      #wardrobe-drawer .w-head {
        display: flex; align-items: center; justify-content: space-between;
        padding: 10px 12px 8px; border-bottom: 1px solid rgba(167, 139, 250, 0.18);
      }
      #wardrobe-drawer .w-title { font-size: 13.5px; font-weight: 700; letter-spacing: 0.02em; }
      #wardrobe-drawer .w-head-btns { display: flex; gap: 6px; }
      #wardrobe-drawer .w-mini-btn {
        background: rgba(38, 30, 66, 0.85); color: #e9d5ff; border: 1px solid rgba(167, 139, 250, 0.25);
        border-radius: 8px; padding: 3px 8px; font-size: 11px; font-weight: 600; cursor: pointer;
      }
      #wardrobe-drawer .w-mini-btn:hover { background: rgba(139, 92, 246, 0.45); color: #fff; }
      #wardrobe-drawer .w-tabs {
        display: flex; flex-wrap: wrap; gap: 5px; padding: 8px 9px 7px; overflow: hidden;
        border-bottom: 1px solid rgba(167, 139, 250, 0.14);
      }
      #wardrobe-drawer .w-tab {
        flex: 0 0 auto; background: rgba(28, 22, 48, 0.78); color: #c4b5fd;
        border: 1px solid rgba(167, 139, 250, 0.18); border-radius: 999px;
        padding: 4px 9px; font-size: 11px; font-weight: 600; cursor: pointer; white-space: nowrap;
      }
      #wardrobe-drawer .w-tab.active {
        background: linear-gradient(135deg, rgba(139, 92, 246, 0.85), rgba(236, 72, 153, 0.72));
        border-color: rgba(244, 114, 182, 0.8); color: #fff;
      }
      #wardrobe-drawer .w-grid {
        padding: 10px; overflow-y: auto; display: grid; grid-template-columns: 1fr 1fr; gap: 7px;
      }
      #wardrobe-drawer .w-card {
        background: rgba(28, 22, 50, 0.82); color: #ede9fe;
        border: 1px solid rgba(167, 139, 250, 0.20); border-radius: 12px;
        padding: 9px 8px; text-align: left; cursor: pointer;
        display: flex; flex-direction: column; gap: 3px;
        transition: all 0.14s ease;
      }
      #wardrobe-drawer .w-card:hover {
        background: rgba(124, 92, 255, 0.28); border-color: rgba(192, 132, 252, 0.6);
        transform: translateY(-1px);
      }
      #wardrobe-drawer .w-card.active {
        background: linear-gradient(135deg, rgba(139, 92, 246, 0.45), rgba(236, 72, 153, 0.35));
        border-color: rgba(244, 114, 182, 0.9); box-shadow: 0 0 12px rgba(236, 72, 153, 0.28);
      }
      #wardrobe-drawer .w-card .ic { font-size: 18px; line-height: 1.1; }
      #wardrobe-drawer .w-card .nm { font-size: 11.5px; font-weight: 600; line-height: 1.25; }
      #wardrobe-drawer .w-card .sub { font-size: 10px; color: #a78bfa; text-transform: capitalize; }
      #wardrobe-drawer .w-empty {
        grid-column: 1 / -1; text-align: center; padding: 18px 8px;
        font-size: 11.5px; color: #9ca3af;
      }
    `;
    document.head.appendChild(style);

    this.btnToggle = document.createElement('button');
    this.btnToggle.id = 'wardrobe-toggle';
    this.btnToggle.textContent = '👗 Armario';
    this.btnToggle.onclick = () => {
      this.isOpen = !this.isOpen;
      if (this.drawerEl) this.drawerEl.hidden = !this.isOpen;
      if (this.isOpen) this._renderDrawer();
    };
    document.body.appendChild(this.btnToggle);

    this.drawerEl = document.createElement('div');
    this.drawerEl.id = 'wardrobe-drawer';
    this.drawerEl.hidden = true;
    document.body.appendChild(this.drawerEl);
  }

  _isItemActive(item) {
    if (item.category === 'accesorios') {
      return (this.equipped.accesorios || []).includes(item.id);
    }
    return this.equipped[item.category] === item.id;
  }

  _renderDrawer() {
    if (!this.drawerEl || !this.manifest) return;
    this.drawerEl.innerHTML = '';

    const head = document.createElement('div');
    head.className = 'w-head';
    head.innerHTML = `<span class="w-title">👗 Armario de Atenea</span>`;
    const hBtns = document.createElement('div');
    hBtns.className = 'w-head-btns';

    const btnReset = document.createElement('button');
    btnReset.className = 'w-mini-btn';
    btnReset.textContent = '🔄 Original';
    btnReset.onclick = () => this.resetToOriginal();
    hBtns.appendChild(btnReset);

    const btnClose = document.createElement('button');
    btnClose.className = 'w-mini-btn';
    btnClose.textContent = '✕';
    btnClose.onclick = () => { this.isOpen = false; this.drawerEl.hidden = true; };
    hBtns.appendChild(btnClose);
    head.appendChild(hBtns);
    this.drawerEl.appendChild(head);

    const tabs = document.createElement('div');
    tabs.className = 'w-tabs';
    for (const cat of this.manifest.categories || []) {
      const cnt = (this.manifest.items || []).filter((x) => x.category === cat.id).length;
      const tb = document.createElement('button');
      tb.className = `w-tab${this.activeTab === cat.id ? ' active' : ''}`;
      tb.textContent = `${cat.icon} ${cat.label} (${cnt})`;
      tb.onclick = () => { this.activeTab = cat.id; this._renderDrawer(); };
      tabs.appendChild(tb);
    }
    this.drawerEl.appendChild(tabs);

    const grid = document.createElement('div');
    grid.className = 'w-grid';
    const items = (this.manifest.items || []).filter((x) => x.category === this.activeTab);
    if (!items.length) {
      const empty = document.createElement('div');
      empty.className = 'w-empty';
      empty.textContent = 'Aún no hay prendas cargadas en esta categoría.';
      grid.appendChild(empty);
    } else {
      for (const item of items) {
        const card = document.createElement('button');
        card.className = `w-card${this._isItemActive(item) ? ' active' : ''}`;
        const sub = item.subcat ? `<span class="sub">${item.subcat}</span>` : '';
        card.innerHTML = `<span class="ic">${item.icon || '✨'}</span><span class="nm">${item.name}</span>${sub}`;
        card.onclick = () => this.selectItem(item.id);
        grid.appendChild(card);
      }
    }
    this.drawerEl.appendChild(grid);
  }
}

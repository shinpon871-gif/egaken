import * as THREE from 'three';

// スカート上端の帯(ウエスト付近)を描画しない処理。
// 立位でスカートの上端が上着の裾の下へ潜り込み、わずかに手前へはみ出して、上着から線状に見える。
// 上端の帯は上着で隠れる位置なので、その部分だけ描かない。

/** 隠す帯の高さ。スカートの座標系の単位(約 1cm) */
const HIDDEN_STRIP_HEIGHT = 3.5;
const STRIP_ATTRIBUTE = 'aTopStrip';

/** 入口: スカートのメッシュと材質に、上端の帯を隠す設定を加える(applyAnimatedSkirtMaterial から呼ぶ) */
export function hideSkirtTopStrip(mesh: THREE.Mesh, material: THREE.MeshStandardMaterial): void {
  addTopStripAttribute(mesh.geometry);
  material.onBeforeCompile = (shader) => discardTopStripInShader(shader);
  material.customProgramCacheKey = () => 'skirt-top-strip';
}

// 基準形状(モーフ適用前)で最も高い位置から一定の高さまでの頂点に 1 を付ける。
// スカート GLB の頂点座標は、上方向が -Z(Blender 由来。ウエストが最小の Z、裾が最大の Z)
function addTopStripAttribute(geometry: THREE.BufferGeometry): void {
  const position = geometry.getAttribute('position');
  let waistZ = Infinity;
  for (let i = 0; i < position.count; i += 1) waistZ = Math.min(waistZ, position.getZ(i));

  const flags = new Float32Array(position.count);
  for (let i = 0; i < position.count; i += 1) {
    flags[i] = position.getZ(i) < waistZ + HIDDEN_STRIP_HEIGHT ? 1 : 0;
  }
  geometry.setAttribute(STRIP_ATTRIBUTE, new THREE.BufferAttribute(flags, 1));
}

// addTopStripAttribute が付けた属性を頂点シェーダーから受け取り、フラグメントシェーダーで破棄する
function discardTopStripInShader(shader: { vertexShader: string; fragmentShader: string }): void {
  shader.vertexShader = shader.vertexShader
    .replace('#include <common>', `#include <common>\nattribute float ${STRIP_ATTRIBUTE};\nvarying float vTopStrip;`)
    .replace('#include <begin_vertex>', `#include <begin_vertex>\nvTopStrip = ${STRIP_ATTRIBUTE};`);
  shader.fragmentShader = shader.fragmentShader
    .replace('#include <common>', '#include <common>\nvarying float vTopStrip;')
    .replace('void main() {', 'void main() {\n  if (vTopStrip > 0.5) discard;');
}

// スカートGLBの法線を、面ごとの法線(フラットシェーディング)から、頂点ごとの滑らかな法線へ置き換える。
// GLBは三角形ごとに頂点を複製(4980頂点=1660面×3)しているため、元の法線が面法線になり、
// 粗いメッシュの面がそのまま見えて、スカートの中央がゴツゴツと盛り上がって見える。
//
// 処理: 基準形状で同じ位置にある頂点を1つの「溶接グループ」とみなし、
//       モーフの各姿勢(位置 = 基準 + 差分)ごとに、グループへ面法線(面積重み)を集めて正規化する。
//       法線の差分(モーフターゲットのNORMAL)は、新しい法線 − 新しい基準法線で書き戻す。
//
// 使い方(未圧縮GLBに対して実行し、そのあと optimize-skirt-glb.mjs で圧縮する):
//   node scripts/smooth-skirt-normals.mjs 入力.glb [出力.glb]
import fs from 'node:fs';

const [inputPath, outputPath = inputPath] = process.argv.slice(2);
if (!inputPath) {
  console.error('使い方: node scripts/smooth-skirt-normals.mjs 入力.glb [出力.glb]');
  process.exit(1);
}

const WELD_PRECISION = 1e3; // 基準位置を 0.001 単位に丸めて、同じ位置の頂点を溶接する

function main() {
  const file = fs.readFileSync(inputPath);
  const { json, binStart } = readGlbHeader(file);
  if ((json.extensionsUsed ?? []).includes('EXT_meshopt_compression')) {
    console.error('meshopt 圧縮済みです。圧縮前のGLBを指定してください。');
    process.exit(1);
  }

  const primitive = json.meshes[0].primitives[0];
  const reader = new AccessorReader(json, file, binStart);
  const basePositions = reader.read(primitive.attributes.POSITION);
  const indices = reader.read(primitive.indices);
  const weldGroupOfVertex = buildWeldGroups(basePositions);
  console.log(`頂点 ${basePositions.length / 3} → 溶接グループ ${new Set(weldGroupOfVertex).size}`);

  const baseNormals = smoothNormals(basePositions, indices, weldGroupOfVertex);
  reader.write(primitive.attributes.NORMAL, baseNormals);
  primitive.targets.forEach((target) => {
    const positions = addArrays(basePositions, reader.read(target.POSITION));
    const normals = smoothNormals(positions, indices, weldGroupOfVertex);
    reader.write(target.NORMAL, subtractArrays(normals, baseNormals));
  });

  fs.writeFileSync(outputPath, file);
  console.log(`書き出し: ${outputPath} (モーフターゲット ${primitive.targets.length})`);
}

// ---- 手順1: 同じ位置の頂点をまとめる ----
function buildWeldGroups(positions) {
  const groupByKey = new Map();
  const groupOfVertex = new Int32Array(positions.length / 3);
  for (let v = 0; v < groupOfVertex.length; v++) {
    const key = [0, 1, 2].map((axis) => Math.round(positions[v * 3 + axis] * WELD_PRECISION)).join(',');
    if (!groupByKey.has(key)) groupByKey.set(key, groupByKey.size);
    groupOfVertex[v] = groupByKey.get(key);
  }
  return groupOfVertex;
}

// ---- 手順2: 1つの姿勢の位置から、溶接グループごとの滑らかな法線を作る ----
function smoothNormals(positions, indices, groupOfVertex) {
  const groupCount = Math.max(...groupOfVertex) + 1;
  const sums = new Float64Array(groupCount * 3);
  for (let i = 0; i < indices.length; i += 3) {
    const [a, b, c] = [indices[i], indices[i + 1], indices[i + 2]];
    const areaWeightedNormal = crossOfEdges(positions, a, b, c); // 長さが面積の2倍
    for (const vertex of [a, b, c]) {
      const group = groupOfVertex[vertex] * 3;
      sums[group] += areaWeightedNormal[0];
      sums[group + 1] += areaWeightedNormal[1];
      sums[group + 2] += areaWeightedNormal[2];
    }
  }
  const normals = new Float32Array(positions.length);
  for (let v = 0; v < groupOfVertex.length; v++) {
    const group = groupOfVertex[v] * 3;
    const length = Math.hypot(sums[group], sums[group + 1], sums[group + 2]) || 1;
    for (let axis = 0; axis < 3; axis++) normals[v * 3 + axis] = sums[group + axis] / length;
  }
  return normals;
}

function crossOfEdges(p, a, b, c) {
  const e1 = [0, 1, 2].map((k) => p[b * 3 + k] - p[a * 3 + k]);
  const e2 = [0, 1, 2].map((k) => p[c * 3 + k] - p[a * 3 + k]);
  return [e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0]];
}

function addArrays(a, b) {
  return a.map((value, i) => value + b[i]);
}

function subtractArrays(a, b) {
  return a.map((value, i) => value - b[i]);
}

// ---- GLB の読み書き(accessor は float32 または index、密なデータのみ対応) ----
function readGlbHeader(buffer) {
  const jsonLength = buffer.readUInt32LE(12);
  const json = JSON.parse(buffer.subarray(20, 20 + jsonLength).toString());
  return { json, binStart: 20 + jsonLength + 8 };
}

class AccessorReader {
  constructor(gltf, buffer, binStart) {
    this.gltf = gltf;
    this.buffer = buffer;
    this.binStart = binStart;
  }

  locate(accessorIndex) {
    const accessor = this.gltf.accessors[accessorIndex];
    const components = accessor.type === 'VEC3' ? 3 : 1;
    return { accessor, components, length: accessor.count * components };
  }

  // bufferView の無い accessor は全て 0、sparse は指定された要素だけ上書きする(glTF仕様)
  read(accessorIndex) {
    const { accessor, components, length } = this.locate(accessorIndex);
    const values = accessor.bufferView == null ? new Float32Array(length) : this.readDense(accessor, accessor.bufferView, accessor.byteOffset ?? 0, length);
    if (accessor.sparse) this.applySparse(values, accessor.sparse, components);
    return values;
  }

  readDense(accessor, viewIndex, byteOffset, length) {
    const Type = { 5126: Float32Array, 5125: Uint32Array, 5123: Uint16Array, 5121: Uint8Array }[accessor.componentType];
    const start = this.buffer.byteOffset + this.binStart + (this.gltf.bufferViews[viewIndex].byteOffset ?? 0) + byteOffset;
    return new Type(this.buffer.buffer.slice(start, start + length * Type.BYTES_PER_ELEMENT));
  }

  applySparse(values, sparse, components) {
    const indices = this.readDense({ componentType: sparse.indices.componentType }, sparse.indices.bufferView, sparse.indices.byteOffset ?? 0, sparse.count);
    const changed = this.readDense({ componentType: 5126 }, sparse.values.bufferView, sparse.values.byteOffset ?? 0, sparse.count * components);
    for (let k = 0; k < sparse.count; k++) {
      for (let c = 0; c < components; c++) values[indices[k] * components + c] = changed[k * components + c];
    }
  }

  write(accessorIndex, values) {
    const { accessor } = this.locate(accessorIndex);
    if (accessor.componentType !== 5126 || accessor.sparse || accessor.bufferView == null) throw new Error('密な float32 のみ書き込み可能');
    const offset = this.binStart + (this.gltf.bufferViews[accessor.bufferView].byteOffset ?? 0) + (accessor.byteOffset ?? 0);
    Buffer.from(values.buffer, values.byteOffset, values.byteLength).copy(this.buffer, offset);
  }
}

main();

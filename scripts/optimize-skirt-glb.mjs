// スカートGLBのモーフターゲット(位置・法線のfloat32)を meshopt(EXPONENTIALフィルタ)で圧縮する。
// ブラウザで読み込む転送量を減らすための後処理。three / drei の useGLTF が標準で展開する(読み込み後は float32 に戻る)。
//
// 使い方:
//   node scripts/optimize-skirt-glb.mjs [入力.glb] [出力.glb] [bits]
//   既定: public/models/skirt_mesh_sitting_animation.glb を上書き、bits=16
//
// 注: three-stdlib の旧デコーダーが読める vertex codec version 0 でエンコードする。
// スカートGLBを再生成したら、このスクリプトを通してからコミットする(未圧縮GLBは約57MB)。
import fs from 'node:fs';
import { MeshoptEncoder } from 'meshoptimizer';

const DEFAULT_GLB = 'public/models/skirt_mesh_sitting_animation.glb';
const [inputPath = DEFAULT_GLB, outputPath = inputPath, bitsArg = '16'] = process.argv.slice(2);
const EXP_BITS = Number(bitsArg);

await MeshoptEncoder.ready;
const { json, bin } = readGlb(fs.readFileSync(inputPath));
if ((json.extensionsUsed ?? []).includes('EXT_meshopt_compression')) {
  console.error('すでに meshopt 圧縮済みです。再生成した未圧縮GLBを指定してください。');
  process.exit(1);
}

const morphViewIndices = collectMorphTargetBufferViews(json);
const optimized = rebuildBinary(json, bin, morphViewIndices);
fs.writeFileSync(outputPath, writeGlb(json, optimized));
console.log(`${inputPath}: ${(fs.statSync(inputPath).size / 1e6).toFixed(1)}MB → ${outputPath}: ${(fs.statSync(outputPath).size / 1e6).toFixed(1)}MB (bits=${EXP_BITS}, morph bufferViews=${morphViewIndices.size})`);

// ---- 手順1: 圧縮対象(モーフターゲットのaccessorが使うbufferView)を集める ----
function collectMorphTargetBufferViews(gltf) {
  const views = new Set();
  for (const mesh of gltf.meshes) {
    for (const primitive of mesh.primitives) {
      for (const target of primitive.targets ?? []) {
        for (const accessorIndex of Object.values(target)) {
          const accessor = gltf.accessors[accessorIndex];
          if (accessor.bufferView === undefined || accessor.sparse) continue;
          if (accessor.componentType !== 5126 || accessor.type !== 'VEC3') continue;
          views.add(accessor.bufferView);
        }
      }
    }
  }
  return views;
}

// ---- 手順2: 対象bufferViewを圧縮し、それ以外はそのままバイナリを組み直す ----
function rebuildBinary(gltf, source, compressTargets) {
  const chunks = [];
  let offset = 0;
  const append = (bytes) => {
    const padded = Buffer.alloc(Math.ceil(bytes.byteLength / 4) * 4);
    Buffer.from(bytes.buffer, bytes.byteOffset, bytes.byteLength).copy(padded);
    chunks.push(padded);
    const start = offset;
    offset += padded.byteLength;
    return start;
  };

  const fallbackBufferIndex = gltf.buffers.length;
  gltf.buffers.push({ byteLength: 0, extensions: { EXT_meshopt_compression: { fallback: true } } });
  let fallbackLength = 0;

  gltf.bufferViews.forEach((view, index) => {
    const raw = source.subarray(view.byteOffset ?? 0, (view.byteOffset ?? 0) + view.byteLength);
    if (!compressTargets.has(index)) {
      view.byteOffset = append(raw);
      return;
    }
    const stride = view.byteStride ?? 12;
    const count = view.byteLength / stride;
    const floats = new Float32Array(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength));
    const filtered = MeshoptEncoder.encodeFilterExp(floats, count, stride, EXP_BITS, 'Separate');
    const compressed = MeshoptEncoder.encodeGltfBuffer(filtered, count, stride, 'ATTRIBUTES', 0);
    const compressedOffset = append(compressed);
    view.extensions = {
      EXT_meshopt_compression: {
        buffer: 0,
        byteOffset: compressedOffset,
        byteLength: compressed.byteLength,
        byteStride: stride,
        mode: 'ATTRIBUTES',
        filter: 'EXPONENTIAL',
        count,
      },
    };
    view.buffer = fallbackBufferIndex;
    view.byteOffset = fallbackLength;
    fallbackLength += view.byteLength;
  });

  gltf.buffers[0].byteLength = offset;
  gltf.buffers[fallbackBufferIndex].byteLength = fallbackLength;
  gltf.extensionsUsed = [...(gltf.extensionsUsed ?? []), 'EXT_meshopt_compression'];
  gltf.extensionsRequired = [...(gltf.extensionsRequired ?? []), 'EXT_meshopt_compression'];
  return Buffer.concat(chunks);
}

// ---- GLBの読み書き ----
function readGlb(buffer) {
  const jsonLength = buffer.readUInt32LE(12);
  const json = JSON.parse(buffer.subarray(20, 20 + jsonLength).toString('utf8'));
  const binStart = 20 + jsonLength;
  const binLength = buffer.readUInt32LE(binStart);
  return { json, bin: buffer.subarray(binStart + 8, binStart + 8 + binLength) };
}

function writeGlb(gltf, binary) {
  const jsonText = JSON.stringify(gltf);
  const jsonBytes = Buffer.from(jsonText + ' '.repeat((4 - (Buffer.byteLength(jsonText) % 4)) % 4));
  const total = 12 + 8 + jsonBytes.byteLength + 8 + binary.byteLength;
  const header = Buffer.alloc(12);
  header.write('glTF', 0);
  header.writeUInt32LE(2, 4);
  header.writeUInt32LE(total, 8);
  const chunkHeader = (length, type) => {
    const h = Buffer.alloc(8);
    h.writeUInt32LE(length, 0);
    h.write(type, 4, 'latin1');
    return h;
  };
  return Buffer.concat([
    header,
    chunkHeader(jsonBytes.byteLength, 'JSON'), jsonBytes,
    chunkHeader(binary.byteLength, 'BIN\0'), binary,
  ]);
}

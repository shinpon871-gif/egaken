# スカート 股間めくれ対策・Length 範囲変更 作業レポート

作成日: 2026-11-25 / 対象ブランチ: feature/cloth-simulation_pop_develop

## 1. 依頼内容
1. 座位へ移行する際、スカートの股間・太腿上の布が不自然に浮き上がる(めくれ上がる)のを抑制する。
2. Length を +75% まで伸ばすと座位で膝の布が破綻するため、+75% は断念する。代わりに現状の約70%(= +50%)をスライダー100%(MAX)とし、長さを細かく調整できるようにする。

## 2. 結果の要約

| 項目 | 結果 |
|---|---|
| Length の範囲と細分化 | 実装済み。スライダー100% = +50%。base → +25% → +50% の間を連続補間(刻み0.01) |
| 座る途中の太腿上の浮き | 改善(側面の「棚状の張り出し」が太腿に沿って寝る)。食い込み(身体の透け)なし |
| 座る途中(進行度50〜60%)の股間の見え | **残存**。前面中央の裾が股間の高さに留まり、完全には覆えていない |
| Length スライダー(アプリ上) | 承認済みで有効(後述)。アプリ上の表示は未確認 |

画像での確認はオフラインのレンダリング(Blender Workbench)で行った。アプリ(ブラウザ)上の表示は未確認。

## 3. 実施内容

### 3.1 Length の範囲変更(`components/ClothSimulator.tsx`、コミット 4ff1901)
- `MAX_LENGTH_EXTENSION_RATIO = 0.5` を追加し、延長率が0.5を超える候補(+75%)を使用対象から外した。
- スライダーを連続値(刻み0.01)にし、`Style_*_*` モーフ(Basisからの完全形状)を、隣り合う2プリセットの重み和1で線形補間する。
- 表示を 0〜100% にした。
- GLB には +75% のデータが残っていたが、今回の再生成で +25% / +50% のみになった。

### 3.2 股間・太腿の補正(`scripts/create_skirt_body_context.py`)
- 当初、既存ドレープ補正(`DRAPE_*`)の値を変更したが、画像で効果が確認できなかったため元の値へ戻した。
- 新規に「太腿上面への引き下げ補正」を追加した。
  - 対象: 前面(Z>0)で、スカート高さが裾から50%までの頂点(裾を含み、腰側は含まない)。
  - 方法: 各頂点から真下へレイを飛ばし、上向きの面(法線Y≥0.3)に当たれば、その面+教師クリアランス+余白まで引き下げる。
  - 強さ: 進行度20%から立ち上がり、約60%で最大(Smoothstep)。
- 試行錯誤の経緯:
  1. 対象を「太腿領域(高さ12〜78%)」にした初回案は、腰側の頂点まで引き下げて身体が透け、肌色の斑点(食い込み)が出たため不採用。
  2. 対象を「裾〜高さ50%」に変更し、引き下げ後の高さを各頂点のクリアランス基準にしたところ、食い込みが消えて太腿に沿うようになった(現行)。

### 3.3 GLB 生成の Blender 5.3 対応(`scripts/skirt_animation_dnn_morph_fixed.py`)
- Blender 5系で `Action.fcurves` が廃止されたため、`layers → strips → channelbags → fcurves` をたどる分岐を追加した(旧版では従来どおり)。

## 4. 実行環境と手順
- Blender 5.3(winget)と torch 2.6.0+cu124(pip)を導入した。
- Windows では環境変数 `PYTHONUTF8=1` を付けないと、Blender 出力のデコード(cp932)で失敗する。
- `SKIRT_LENGTH_RATIOS="0.25,0.5"` を指定した。+75% は幾何検証(Body面符号距離の不足: frame=98, vertex=848)で停止するため、生成対象から外した。
- 実行: `PATH` に Blender を追加し、`python scripts/run_skirt_pipeline.py --steps context` → `--steps train,glb`。
- 所要時間の目安: context 約40分、学習 約30秒、GLB 約30秒。

## 5. 現在の状態と注意点
1. **Length は承認済みで、スライダーは有効。** 承認日は2026-11-25。レビュアーは Yanai-SHIN。`public/models/skirt_length_release.json` は `approved`、候補は `length_025` / `length_050`。GLB には `Style_base` / `Style_length_025` / `Style_length_050` のモーフが入っている(約57.7MB)。
2. 承認に使った画像は、コミット 62980ad の context で描画し直したもの。補正追加前に描画した画像(16:02)は、承認の対象にしていない。承認は context の SHA-256 に結び付いているため、context を再生成すると無効になる。
3. context を再生成した場合の再承認手順(`docs/SKIRT_LENGTH_RELEASE_GATE.md`):
   1. `SKIRT_LENGTH_RATIOS="0.25,0.5" python scripts/run_skirt_pipeline.py --steps context,render`
   2. 画像を目視し、`docs/skirt_length_qa/rendered` を `approved_reference` へ複製
   3. `SKIRT_LENGTH_REVIEWER="名前" python scripts/approve_skirt_length_release.py`
   4. `python scripts/run_skirt_pipeline.py --steps train,glb`
4. `SKIRT_LENGTH_RATIOS` の既定値は `0.25,0.5,0.75` のままなので、再生成時は `0.25,0.5` を指定すること(指定しないと +75% の検証で停止する)。
5. 生成の途中成果物(学習チェックポイント、`.npz`、`.blend` など)は、生成のたびに `public/models/` に作られる。コミットしないこと(削除してよい)。

## 6. 残課題
- 座る途中(進行度50〜60%)の、前面中央の裾が股間の高さに留まる問題。次案は「前面中央の布を左右の太腿の間へ垂らす補正」。
- 承認後のアプリ上での目視確認(スライダー操作と、座位アニメーションの実機確認)。
- アプリ(ブラウザ)での座位アニメーションの実機確認。

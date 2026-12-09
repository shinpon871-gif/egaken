# スカート衣装制御（立ち→座り）・Length・公開ゲート まとめ

## 1. 目的と要件

Webブラウザ上の3Dキャラクター（React Three Fiber / Three.js）で、立ち→座る→立ち上がる動作に追従する、破綻しないスカートを実現する。

1. **立位:** 裾が自然に落ち、太腿のはみ出しや降ろした手のめり込みがない。
2. **座る動作:** 肉体が布から突き出ず、お尻〜太腿裏の布が肉体と座面の隙間へ自然に滑り込む。
3. **立ち上がる動作:** 突き抜けを1フレームも起こさず、立位へ復元する。

## 2. 方針: 物理シミュレーションからデータ駆動へ

`@react-three/cannon` 等の剛体物理（頂点を球コライダーにして距離制約で繋ぐ方式）は、次の理由で要件を満たせなかった。

- **挟み込みのバースト:** 座面と肉体の間（距離ほぼゼロ）に布が挟まると、反発力で布が四散・すり抜ける。
- **コライダー近似と自己衝突の欠如:** 粗いコライダーでは関節や筋肉の形に沿えない。自己衝突と厚みを解けず、座るとめくれて立っても戻らない（カボチャパンツ化）。
- **自然さと暴走のトレードオフ:** 拘束を緩めるとゴム状に伸び、強めると手が弾かれ形状が硬直する。

そこで、ランタイムの物理計算をやめ、**オフラインで衝突回避済みの教師形状を幾何処理で作り、Shape Key としてGLBへ焼く**構成にした。DNNは身体変位への追従と残差形状を担う。

```text
[StandToSit_model.fbx]
  → scripts/create_skirt_body_context.py   幾何教師・身体特徴量 (skirt_body_context_for_dnn.pkl)
  → scripts/train_skirt_sitting_dnn.py     スキップ接続の残差DNN学習
  → scripts/skirt_animation_dnn_morph_fixed.py   Shape Key化 (Basis, Pose_001〜) → skirt_mesh_sitting_animation.glb
  → components/ClothSimulator.tsx          ボーン姿勢とモーフを同期再生
```

`scripts/run_skirt_pipeline.py --steps context,render,train,glb` で一括実行できる。補助: `inspect_glb_morph_animation.py`（GLBのモーフ診断）、`predict_skirt_deformation.py`（単一姿勢の推論確認）。

## 3. 幾何教師データの生成（create_skirt_body_context.py）

### 3.1 姿勢の同期
FBXをフレーム単位で評価し、`Body/SKIN` と `Body/Bottoms` を同じフレーム・同じローカル座標系から読む。脚閉じ補正（ランタイム脚閉じ。26方向の試験軸から最適内転軸を決める `evaluate_thigh_adduction_axis` と、太腿同士の交差を防ぐ下限ガード）の前後でスカートを別の姿勢系列にしない。補正前の太腿姿勢を保存し、補正後に `Body/Bottoms` を読んで元へ戻す。

### 3.2 身体表面との距離
BodyのSKIN頂点からKDTreeを作り、近傍三角形の最近接点と、特徴角度で重み付けした法線（`unit_normal`）を求める。身体面の外側を正とする符号付き面距離で補正するため、太腿内側や股間の浅い凹部にも沿える。収束が遅い凹部は不足量の比率から外挿して加速し、最大反復で収束しない頂点はフレーム・頂点番号付きでエラーにする。

### 3.3 補正の順序（固定）
```text
スキニング姿勢の取得
 → 領域分類（腰帯 / 前面太腿 / その他）
 → 非太腿領域の局所クリアランス補正
 → 座位後半の下向きドレープ補正（進行度40%〜、Smoothstep）
 → 太腿上面への引き下げ補正（進行度20%〜、真下レイ）
 → 前面中央の垂らし補正（§6）
 → 変位場の平滑化（自身80% / 隣接平均20%）
 → 非太腿領域の再クリアランス補正
 → 太腿領域の符号付き面距離補正
 → フレーム全体の幾何検証
```
下向き補正を最後に回すと身体内部へ入り、面距離補正だけでは上方への浮きが残り、絶対座標で平滑化すると股間が身体へ引き戻された。方向の異なる補正は役割ごとに分け、順序を固定する。

### 3.4 保存と検証
立位〜着席の全フレームを `skirt_geometric_teacher_vertices` に保存する（始点と終点だけの補間は中間姿勢でめくれるため使わない）。全フレームを再読込し、NaN/Inf、三角形面積、エッジ長比率、隣接頂点の変位差、Bodyとの距離、太腿領域の符号付き距離を、生成時と同じ最近接三角形・法線・符号判定で検証する。失敗時はPKLもGLBも生成しない。

## 4. DNN学習とGLB生成

- **特徴量:** 近傍8点の身体頂点の逆距離二乗重み付き平均（IDW）で作る頂点別の身体変位 `skirt_vertex_body_motion`。全体平均では剛体的に動き、最近傍1点ではギザギザになるため。入力は `[pose, point, body_motion]`（9次元、または12次元）。
- **モデル:** `SkirtDeformationDNN`。入力末尾の身体変位に直接追従するスキップ接続に、残差を足す。
- **損失:** `0.8·SmoothL1 + 0.2·MSE + 0.05·Edge`（エッジ長拘束で引き裂き・過密化を抑える）。
- **GLB:** 幾何教師が存在すればその全フレーム軌道をそのままShape Keyへ焼く（推論誤差に依存しない）。教師フレーム数と出力フレーム数が異なれば停止する。異常変位の検知と太腿面離隔の最終検証も行う。
- **GPU:** 学習は `torch.cuda.is_available()` ならCUDAを使う。`SKIRT_DEVICE=cuda` を指定するとGPU必須（使えなければ停止）、`SKIRT_DEVICE=cpu` でCPU固定。学習自体は約30秒で、所要時間の大半は context（Blender内のPythonループ、CPU）。

## 5. Length（スカート丈）

Length は裾からの延長率。物理ベイクではなく、base と同じ**幾何教師データ**で作る（旧Blender Clothベイクは座り始めで発散したため廃止）。

### 5.1 生成の仕組み
- スカートメッシュを「Bottoms + 裾帯8段」の上位集合にする。baseでは帯を裾へ折りたたみ（0.2mm厚）、各候補は帯を展開して表す。頂点数・面が同じなので、GLBのモーフ（`Style_length_XXX_NNN`）としてそのまま入る。
- 帯の各段は、裾の延長方向から重力方向へ少しずつ向きを変えながら伸ばし、段ごとにBodyの外側へ射影する（太腿の上では沿い、膝の先では垂れる）。
- 全フレーム・全頂点を符号付き面距離で検証し、帯の面の10点（重心・辺の中点・面内）がBodyを横切らないことも確認する（手に最も近い点はランタイムが腕を開いて回避するため対象外）。1つでも不足すれば生成を止める。

### 5.2 範囲
- 候補は **+25% / +50%**。+75% は座位で膝の布が破綻し、幾何検証（Body面符号距離の不足）で停止するため断念した。+100% は膝を閉じた座位で両膝の間に垂れる布を挟むため解がない。
- UI（`components/ClothSimulator.tsx`）は `MAX_LENGTH_EXTENSION_RATIO = 0.5` を上限とし、スライダー100% = +50%。刻み0.01で、隣り合う2プリセットの `Style_*_*` モーフを重み和1で線形補間する（base → +25% → +50%）。
- `SKIRT_LENGTH_RATIOS` の既定は `0.25,0.5,0.75` のままなので、**再生成時は `0.25,0.5`（試行時は `0.5` のみ）を指定する**。

## 6. 股間・太腿のめくれ対策

### 6.1 実施済み
- **座位後半の太腿上のめくれ（§3.3のドレープ補正）:** 進行度40%以降、前面太腿領域の過剰な隙間を、安全距離を下限に下へ戻す。
- **太腿上面への引き下げ補正（コミット 62980ad）:** 対象は前面（Z>0）で、スカート高さが裾から50%までの頂点。真下へレイを飛ばし、上向きの面（法線Y≥0.3）に当たれば、その面＋教師クリアランス＋余白まで引き下げる。進行度20%から立ち上がり、約60%で最大（Smoothstep）。結果、側面の棚状の張り出しが太腿に沿って寝て、食い込みもない。
  - 太腿領域（高さ12〜78%）を対象にした初回案は、腰側まで引き下げて身体が透け、肌色の斑点（食い込み）が出たため不採用。既存ドレープ（`DRAPE_*`）の値変更は効果が確認できず元へ戻した。

### 6.2 前面中央の垂らし補正（実装済み・効果確認中）
座る途中（進行度50〜60%）に、前面中央の裾が股間の高さに留まり、完全には覆えていなかった。原因は、頂点の真下が左右の太腿の隙間であるため、上の真下レイが何にも当たらない（または太腿内側面に当たる）ことで引き下げの対象外になること。

- `lower_front_center_cloth_between_thighs()`（`create_skirt_body_context.py`）を、引き下げ補正の直後に呼ぶ。
- 対象は前面中央（|X|がスカート半幅の35%以内）の裾側の頂点で、真下に上向き面が無いもの。左右（半幅の30%の横オフセット）の太腿上面の高さを求め、低い方からスカート高さの10%さらに下を目標に、進行度と中央からの距離で重み付けして下げる。
- 調整値: `CENTER_DRAPE_BAND_RATIO` / `CENTER_DRAPE_PROBE_RATIO` / `CENTER_DRAPE_HANG_RATIO` / `CENTER_DRAPE_MAX_HEIGHT_RATIO`。`SKIRT_CENTER_DRAPE=0` で無効化して比較できる。
- 垂らす量が大きいとエッジ長比率の検証値を超える可能性があるため、画像と検証値を見て調整する。

## 7. Length 公開ゲートと手順

承認された場合のみ、GLBにLength候補が入り、UIのスライダーが有効になる。承認は context PKL の SHA-256 に結び付いており、**context を再生成すると無効になる**。

### 7.1 数値ゲート
- 頂点: 全フレーム・全頂点で、Body面からの符号付き距離がクリアランス以上。
- 面: 帯の面上の10点がBody外側（距離 ≥ 0）。
- 縮退面なし（面積しきい値）。折りたたんだ段も微小な厚みを保つ。

### 7.2 手順
```bash
# 1. 教師データと数値QA(public/models/skirt_length_release_manifest.json)、6視点画像を生成
SKIRT_LENGTH_RATIOS="0.25,0.5" python scripts/run_skirt_pipeline.py --steps context,render
# 2. docs/skirt_length_qa/rendered を人が目視し、問題なければ基準画像として複製
rm -rf docs/skirt_length_qa/approved_reference && cp -r docs/skirt_length_qa/rendered docs/skirt_length_qa/approved_reference
# 3. 承認(画像のSHA-256完全一致で判定)
SKIRT_LENGTH_REVIEWER="名前" python scripts/approve_skirt_length_release.py
# 4. 学習とGLB生成
python scripts/run_skirt_pipeline.py --steps train,glb
```
- 画像は候補ごとに6視点（立位・遷移・座位 × 正面・側面）で、`base` も含む。`docs/skirt_length_qa/` は作業用でコミットしない（`.gitignore` 済み）。
- 承認結果は `public/models/skirt_length_release_manifest.json` の `approved_by` / `image_qa` に記録され、`public/models/skirt_length_release.json` が `approved` になる。
- 直近の承認: 2026-11-25、Yanai-SHIN、候補 `length_025` / `length_050`（コミット 62980ad の context で描画した画像が対象）。GLBには `Style_base` / `Style_length_025` / `Style_length_050` が入る（約57.7MB）。**§6.2 の補正で context を再生成した場合は、上の手順で再承認が必要。**

## 8. 実行環境

- Blender 5.3（winget）と torch 2.6.0+cu124（pip）。GPUはRTX 4060 Laptop。
- Windows では `PYTHONUTF8=1` が必須（無いとBlender出力のデコード cp932 で失敗する）。`PATH` にBlenderを追加する。
- Blender 5系では `Action.fcurves` が廃止されたため、`skirt_animation_dnn_morph_fixed.py` は `layers → strips → channelbags → fcurves` をたどる分岐を持つ（旧版は従来どおり）。
- 所要時間の目安: context 約40分（Length複数時）、学習 約30秒、GLB 約30秒。
- 生成の途中成果物（学習チェックポイント、`.npz`、`.blend` など）は `public/models/` に作られる。コミットしない（削除してよい）。

## 9. 動作確認

- スカート単体: `http://localhost:3000/models/inspect_glb_morph_viewer.html`（Shape Keyアニメーション全120フレーム）。
- 統合シミュレータ: `http://localhost:3000/cloth-sim`（`components/ClothSimulator.tsx`）。立位↔座位のシーク・自動再生、座位の脚閉じ補正、立位の腕外開き補正、部位別カラー、ワイヤーフレームに対応。
- 画像確認はBlender Workbenchのオフライン描画で行った。**アプリ上の表示（スライダー操作・座位アニメーション）は未確認。**

## 10. 残課題

1. §6.2 の効果確認（画像）と、必要なら調整値の見直し。
2. context 再生成後の再承認（§7.2）。
3. アプリ（ブラウザ）での目視確認。

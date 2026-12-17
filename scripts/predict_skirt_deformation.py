# scripts\predict_skirt_deformation.py
"""学習済みスカート DNN の単一姿勢変形予測スクリプト
Colab環境でBlender付属Pythonから実行することを想定している

概要
- 指定した着席姿勢角および身体特徴量に対して単一フレームのスカート変形を推論する

役割
- 身体特徴量 PKL を読み込み立位スカートメッシュとのスケール一致を検証
- 指定されたテスト姿勢角と補間された身体変位からモデル入力を構築
- 学習済みモデルを用いてスカート各頂点の残差変位を推論
- 推論結果の変形量およびメタデータを JSON 形式で保存

必須データ
- base_skirt_pc 立位スカートの頂点座標配列
- model train_skirt_sitting_dnn.py で学習済みの PyTorch モデル
- skirt_body_context_for_dnn.pkl 身体特徴量 PKL ファイル

使い方
- 実行手順
    1 train_skirt_sitting_dnn.py を実行してモデルを学習
    2 test_pose に評価したい姿勢角を設定 (未指定時は最大着席角)
    3 %run -i /content/predict_skirt_deformation.py を実行
    4 skirt_deformation.json に予測頂点変位が出力される
"""

import json
import os
import pickle

import numpy as np
import torch
import torch.nn as nn


# 身体特徴量PKLファイルの既定読み込み先パス
DEFAULT_BODY_CONTEXT_PATH = "/content/public/models/skirt_body_context_for_dnn.pkl"

# 予測変形結果JSONの既定保存先パス
DEFAULT_OUTPUT_PATH = "/content/public/models/skirt_deformation.json"

# 対応するモデル入力特徴量次元のタプル。
# train_skirt_sitting_dnn.py / skirt_animation_dnn_morph_fixed.py と同じ並びで、
# 12次元 = [pose, base, body_motion, style]、
# 15次元 = [pose, base, body_position, body_motion, style]。
DEFAULT_MODEL_INPUT_FEATURES = (12, 15)

# スタイル潜在変数の次元(length, tightness, pleats)
STYLE_LATENT_DIMENSIONS = 3

# メッシュ対角長比較におけるスケール不一致許容比率
DEFAULT_SCALE_TOLERANCE_RATIO = 0.2

# ゼロ除算防止および微小値比較用イプシロン
FLOAT_EPSILON = 1.0e-8

# 座位動作時の既定最大着席角度ラジアン単位
DEFAULT_MAX_SIT_ANGLE_RAD = np.deg2rad(75.0)


# 身体特徴量PKLパスの環境変数またはグローバル取得値
BODY_CONTEXT_PATH = str(
    globals().get(
        "DNN_BODY_CONTEXT_PATH",
        DEFAULT_BODY_CONTEXT_PATH,
    )
)

# 予測結果出力先パスの環境変数またはグローバル取得値
OUTPUT_PATH = str(
    globals().get(
        "DNN_PREDICTION_OUTPUT_PATH",
        DEFAULT_OUTPUT_PATH,
    )
)

# Colabの%run -iはセルを再実行してもカーネルの変数(globals())が残り続ける。
# 「まだ無ければ読み込む」だと、前回の実行(あるいは別のPKLに対する実行)で
# 残った古いbase_skirt_pcを誤って使い回してしまうため、PKLが存在する限り
# 常にそちらを正として読み直す。
if os.path.isfile(BODY_CONTEXT_PATH):
    with open(BODY_CONTEXT_PATH, "rb") as file:
        skirt_context = pickle.load(file)
    if isinstance(skirt_context, dict) and "skirt_base_vertices" in skirt_context:
        base_skirt_pc = np.asarray(skirt_context["skirt_base_vertices"], dtype=np.float64)

if "model" not in globals():
    raise RuntimeError(
        "学習済みmodelがありません。先にtrain_skirt_sitting_dnn.pyを実行してください。"
    )
if "base_skirt_pc" not in globals():
    raise RuntimeError("base_skirt_pcがありません。")

base_vertices = np.asarray(
    globals()["base_skirt_pc"],
    dtype=np.float64,
)
if base_vertices.ndim != 2 or base_vertices.shape[1] != 3:
    raise ValueError(
        "base_skirt_pcは(頂点数, 3)で指定してください。"
    )
num_points = int(base_vertices.shape[0])

# base_skirt_pcがColabカーネルに残っている別スケール・別ソースのメッシュだと、
# 同じPKLのbody_motion(実測cm単位)と縮尺が食い違ったままDNNへ入力される。
# スケールを推測して補正せず、縮尺不一致を明確なエラーで検出する。
if os.path.isfile(BODY_CONTEXT_PATH):
    with open(BODY_CONTEXT_PATH, "rb") as file:
        scale_check_context = pickle.load(file)
    if isinstance(scale_check_context, dict) and "skirt_base_vertices" in scale_check_context:
        pkl_skirt_vertices = np.asarray(
            scale_check_context["skirt_base_vertices"], dtype=np.float64
        )
        pkl_skirt_extent = float(np.linalg.norm(
            pkl_skirt_vertices.max(axis=0) - pkl_skirt_vertices.min(axis=0)
        ))
        base_skirt_extent = float(np.linalg.norm(
            base_vertices.max(axis=0) - base_vertices.min(axis=0)
        ))
        if abs(base_skirt_extent - pkl_skirt_extent) > DEFAULT_SCALE_TOLERANCE_RATIO * max(pkl_skirt_extent, FLOAT_EPSILON):
            raise RuntimeError(
                "base_skirt_pcの縮尺がbody_context PKLのskirt_base_verticesと"
                "一致しません。\n"
                f"base_skirt_pc対角長: {base_skirt_extent:.6f}, "
                f"PKL skirt_base_vertices対角長: {pkl_skirt_extent:.6f}\n"
                "base_skirt_pcがColabカーネルに残っている別スケール・別ソースの"
                f"メッシュの可能性があります。base_skirt_pcの変数を削除してから、"
                f"{BODY_CONTEXT_PATH} のskirt_base_verticesを使い直してください。"
            )


def model_input_count(model_module):
    for module in model_module.modules():
        if isinstance(module, nn.Linear):
            return int(module.in_features)
    for name in ("input_center", "coordinate_center"):
        value = getattr(model_module, name, None)
        if value is not None and value.ndim == 2:
            return int(value.shape[1])
    raise RuntimeError("modelの入力特徴量数を特定できません。")


def fit_similarity(source, target):
    source = np.asarray(source, dtype=np.float64)
    target = np.asarray(target, dtype=np.float64)
    source_center = np.mean(source, axis=0)
    target_center = np.mean(target, axis=0)
    source_centered = source - source_center
    target_centered = target - target_center
    covariance = source_centered.T @ target_centered
    u, _, vt = np.linalg.svd(covariance)
    rotation = u @ vt
    if np.linalg.det(rotation) < 0.0:
        u[:, -1] *= -1.0
        rotation = u @ vt
    rotated = source_centered @ rotation
    denominator = float(np.sum(source_centered * source_centered))
    if denominator <= FLOAT_EPSILON * FLOAT_EPSILON:
        raise RuntimeError("身体座標のSimilarity Transformを計算できません。")
    scale = float(np.sum(rotated * target_centered) / denominator)
    if not np.isfinite(scale) or scale <= 0.0:
        raise RuntimeError("身体座標のSimilarity Transformが不正です。")
    return source_center, target_center, rotation, scale


def transform(vertices, source_center, target_center, rotation, scale):
    vertices = np.asarray(vertices, dtype=np.float64)
    return (vertices - source_center) @ rotation * scale + target_center


def broadcast_body_motion(motion):
    motion = np.asarray(motion, dtype=np.float64)
    if motion.ndim == 2 and motion.shape[1] == 3:
        motion = motion[:, None, :]
    if motion.ndim != 3 or motion.shape[2] != 3:
        raise ValueError("身体移動は(F, 3)または(F, 頂点, 3)が必要です。")
    if motion.shape[1] != num_points:
        motion = np.mean(motion, axis=1, keepdims=True)
    return np.broadcast_to(
        motion,
        (motion.shape[0], num_points, 3),
    ).copy()


def load_body_motion():
    # Colabの%run -iはセルを再実行してもglobals()が残るため、DNN_BODY_MOTIONの
    # 手動オーバーライドをPKL読み込みより優先すると、前回の学習結果が誤って再利用される
    # そのため、PKLがある場合は入力値の出所をPKLに固定して、古い変数を混ぜない
    if not os.path.isfile(BODY_CONTEXT_PATH):
        direct = globals().get("DNN_BODY_MOTION", None)
        if direct is not None:
            motion = np.asarray(direct, dtype=np.float64)
            return broadcast_body_motion(motion)
        raise FileNotFoundError(
            "身体特徴量PKLがありません: " + BODY_CONTEXT_PATH
        )
    with open(BODY_CONTEXT_PATH, "rb") as file:
        context = pickle.load(file)
    if not isinstance(context, dict):
        raise TypeError("身体特徴量PKLの内容がdictではありません。")

    if "skirt_vertex_body_motion" in context:
        motion = np.asarray(context["skirt_vertex_body_motion"], dtype=np.float64)
        if motion.ndim != 3 or motion.shape[1:] != (num_points, 3):
            print(
                "[warn] skirt_vertex_body_motionの形状が不正なため、"
                "従来の平均body_motionにフォールバックします。"
                f" 形状: {motion.shape}, 期待値: (フレーム数, {num_points}, 3)"
            )
            motion = None
    else:
        motion = None
    # "body_motion"(全SKIN頂点の平均変位)を全スカート頂点にそのまま
    # broadcastすると空間的な変形が失われ、剛体的な平行移動になる。
    # スカート頂点ごとの変位を持つskirt_vertex_body_motionを優先する。
    if motion is None and "body_motion" in context:
        motion = np.asarray(context["body_motion"], dtype=np.float64)
    elif motion is None and {"body_base_vertices", "skinned_vertices"}.issubset(context):
        body_base = np.asarray(context["body_base_vertices"], dtype=np.float64)
        skinned = np.asarray(context["skinned_vertices"], dtype=np.float64)
        if body_base.ndim != 2 or body_base.shape[1] != 3:
            raise ValueError("PKLのbody_base_verticesの形状が不正です。")
        if skinned.ndim != 3 or skinned.shape[1:] != body_base.shape:
            raise ValueError("PKLのskinned_verticesの形状が一致しません。")
        motion = np.mean(skinned, axis=1) - np.mean(body_base, axis=0)
    elif motion is None:
        raise KeyError(
            "PKLにbody_motionまたはbody_base_vertices/skinned_verticesがありません。"
        )

    return broadcast_body_motion(motion)


def interpolate_frames(values, progress):
    source_index = float(np.clip(progress, 0.0, 1.0)) * (values.shape[0] - 1)
    lower = int(np.floor(source_index))
    upper = min(lower + 1, values.shape[0] - 1)
    weight = source_index - lower
    return (1.0 - weight) * values[lower] + weight * values[upper]


model = globals()["model"]
input_features = model_input_count(model)
if input_features not in DEFAULT_MODEL_INPUT_FEATURES:
    raise RuntimeError(
        "この予測スクリプトはスタイル込みの12次元または15次元モデルに対応しています。"
        f"検出値: {input_features}"
    )
base_input_features = input_features - STYLE_LATENT_DIMENSIONS

max_sit_angle = float(
    globals().get("max_sit_angle", DEFAULT_MAX_SIT_ANGLE_RAD)
)
test_pose = np.asarray(
    globals().get(
        "test_pose",
        [0.0, max_sit_angle, 0.0],
    ),
    dtype=np.float32,
).reshape(-1)
if test_pose.size != 3:
    raise ValueError("test_poseは3次元で指定してください。")

body_motion = load_body_motion()
progress = float(np.clip(test_pose[1] / max_sit_angle, 0.0, 1.0))
body_motion_frame = interpolate_frames(body_motion, progress)
body_position_frame = base_vertices + body_motion_frame
pose_rows = np.repeat(test_pose.reshape(1, 3), num_points, axis=0)

# スタイルは style_vector で指定する(未指定は基準丈の0,0,0)
style_vector = np.asarray(
    globals().get("style_vector", [0.0, 0.0, 0.0]), dtype=np.float32
).reshape(-1)
if style_vector.size != STYLE_LATENT_DIMENSIONS:
    raise ValueError("style_vectorは3次元で指定してください。")
style_rows = np.repeat(style_vector.reshape(1, 3), num_points, axis=0)

if base_input_features == 9:
    model_input = np.concatenate(
        [pose_rows, base_vertices, body_motion_frame, style_rows],
        axis=1,
    )
    body_schema = "body_motion + style"
else:
    model_input = np.concatenate(
        [pose_rows, base_vertices, body_position_frame, body_motion_frame, style_rows],
        axis=1,
    )
    body_schema = "body_position + body_motion + style"

if model_input.shape != (num_points, input_features):
    raise RuntimeError(
        "モデル入力形状が不正です。"
        f"期待値: ({num_points}, {input_features}), 実際: {model_input.shape}"
    )

model.eval()
first_parameter = next(model.parameters(), None)
if first_parameter is not None:
    device = first_parameter.device
    dtype = first_parameter.dtype
else:
    device = torch.device("cpu")
    dtype = torch.float32

with torch.inference_mode():
    prediction = model(
        torch.from_numpy(model_input.astype(np.float32)).to(
            device=device,
            dtype=dtype,
        )
    )

if isinstance(prediction, (tuple, list)):
    prediction = prediction[0]
prediction = prediction.detach().cpu().numpy().astype(np.float32)
if prediction.shape == (1, num_points, 3):
    prediction = prediction[0]
if prediction.shape != (num_points, 3):
    raise RuntimeError(
        "モデル出力形状が不正です。"
        f"期待値: ({num_points}, 3), 実際: {prediction.shape}"
    )
if not np.isfinite(prediction).all():
    raise RuntimeError("モデル出力にNaNまたはInfがあります。")

output_data = {
    "pose": test_pose.tolist(),
    "progress": progress,
    "input_feature_count": input_features,
    "body_feature_schema": body_schema,
    "vertex_count": num_points,
    "displacements": prediction.tolist(),
}
os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
with open(OUTPUT_PATH, "w", encoding="utf-8") as file:
    json.dump(output_data, file, indent=2, ensure_ascii=False)

print("変形データを保存しました: " + OUTPUT_PATH)
print(f"入力特徴量数: {input_features}")
print(f"身体特徴量: {body_schema}")
print(f"姿勢進捗: {progress:.6f}")
print(f"頂点数: {num_points:,}")
print(
    "最大変位: "
    f"{np.max(np.linalg.norm(prediction, axis=1)):.6f}"
)
print(
    "平均変位: "
    f"{np.mean(np.linalg.norm(prediction, axis=1)):.6f}"
)

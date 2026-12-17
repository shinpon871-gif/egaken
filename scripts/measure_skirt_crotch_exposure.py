# scripts/measure_skirt_crotch_exposure.py
"""座位でスカートが股間・太腿の付け根を覆えているかを数値で測るQAスクリプト

概要
- context PKL の Body 姿勢と、base・各Length候補のスカート教師頂点列を読み込む
- 腰から太腿の付け根にあたるBody頂点(腕を除く、正面か上を向く面)から、正面(+z)へレイを飛ばす
- スカートに当たらない頂点の割合(露出率)を、候補ごとに指定フレームで表示する

使い方
    python scripts/measure_skirt_crotch_exposure.py [context.pkl]
    (Blender が PATH 上にある場合。無ければ BLENDER_BIN で指定する)
"""

import os
import pickle
import shutil
import subprocess
import sys

# 座る途中と着席のフレーム進行度
PROGRESSES = (0.5, 0.6, 0.8, 1.0)

# この露出率を超えたら警告する(着席・座る途中で股間が見えている目安)
EXPOSURE_WARNING_RATIO = 0.10


def measure_in_blender(context_path):
    import numpy as np
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    with open(context_path, "rb") as file:
        context = pickle.load(file)
    if "body_arm_vertex_mask" not in context:
        raise RuntimeError("PKLに body_arm_vertex_mask がありません。contextを再生成してください。")
    sequences = {"base": context["skirt_geometric_teacher_vertices"]}
    sequences.update(context["skirt_length_teacher_vertices"])
    body = np.asarray(context["skinned_vertices"], dtype=np.float64)
    normals = np.asarray(context["skinned_normals"], dtype=np.float64)
    faces = [tuple(face) for face in context["skirt_faces"]]
    skirt_rest = np.asarray(context["skirt_base_vertices"], dtype=np.float64)
    arm_mask = np.asarray(context["body_arm_vertex_mask"], dtype=bool)
    frame_count = len(body)
    region = (
        (~arm_mask)
        & (body[0][:, 1] >= skirt_rest[:, 1].min())
        & (body[0][:, 1] <= skirt_rest[:, 1].max())
    )

    worst = 0.0
    for name, sequence in sequences.items():
        for progress in PROGRESSES:
            frame = min(frame_count - 1, int(round(progress * (frame_count - 1))))
            exposure = measure_frame(
                np, Vector, BVHTree, body[frame], normals[frame], region,
                sequence[frame], faces,
            )
            worst = max(worst, exposure)
            print(f"[exposure] {name} progress={progress:.1f} frame={frame} exposed={exposure:.3f}", flush=True)
    status = "WARNING" if worst > EXPOSURE_WARNING_RATIO else "ok"
    print(f"[exposure] worst={worst:.3f} threshold={EXPOSURE_WARNING_RATIO} -> {status}", flush=True)


def measure_frame(np, Vector, BVHTree, body_points, body_normals, region, skirt_points, faces):
    tree = BVHTree.FromPolygons([tuple(point) for point in skirt_points], faces)
    facing = region & ((body_normals[:, 2] > 0.2) | (body_normals[:, 1] > 0.5))
    indices = np.where(facing)[0]
    exposed = 0
    for index in indices:
        origin = Vector(body_points[index] + body_normals[index] * 0.05)
        if tree.ray_cast(origin, Vector((0.0, 0.0, 1.0)), 200.0)[0] is None:
            exposed += 1
    return exposed / max(len(indices), 1)


def main():
    if "--" in sys.argv:
        context_path = sys.argv[sys.argv.index("--") + 1:][0]
        measure_in_blender(context_path)
        return
    context_path = (
        sys.argv[1] if len(sys.argv) > 1
        else os.path.join("public", "models", "skirt_body_context_for_dnn.pkl")
    )
    blender = os.environ.get("BLENDER_BIN") or shutil.which("blender")
    if not blender:
        raise SystemExit("Blender が見つかりません。PATH か BLENDER_BIN を設定してください。")
    subprocess.run(
        [blender, "-b", "--python", os.path.abspath(__file__), "--", os.path.abspath(context_path)],
        check=True,
    )


if __name__ == "__main__":
    main()

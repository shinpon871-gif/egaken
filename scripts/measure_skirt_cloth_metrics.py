# scripts/measure_skirt_cloth_metrics.py
"""スカート教師の布長・接触・時間連続性を数値で測るQAスクリプト

概要
- context PKL の base・各Length候補について、全フレームを次の指標で測る
    1. 辺のひずみ: rest(frame 0)の辺長に対する比の分布(短すぎる辺は除外)
    2. 前面中央の布面上の経路長比: rest メッシュ上で腰帯から裾まで固定した頂点列の長さの比
       (画面の縦寸法ではなく、固定した頂点IDの経路。時刻でrestを書き換えない)
    3. 身体への食い込み: 頂点と面の重心の符号付き最近接距離(負なら食い込み)
    4. 時間連続性: フレーム間の頂点変位と、その変化(加速度)の最大値
    5. 中央裾の軌跡(y, z)と、股間・太腿付け根の露出率
- JSON(サマリ)とCSV(フレームごとの軌跡)を出力する

使い方
    python scripts/measure_skirt_cloth_metrics.py [context.pkl] [出力ディレクトリ]
    (Blender が PATH 上にある場合。無ければ BLENDER_BIN で指定する)

閾値は下の定数。モデル単位は local_units_per_meter(既定100=cm相当)。
"""

import csv
import heapq
import json
import os
import pickle
import shutil
import subprocess
import sys

# rest辺長がこれ以下の辺は、極短辺として比の統計から除く(ローカル単位)
MIN_REST_EDGE_LENGTH = 2.0

# 辺ひずみの警告しきい値(伸び・縮みの比)
EDGE_STRETCH_LIMIT = 1.5
EDGE_COMPRESS_LIMIT = 0.6

# 前面中央の経路長比の許容範囲(参考試作は 0.82〜1.02)
PATH_RATIO_MIN = 0.80
PATH_RATIO_MAX = 1.05

# 食い込みの許容(ローカル単位)。0.0未満は食い込み
PENETRATION_LIMIT = 0.0

# 中央の経路として追跡する本数
CENTER_PATH_COUNT = 7

# 評価する進行度(%)の一覧
REPORT_PROGRESSES = (0, 25, 40, 45, 50, 55, 60, 65, 75, 100)

# 露出率のしきい値
EXPOSURE_LIMIT = 0.10


def build_adjacency(faces, rest):
    import numpy as np

    adjacency = {}
    for face in faces:
        for k in range(3):
            a, b = int(face[k]), int(face[(k + 1) % 3])
            length = float(np.linalg.norm(rest[a] - rest[b]))
            adjacency.setdefault(a, {})[b] = length
            adjacency.setdefault(b, {})[a] = length
    return adjacency


def shortest_path(adjacency, start, goal):
    # rest辺長で最短の頂点列(固定頂点ID)を返す
    best = {start: 0.0}
    previous = {}
    queue = [(0.0, start)]
    while queue:
        cost, node = heapq.heappop(queue)
        if node == goal:
            break
        if cost > best.get(node, 1e30):
            continue
        for neighbor, length in adjacency[node].items():
            new_cost = cost + length
            if new_cost < best.get(neighbor, 1e30):
                best[neighbor] = new_cost
                previous[neighbor] = node
                heapq.heappush(queue, (new_cost, neighbor))
    path = [goal]
    while path[-1] != start:
        path.append(previous[path[-1]])
    return path[::-1]


def select_center_paths(rest, faces, waist_mask, source_count):
    # 前面(z>0)の中央に近い腰帯頂点から、最も低い前面中央頂点への経路を固定する
    import numpy as np

    adjacency = build_adjacency(faces, rest)
    front = rest[:, 2] > 0
    front[source_count:] = False
    low = rest[:, 1] < rest[:source_count, 1].min() + 1.5
    hem_candidates = np.where(front & low)[0]
    hem_candidates = hem_candidates[np.argsort(np.abs(rest[hem_candidates, 0]))][:CENTER_PATH_COUNT]
    # 経路の始点は、腰帯の下端(腰帯でない頂点と辺で繋がる腰帯頂点)にする。
    # 腰帯の上端は中心の頂点から放射状に張った見えない蓋で、中心の頂点は身体の内側にある
    below_waist = {
        neighbor for vertex, links in adjacency.items() if not waist_mask[vertex]
        for neighbor in links if waist_mask[neighbor]
    }
    waist_candidates = np.array(sorted(v for v in below_waist if front[v]))
    paths = []
    for hem in hem_candidates:
        waist = waist_candidates[np.argmin(np.abs(rest[waist_candidates, 0] - rest[hem, 0]))]
        paths.append(shortest_path(adjacency, int(waist), int(hem)))
    return paths


def path_length(points, path):
    import numpy as np

    pts = points[path]
    return float(np.linalg.norm(pts[1:] - pts[:-1], axis=1).sum())


def measure_candidate(name, sequence, context, np, Vector, BVHTree, measure_frame):
    sequence = np.asarray(sequence, dtype=np.float64)
    body = np.asarray(context["skinned_vertices"], dtype=np.float64)
    normals = np.asarray(context["skinned_normals"], dtype=np.float64)
    triangles = [tuple(t) for t in context["body_skin_triangles"]]
    faces = [tuple(f) for f in context["skirt_faces"]]
    source_count = int(context["skirt_source_vertex_count"])
    # 見えている元の布の面。折り返し部のリング(Length延長分)を含む面は含めない。
    source_faces = [f for f in faces if max(f) < source_count]
    waist = np.asarray(context["skirt_waistband_mask"], dtype=bool)
    arm = np.asarray(context["body_arm_vertex_mask"], dtype=bool)
    rest = sequence[0]
    frame_count = len(sequence)

    # --- 辺ひずみ ---
    # 腰帯に触れる辺は固定点との拘束なので、元の布の辺ひずみからは除く。
    edges = sorted({(min(a, b), max(a, b)) for f in source_faces for a, b in
                    ((f[0], f[1]), (f[1], f[2]), (f[2], f[0]))})
    edges = np.array(edges)
    rest_length = np.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
    kept = (rest_length > MIN_REST_EDGE_LENGTH) & ~(waist[edges[:, 0]] | waist[edges[:, 1]])
    ratios = np.stack([
        np.linalg.norm(sequence[i][edges[kept, 0]] - sequence[i][edges[kept, 1]], axis=1)
        / rest_length[kept]
        for i in range(frame_count)
    ])
    # --- 中央の経路長比 ---
    paths = select_center_paths(rest, source_faces, waist, source_count)
    path_ratio = np.array([
        [path_length(sequence[i], p) / path_length(rest, p) for p in paths]
        for i in range(frame_count)
    ])
    # --- 食い込み(頂点と面の重心) ---
    free = ~waist
    centroids = np.array([sequence[0][list(f)].mean(axis=0) for f in faces[:1]])
    penetration = np.zeros(frame_count)
    penetration_count = np.zeros(frame_count, dtype=int)
    for i in range(frame_count):
        tree = BVHTree.FromPolygons([tuple(p) for p in body[i]], triangles)
        # 腰帯(restで身体に埋まっている)を含む面と、腕に最も近い点は対象外にする。
        points = list(sequence[i][free]) + [
            sequence[i][list(f)].mean(axis=0) for f in faces if not waist[list(f)].any()
        ]
        worst = 1e9
        count = 0
        for point in points:
            location, normal, face_index, _ = tree.find_nearest(Vector(point))
            if arm[list(triangles[face_index])].any():
                continue
            side = (Vector(point) - location).dot(normal)
            worst = min(worst, side)
            count += side < PENETRATION_LIMIT
        penetration[i] = worst
        penetration_count[i] = count
    # --- 時間連続性 ---
    velocity = np.linalg.norm(np.diff(sequence, axis=0), axis=2)
    acceleration = np.linalg.norm(np.diff(sequence, n=2, axis=0), axis=2)
    # --- 露出率と中央裾の軌跡 ---
    region = (
        (~arm)
        & (body[0][:, 1] >= rest[:, 1].min())
        & (body[0][:, 1] <= rest[:, 1].max())
    )
    hem_ids = [p[-1] for p in paths]
    exposure = {}
    for percent in REPORT_PROGRESSES:
        frame = int(round(percent / 100.0 * (frame_count - 1)))
        exposure[percent] = measure_frame(
            np, Vector, BVHTree, body[frame], normals[frame], region, sequence[frame], faces
        )

    summary = {
        "candidate": name,
        "frames": frame_count,
        "center_hem_vertex_ids": hem_ids,
        "edge_ratio": {
            "threshold_stretch": EDGE_STRETCH_LIMIT,
            "threshold_compress": EDGE_COMPRESS_LIMIT,
            "percentiles_1_50_99_max": [
                float(np.percentile(ratios, 1)), float(np.percentile(ratios, 50)),
                float(np.percentile(ratios, 99)), float(ratios.max()),
            ],
            "over_stretch_counts_by_frame": {
                str(p): int((ratios[int(round(p / 100.0 * (frame_count - 1)))] > EDGE_STRETCH_LIMIT).sum())
                for p in REPORT_PROGRESSES
            },
            "under_compress_counts_by_frame": {
                str(p): int((ratios[int(round(p / 100.0 * (frame_count - 1)))] < EDGE_COMPRESS_LIMIT).sum())
                for p in REPORT_PROGRESSES
            },
            "max_over_stretch_count_any_frame": int((ratios > EDGE_STRETCH_LIMIT).sum(axis=1).max()),
        },
        "center_path_ratio": {
            "min": float(path_ratio.min()), "max": float(path_ratio.max()),
            "allowed": [PATH_RATIO_MIN, PATH_RATIO_MAX],
        },
        "penetration": {
            "min_signed_distance": float(penetration.min()),
            "frames_with_penetration": int((penetration_count > 0).sum()),
            "max_penetrating_points_in_a_frame": int(penetration_count.max()),
        },
        "temporal": {
            "max_vertex_step": float(velocity.max()),
            "p99_vertex_step": float(np.percentile(velocity, 99)),
            "max_vertex_acceleration": float(acceleration.max()),
            "p99_vertex_acceleration": float(np.percentile(acceleration, 99)),
            "max_step_in_45_65": float(velocity[int(0.45 * (frame_count - 1)):int(0.65 * (frame_count - 1))].max()),
        },
        "crotch_exposure_ratio_by_progress_percent": {str(k): float(v) for k, v in exposure.items()},
        "checks": {},
    }
    checks = summary["checks"]
    checks["edge_stretch_ok"] = bool(summary["edge_ratio"]["max_over_stretch_count_any_frame"] == 0)
    checks["center_path_ok"] = bool(PATH_RATIO_MIN <= path_ratio.min() and path_ratio.max() <= PATH_RATIO_MAX)
    checks["no_penetration"] = bool(summary["penetration"]["frames_with_penetration"] == 0)
    checks["exposure_ok"] = bool(max(exposure[p] for p in (50, 55, 60, 65, 75, 100)) <= EXPOSURE_LIMIT)
    rows = []
    for i in range(frame_count):
        rows.append({
            "candidate": name, "frame": i, "progress": i / (frame_count - 1),
            "center_hem_y": float(np.mean([sequence[i][h][1] for h in hem_ids])),
            "center_hem_z": float(np.mean([sequence[i][h][2] for h in hem_ids])),
            "center_path_ratio_mean": float(path_ratio[i].mean()),
            "edge_ratio_max": float(ratios[i].max()),
            "edges_over_stretch": int((ratios[i] > EDGE_STRETCH_LIMIT).sum()),
            "edges_under_compress": int((ratios[i] < EDGE_COMPRESS_LIMIT).sum()),
            "min_body_signed_distance": float(penetration[i]),
            "penetrating_points": int(penetration_count[i]),
            "max_vertex_step": float(velocity[i - 1].max()) if i > 0 else 0.0,
        })
    return summary, rows


def measure_in_blender(context_path, output_dir):
    import numpy as np
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from measure_skirt_crotch_exposure import measure_frame

    with open(context_path, "rb") as file:
        context = pickle.load(file)
    if "body_arm_vertex_mask" not in context:
        raise RuntimeError("PKLに body_arm_vertex_mask がありません。contextを再生成してください。")
    sequences = {"base": context["skirt_geometric_teacher_vertices"]}
    sequences.update(context["skirt_length_teacher_vertices"])
    os.makedirs(output_dir, exist_ok=True)
    summaries = []
    all_rows = []
    for name, sequence in sequences.items():
        summary, rows = measure_candidate(name, sequence, context, np, Vector, BVHTree, measure_frame)
        summaries.append(summary)
        all_rows.extend(rows)
        print(f"[metrics] {name}: " + json.dumps(summary["checks"]), flush=True)
    with open(os.path.join(output_dir, "metrics_summary.json"), "w", encoding="utf-8") as file:
        json.dump(summaries, file, ensure_ascii=False, indent=2)
    with open(os.path.join(output_dir, "metrics_frames.csv"), "w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(all_rows[0]))
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"[metrics] saved to {output_dir}", flush=True)


def main():
    if "--" in sys.argv:
        context_path, output_dir = sys.argv[sys.argv.index("--") + 1:][:2]
        measure_in_blender(context_path, output_dir)
        return
    context_path = (
        sys.argv[1] if len(sys.argv) > 1
        else os.path.join("public", "models", "skirt_body_context_for_dnn.pkl")
    )
    output_dir = sys.argv[2] if len(sys.argv) > 2 else os.path.join("docs", "skirt_length_qa", "metrics")
    blender = os.environ.get("BLENDER_BIN") or shutil.which("blender")
    if not blender:
        raise SystemExit("Blender が見つかりません。PATH か BLENDER_BIN を設定してください。")
    subprocess.run(
        [blender, "-b", "--python", os.path.abspath(__file__), "--",
         os.path.abspath(context_path), os.path.abspath(output_dir)],
        check=True,
    )


if __name__ == "__main__":
    main()

# scripts/render_skirt_sync_frames.py
"""同じフレームの正面・側面を、固定カメラで連番PNGに描画するQAスクリプト

概要
- context PKL の Body(SKIN)姿勢列と、base・各Length候補のスカート教師頂点列を読み込む
- 指定した進行度(%)のフレームを、候補ごとに正面・側面で描画する
- 正面と側面は、同じフレームの同じ人体・衣服メッシュから描く(別メッシュを混ぜない)

使い方
    python scripts/render_skirt_sync_frames.py [context.pkl] [出力ディレクトリ]
環境変数
    SKIRT_SYNC_PROGRESSES  カンマ区切りの進行度(%)。既定は 0,25,40,45,50,55,60,65,75,100
                           "all" なら全フレーム、"all:N" なら N フレームおき
    SKIRT_SYNC_CANDIDATES  カンマ区切りの候補名。既定は全候補(base と length_*)
出力ファイル名: {候補名}_f{フレーム番号:03d}_{front|side}.png
"""

import os
import pickle
import shutil
import subprocess
import sys

DEFAULT_PROGRESSES = "0,25,40,45,50,55,60,65,75,100"
VIEWS = (("front", (0.0, 0.0, 1.0)), ("side", (1.0, 0.0, 0.0)))


def resolve_frames(frame_count):
    spec = os.environ.get("SKIRT_SYNC_PROGRESSES", DEFAULT_PROGRESSES)
    if spec.startswith("all"):
        step = int(spec.split(":")[1]) if ":" in spec else 1
        return list(range(0, frame_count, step))
    frames = []
    for text in spec.split(","):
        frame = int(round(float(text) / 100.0 * (frame_count - 1)))
        if frame not in frames:
            frames.append(frame)
    return frames


def render_in_blender(context_path, output_dir):
    import bpy
    from mathutils import Matrix, Vector

    with open(context_path, "rb") as file:
        context = pickle.load(file)
    sequences = {"base": context["skirt_geometric_teacher_vertices"]}
    sequences.update(context["skirt_length_teacher_vertices"])
    wanted = os.environ.get("SKIRT_SYNC_CANDIDATES")
    if wanted:
        sequences = {name: sequences[name] for name in wanted.split(",")}
    body_frames = context["skinned_vertices"]
    body_triangles = context["body_skin_triangles"]
    skirt_faces = context["skirt_faces"]
    frames = resolve_frames(len(body_frames))
    os.makedirs(output_dir, exist_ok=True)

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = 640
    scene.render.resolution_y = 640
    scene.render.image_settings.file_format = "PNG"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.show_backface_culling = False
    scene.view_settings.view_transform = "Standard"
    scene.world = bpy.data.worlds.new("QAWorld")
    scene.world.color = (0.9, 0.92, 0.95)

    def make_material(name, color):
        material = bpy.data.materials.new(name)
        material.diffuse_color = (*color, 1.0)
        return material

    body_material = make_material("QABody", (0.93, 0.78, 0.66))
    skirt_material = make_material("QASkirt", (0.18, 0.28, 0.62))

    def make_object(name, vertices, faces, material):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([tuple(v) for v in vertices], [], [tuple(f) for f in faces])
        mesh.update()
        mesh.materials.append(material)
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        return obj

    camera_data = bpy.data.cameras.new("QACamera")
    camera_data.type = "ORTHO"
    camera = bpy.data.objects.new("QACamera", camera_data)
    bpy.context.scene.collection.objects.link(camera)
    scene.camera = camera

    # カメラは全フレームで固定。スカート周辺(腰〜膝)を中心に写す。
    reference = body_frames[0]
    skirt_ys = [v[1] for v in next(iter(sequences.values()))[0]]
    height = max(skirt_ys) - min(skirt_ys)
    center = Vector((
        sum(v[0] for v in reference) / len(reference),
        (min(skirt_ys) + max(skirt_ys)) / 2.0 - height * 0.15,
        sum(v[2] for v in reference) / len(reference),
    ))
    camera_data.ortho_scale = height * 3.2

    for name, sequence in sequences.items():
        for frame in frames:
            body = make_object("Body", body_frames[frame], body_triangles, body_material)
            skirt = make_object("Skirt", sequence[frame], skirt_faces, skirt_material)
            for view, direction in VIEWS:
                camera.location = center + Vector(direction) * 400.0
                backward = Vector(direction).normalized()
                right = Vector((0.0, 1.0, 0.0)).cross(backward).normalized()
                upward = backward.cross(right)
                camera.rotation_euler = Matrix(
                    ((right.x, upward.x, backward.x),
                     (right.y, upward.y, backward.y),
                     (right.z, upward.z, backward.z))
                ).to_euler()
                scene.render.filepath = os.path.join(
                    output_dir, f"{name}_f{frame:03d}_{view}.png"
                )
                bpy.ops.render.render(write_still=True)
            bpy.data.objects.remove(body, do_unlink=True)
            bpy.data.objects.remove(skirt, do_unlink=True)
            print(f"[render] {name} frame={frame}", flush=True)


def main():
    if "--" in sys.argv:
        context_path, output_dir = sys.argv[sys.argv.index("--") + 1:][:2]
        render_in_blender(context_path, output_dir)
        return
    context_path = (
        sys.argv[1] if len(sys.argv) > 1
        else os.path.join("public", "models", "skirt_body_context_for_dnn.pkl")
    )
    output_dir = sys.argv[2] if len(sys.argv) > 2 else os.path.join("docs", "skirt_length_qa", "sync")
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

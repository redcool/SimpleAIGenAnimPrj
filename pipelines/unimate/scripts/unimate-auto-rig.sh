#!/bin/bash
# 自动绑定：给没有骨骼的网格（FBX/GLB）补骨架与蒙皮；已有骨骼的输入默认跳过。
#   bash pipelines/unimate/scripts/unimate-auto-rig.sh --input mesh.glb
#   bash pipelines/unimate/scripts/unimate-auto-rig.sh --input mesh.fbx --kind quadruped --out outputs/rig/mesh_auto
#   bash pipelines/unimate/scripts/unimate-auto-rig.sh --input mesh.glb --check-only
# 参数原样传给 pipelines/unimate/tools/auto_rig.py（--blender 指定 Blender，或设 AUTO_RIG_BLENDER）。
source "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../../core/env.sh"
exec "$PY" "$TOOLS/auto_rig.py" "$@"

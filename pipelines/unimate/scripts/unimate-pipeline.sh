#!/bin/bash
# 一条龙：[无骨骼自动绑定] -> 体检 -> (超标才精简) -> rig_preprocess -> 采样 -> 导出 GLB/FBX
# 每一步都先判断能不能跳过。
#
# 用法：
#   bash pipelines/unimate/scripts/unimate-pipeline.sh --input "Arts/X Bot.fbx"
#   bash pipelines/unimate/scripts/unimate-pipeline.sh --input robot.fbx --name robot \
#       --prompt "An object walks forward." --prompt "An object runs forward." --reps 2
#   bash pipelines/unimate/scripts/unimate-pipeline.sh --input a.fbx --drop "Finger|Twist" --max-joints 71
#   bash pipelines/unimate/scripts/unimate-pipeline.sh --input mesh_only.glb --rig-kind quadruped
#
#   --input <file>       rigged GLB / glTF / FBX（必填）；没有骨骼的网格会自动绑定后再走流程
#   --rig-kind <k>       auto|humanoid|quadruped：无骨骼时自动绑定的骨架类型（默认 auto）
#   --no-auto-rig        不自动绑定（输入没有骨骼时体检直接报错）
#   --name <str>         资产名，默认由文件名推出来
#   --exp-dir <dir>      权重目录，默认 config.env 的 UNIMATE_EXP
#   --prompt <str>       可重复；默认 待机/走/跑 三条
#   --reps <n>           每个 prompt 采几次，默认 3
#   --drop <re>          --mode drop 用的正则（非 Mixamo 骨架）
#   --keep <re>          --mode keep 用的正则
#   --max-joints <n>     通用权重的关节上限，默认 71
#   --target-joints <n>  手动指定目标关节数（默认按权重自动定）
#   --out <dir>          采样输出目录，默认 <SAMPLES_HOME>/<name>
#   --stop-after <step>  inspect|simplify|rig|sample
#   --force              rig_preprocess 重跑
#   --dry-run            只打印计划

source "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../../core/env.sh"

INPUT=""; NAME=""; PROMPTS=(); DROPS=(); KEEPS=()
MAX_JOINTS=71; TARGET_JOINTS=""; REPS=3; FORCE=0; DRY=0; STOP_AFTER=""; OUT_SAMPLES=""
RIG_KIND="auto"; AUTO_RIG=1

need_val() { [ $# -ge 2 ] || { echo "参数 $1 需要一个值" >&2; exit 2; }; }
while [ $# -gt 0 ]; do
  case "$1" in
    --input)         need_val "$@"; INPUT="$2"; shift 2 ;;
    --name)          need_val "$@"; NAME="$2"; shift 2 ;;
    --exp-dir)       need_val "$@"; EXP_DIR="$2"; shift 2 ;;
    --prompt)        need_val "$@"; PROMPTS+=("$2"); shift 2 ;;
    --drop)          need_val "$@"; DROPS+=("$2"); shift 2 ;;
    --keep)          need_val "$@"; KEEPS+=("$2"); shift 2 ;;
    --max-joints)    need_val "$@"; MAX_JOINTS="$2"; shift 2 ;;
    --target-joints) need_val "$@"; TARGET_JOINTS="$2"; shift 2 ;;
    --reps)          need_val "$@"; REPS="$2"; shift 2 ;;
    --out)           need_val "$@"; OUT_SAMPLES="$2"; shift 2 ;;
    --stop-after)    need_val "$@"; STOP_AFTER="$2"; shift 2 ;;
    --rig-kind)      need_val "$@"; RIG_KIND="$2"; shift 2 ;;
    --no-auto-rig)   AUTO_RIG=0; shift ;;
    --force)         FORCE=1; shift ;;
    --dry-run)       DRY=1; shift ;;
    -h|--help)       awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; exit 0 ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
done

[ -n "$INPUT" ] || { echo "缺少 --input" >&2; exit 2; }
case "$RIG_KIND" in
  auto|humanoid|quadruped) ;;
  *) echo "--rig-kind 只能是 auto|humanoid|quadruped，收到：$RIG_KIND" >&2; exit 2 ;;
esac
INPUT="$(abs_path "$INPUT")"
[ -f "$INPUT" ] || { echo "找不到文件：$INPUT" >&2; exit 2; }

stem=$(basename "${INPUT%.*}")
safe=$("$PY" -c "import re,sys;print(re.sub(r'[- \t\[\]?*]+','_',sys.argv[1]).strip('_') or 'asset')" "$stem")
[ -n "$NAME" ] || NAME="$safe"
[ -n "$OUT_SAMPLES" ] || OUT_SAMPLES="$SAMPLES_HOME/$NAME"
[ ${#PROMPTS[@]} -gt 0 ] || PROMPTS=("An object stands still." "An object walks forward." "An object runs forward.")

# 目标关节数：人体专用权重（目录名带 mixamo）固定 22 根；通用权重用 --max-joints
if [ -n "$TARGET_JOINTS" ]; then
  TARGET="$TARGET_JOINTS"; TARGET_WHY="用户指定"
elif printf '%s' "$EXP_DIR" | grep -qi mixamo; then
  TARGET=22; TARGET_WHY="人体专用权重只吃 22 关节 Mixamo 骨架"
else
  TARGET="$MAX_JOINTS"; TARGET_WHY="通用权重上限"
fi

TMP="$PIPELINE_HOME/tmp/$NAME"
mkdir -p "$TMP"

ORIGINAL_INPUT="$INPUT"

echo "============================================================"
echo "资产    : $ORIGINAL_INPUT"
echo "名称    : $NAME"
echo "权重    : $EXP_DIR"
echo "关节上限: $MAX_JOINTS    目标关节: $TARGET（$TARGET_WHY）"
echo "prompt  : ${PROMPTS[*]}"
echo "重采    : $REPS"
echo "============================================================"

if [ "$DRY" = 1 ]; then
  echo
  echo "== 计划（--dry-run：不执行任何命令、不调用 Blender）"
  if [ "$AUTO_RIG" = 1 ]; then
    echo "  0) 探测骨架；没有可用骨架时自动绑定（kind=$RIG_KIND）→ $RIGS_HOME/${NAME}_auto/"
  else
    echo "  0) 自动绑定：关闭（--no-auto-rig）"
  fi
  echo "  1) $PY $TOOLS/inspect_rig.py --input <当前资产> --json $TMP/inspect.json --no-bones"
  echo "  2) 骨数 > $TARGET 时：$PY $TOOLS/simplify_rig.py --input <当前资产> --max-joints $TARGET --report $TMP/simplify.report.json [--mode mixamo|keep|drop]"
  echo "  3) (cd $UNIMATE_HOME && $PY -m data_process.rig_preprocess run --input <当前资产> --output_dir $RIGS_HOME/$NAME --name $NAME --no_review)"
  echo "  4) bash $UM_SCRIPTS/unimate-sample.sh --asset $RIGS_HOME/$NAME --prompt ${PROMPTS[*]} --num_repetitions $REPS --output_dir $OUT_SAMPLES"
  echo "  5) bash $UM_SCRIPTS/unimate-animate.sh $OUT_SAMPLES"
  exit 0
fi

# ---------------- 0. 没有骨骼就自动绑定 ----------------
if [ "$AUTO_RIG" = 1 ]; then
  PROBE_ERR="$TMP/auto_rig_probe.log"
  PROBE_OUT=$("$PY" "$TOOLS/auto_rig.py" --input "$INPUT" --check-only 2>"$PROBE_ERR" | tail -1)
  case "$PROBE_OUT" in
    mesh_only|unskinned_skeleton*)
      AUTO_OUT="$RIGS_HOME/${NAME}_auto"
      echo
      echo "== [0/5] 自动绑定（${PROBE_OUT}，kind=$RIG_KIND）"
      RIG_LOG="$TMP/auto_rig.log"
      if ! "$PY" "$TOOLS/auto_rig.py" --input "$INPUT" --kind "$RIG_KIND" --out "$AUTO_OUT" --name "$NAME" > "$RIG_LOG" 2>&1; then
        tail -20 "$RIG_LOG" >&2
        echo "自动绑定失败，停止。日志：$RIG_LOG" >&2
        exit 6
      fi
      tail -4 "$RIG_LOG"
      NEW_INPUT=$(grep -E '^AUTO_RIG_OUTPUT:' "$RIG_LOG" | tail -1 | sed 's/^AUTO_RIG_OUTPUT:[[:space:]]*//')
      if [ -z "$NEW_INPUT" ] || [ ! -f "$NEW_INPUT" ]; then
        echo "自动绑定完成但读不到输出文件（$RIG_LOG）" >&2
        exit 6
      fi
      INPUT="$NEW_INPUT"
      echo "  绑定产物: $INPUT"
      ;;
    skeleton*)
      echo
      echo "== [0/5] 自动绑定：跳过（已有可用骨架：${PROBE_OUT#skeleton }）"
      ;;
    multi_skeleton*)
      echo "输入有多个 armature（${PROBE_OUT#multi_skeleton } 根骨），UniMate 要求单骨架；请先合并或删除多余骨架再跑。" >&2
      exit 2
      ;;
    *)
      echo "自动绑定探测失败或输出看不懂：$PROBE_OUT" >&2
      sed -n '1,8p' "$PROBE_ERR" >&2
      echo "请单独跑 $PY $TOOLS/auto_rig.py --input $INPUT --check-only 排查" >&2
      exit 6
      ;;
  esac
else
  echo
  echo "== [0/5] 自动绑定：跳过（--no-auto-rig）"
fi

# ---------------- 1. 体检 ----------------
echo
echo "== [1/5] 体检"
INSPECT_JSON=$TMP/inspect.json
INSPECT_LOG=$TMP/inspect.log
rm -f "$INSPECT_JSON"
if ! "$PY" "$TOOLS/inspect_rig.py" --input "$INPUT" --json "$INSPECT_JSON" --no-bones > "$INSPECT_LOG" 2>&1; then
  grep -vE "User property type|^FBX version" "$INSPECT_LOG" | tail -20 >&2
  echo "体检失败，停止。日志：$INSPECT_LOG" >&2
  exit 4
fi
grep -vE "User property type|^FBX version" "$INSPECT_LOG"
# 体检失败就停：过去这里回落成 -1 继续跑，最后报一个和根因无关的错（纪律：禁止静默失败）
if ! BONES=$("$PY" -c "import json;print(json.load(open('$INSPECT_JSON'))['bone_count'])" 2>&1); then
  echo "体检失败：读不到关节数（$INSPECT_JSON）。先看上面的报错，或单独跑：" >&2
  echo "  bash pipelines/unimate/scripts/unimate-inspect.sh --input $INPUT" >&2
  exit 4
fi
echo "  关节数: $BONES（目标 $TARGET）"

# 人体专用权重只吃 Mixamo 22 关节。不是 Mixamo 绑定就早点说清楚，
# 否则会一路走到"精简"步骤才报"这不是标准 Mixamo 绑定"，用户还得自己猜怎么办。
if printf '%s' "$EXP_DIR" | grep -qi mixamo; then
  if ! "$PY" -c "
import json, sys
bones = {b['name'].split(':')[-1] for b in json.load(open('$INSPECT_JSON'))['bones']}
core = {'Hips','Spine','Spine1','Spine2','Neck','Head',
        'LeftShoulder','LeftArm','LeftForeArm','LeftHand',
        'RightShoulder','RightArm','RightForeArm','RightHand',
        'LeftUpLeg','LeftLeg','LeftFoot','LeftToeBase',
        'RightUpLeg','RightLeg','RightFoot','RightToeBase'}
missing = sorted(core - bones)
print('缺:', ', '.join(missing) if missing else '(无)')
sys.exit(0 if not missing else 1)
" >/dev/null 2>&1; then
    echo >&2
    echo "这个资产不是 Mixamo 22 关节绑定（骨数 $BONES，缺核心骨），人体专用权重用不了。" >&2
    echo "它大概率是四足/动物/机器人，请改用通用权重：" >&2
    echo "  bash pipelines/unimate/scripts/unimate-pipeline.sh --input <同一个资产> --exp-dir models/unimate_uniml3d_f60_v3 ..." >&2
    exit 3
  fi
fi
[ "$STOP_AFTER" = "inspect" ] && { echo; echo "已停止在体检步骤"; exit 0; }

# ---------------- 2. 精简（只在超标时） ----------------
CURRENT_ASSET="$INPUT"
if [ "$BONES" -gt 0 ] && [ "$BONES" -le "$TARGET" ]; then
  echo
  echo "== [2/5] 精简：跳过（$BONES 根 <= $TARGET）"
else
  echo
  echo "== [2/5] 精简：$BONES 根 > $TARGET，需要精简（$TARGET_WHY）"
  SIM_ARGS=("$TOOLS/simplify_rig.py" --input "$INPUT" --max-joints "$TARGET" --report "$TMP/simplify.report.json")
  if [ ${#DROPS[@]} -gt 0 ]; then
    SIM_ARGS+=(--mode drop); for d in "${DROPS[@]}"; do SIM_ARGS+=(--drop "$d"); done
  elif [ ${#KEEPS[@]} -gt 0 ]; then
    SIM_ARGS+=(--mode keep); for k in "${KEEPS[@]}"; do SIM_ARGS+=(--keep "$k"); done
  else
    SIM_ARGS+=(--mode mixamo)
  fi
  rm -f "$TMP/simplify.report.json"
  SIM_LOG=$TMP/simplify.log
  if ! "$PY" "${SIM_ARGS[@]}" > "$SIM_LOG" 2>&1; then
    grep -vE "User property type|WARNING: Animation target|^FBX version" "$SIM_LOG" | tail -20 >&2
    echo "精简失败，停止。日志：$SIM_LOG" >&2
    exit 5
  fi
  grep -vE "User property type|WARNING: Animation target|^FBX version" "$SIM_LOG"
  if ! CURRENT_ASSET=$("$PY" -c "import json;print(json.load(open('$TMP/simplify.report.json'))['outputs'][0])" 2>&1); then
    echo "精简后读不到输出文件（$TMP/simplify.report.json），停止。" >&2
    exit 5
  fi
  [ -n "$CURRENT_ASSET" ] || { echo "精简没有产出文件，停止" >&2; exit 5; }
  echo "  精简后: $CURRENT_ASSET"
  [ "$STOP_AFTER" = "simplify" ] && { echo; echo "已停止在精简步骤"; exit 0; }
fi

# ---------------- 3. rig_preprocess ----------------
echo
echo "== [3/5] rig_preprocess（打标签 / 烘 canonical）"
RIG_DIR="$RIGS_HOME/$NAME"
if [ -f "$RIG_DIR/cond.npy" ] && [ "$FORCE" = 0 ]; then
  echo "  跳过：$RIG_DIR/cond.npy 已存在（要重做加 --force）"
else
  mkdir -p "$(dirname "$RIG_DIR")"
  RIG_PRE_LOG=$TMP/rig_preprocess.log
  if ! ( cd "$UNIMATE_HOME" && "$PY" -m data_process.rig_preprocess run \
      --input "$CURRENT_ASSET" --output_dir "$RIG_DIR" --name "$NAME" --no_review ) > "$RIG_PRE_LOG" 2>&1; then
    grep -vE "User property type|WARNING: Animation target|^FBX version|Processing objects" "$RIG_PRE_LOG" | tail -20 >&2
    echo "rig_preprocess 失败，停止。日志：$RIG_PRE_LOG" >&2
    exit 7
  fi
  grep -vE "User property type|WARNING: Animation target|^FBX version|Processing objects" "$RIG_PRE_LOG" | tail -6
  if [ ! -f "$RIG_DIR/cond.npy" ] || [ ! -f "$RIG_DIR/summary.json" ]; then
    echo "rig_preprocess 没有产出 cond.npy / summary.json（$RIG_DIR），停止。" >&2
    exit 7
  fi
fi
if [ -f "$RIG_DIR/summary.json" ]; then
  "$PY" -c "
import json
d = json.load(open('$RIG_DIR/summary.json'))
f = d.get('model_joint_limit', {}).get('fits')
print('  关节 %s  朝向对 %s  fits=%s' % (d.get('n_joints'), d.get('face_pair',{}).get('source'), f))
print('  看 preview.png：人要站直、面朝 +Z' if f else '  警告：fits=false')
" 2>/dev/null || true
fi
[ "$STOP_AFTER" = "rig" ] && { echo; echo "已停止在 rig 步骤"; exit 0; }

# ---------------- 4. 采样 ----------------
echo
echo "== [4/5] 采样（${#PROMPTS[@]} 个 prompt x $REPS 次）"
SAMPLE_LOG=$TMP/sample.log
if ! bash "$UM_SCRIPTS/unimate-sample.sh" --asset "$RIG_DIR" \
    --prompt "${PROMPTS[@]}" --num_repetitions "$REPS" --output_dir "$OUT_SAMPLES" > "$SAMPLE_LOG" 2>&1; then
  tail -20 "$SAMPLE_LOG" >&2
  echo "采样失败，停止。日志：$SAMPLE_LOG" >&2
  exit 8
fi
tail -4 "$SAMPLE_LOG"
if [ ! -d "$OUT_SAMPLES/motions" ] || [ -z "$(ls -A "$OUT_SAMPLES/motions" 2>/dev/null)" ]; then
  echo "采样没有产出 motions/*.npy（$OUT_SAMPLES），停止。" >&2
  exit 8
fi
[ "$STOP_AFTER" = "sample" ] && { echo; echo "已停止在采样步骤"; exit 0; }

# ---------------- 5. 导出 ----------------
echo
echo "== [5/5] 导出 GLB / FBX"
ANIMATE_LOG=$TMP/animate.log
if ! bash "$UM_SCRIPTS/unimate-animate.sh" "$OUT_SAMPLES" > "$ANIMATE_LOG" 2>&1; then
  tail -20 "$ANIMATE_LOG" >&2
  echo "导出失败，停止。日志：$ANIMATE_LOG" >&2
  exit 9
fi
tail -2 "$ANIMATE_LOG"

echo
echo "============================================================"
echo "产物："
echo "  canonical 资产: $RIG_DIR/$NAME.glb"
echo "  动作特征      : $OUT_SAMPLES/motions/*.npy"
echo "  带动画 FBX    : $OUT_SAMPLES/animated/*.fbx   <- Unity 用这个"
echo "  骨骼预览      : $OUT_SAMPLES/animations/*_fk.mp4"
echo ""
echo "循环化：bash $UM_SCRIPTS/unimate-loop.sh --samples $OUT_SAMPLES --name $NAME --rig $RIG_DIR/$NAME.glb"
echo "完成"
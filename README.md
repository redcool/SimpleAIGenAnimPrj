# AIGenAnimPrj

把 [UniMate](https://github.com/Friedrich-M/UniMate)（文本 → 任意骨架动作）做成一条可复用的动画产线：
**体检 → 精简 → 打标签 → 采样 → 循环化 → 导出 Unity 能吃的 FBX**。

本工程里其实有**两条平行的产线**，产物都汇总到 `outputs/`：

| 产线 | 输入 | 输出 | 命令入口 | 交付目录 |
|---|---|---|---|---|
| **A. UniMate（模型生成）** | 一段文字 prompt + 已绑定的角色 | 新动作（可循环） | `pipelines/unimate/scripts/*.sh` | `outputs/actions/<动作>/` |
| **B. 动作库接入** | 现成 FBX 片段（Mixamo 等） | 同一套角色的动作 | `unimate-import-clip.sh` | `outputs/actions/<动作>/` |
| **C. 动补（Motion2MixamoRig）** | 一段真人视频 / 一张照片 | Mixamo 骨架角色动画（含手指） | `Motion2MixamoRig/tools/motion2mixamo_command.py` | `outputs/video_cap/<cap_*>/` |

动补这一条**不经过 UniMate**，它跑的是我们自己的 fork（见 `AGENTS.md` §11）；
两条产线的动作最后都会被 `core/action_index.py` 排进同一张索引表。

本工程**不修改 UniMate**，只把它当固定版本的依赖。所有对上游内部函数的调用都收在
`tools/unimate_api.py` 一个文件里，上游升级只改那一个文件。

## 三条铁律

1. UniMate 是**只读依赖**。要改它就去 fork，另开的补丁不放进这里。
2. **权重、产物、数据集都不入库**：`models/`、`outputs/`、`dataset/` 在 `.gitignore` 里，
   下载方式见 [AGENTS.md](AGENTS.md)。
3. 临时文件一律进 `tmp/`，删掉的文件进 `.trash/`，同名文件不覆盖（自动加 `_v2`）。

## 快速开始 A：UniMate（模型生成动作）

**前提：模型有骨架（armature + 蒙皮网格），或者只有网格也行。**
UniMate 本身不做自动绑骨；本工程在 `unimate-pipeline.sh` 体检前会检查骨骼，没有骨骼就自动绑定
（人形输出 Mixamo 22 标准骨名，四足 18 根；`--rig-kind auto`，`--no-auto-rig` 可关；已有骨架但没蒙皮也会重新绑，多个 armature 会报错要求先合并）。
自动绑定不支持的形体（鸟/蛇/多足等）仍用外部工具，见 [AGENTS.md](AGENTS.md) 第 5 节。

```bash
# 1. 配置（config.env 不入库）
cp config.example.env config.env
#    改两个依赖路径：UNIMATE_HOME / UNIMATE_PYTHON
#    权重和产物默认在本工程里：models/、outputs/

# 2. 按 AGENTS.md 第 2 节下载权重（约 2 GB），然后自检
bash setup.sh
bash pipelines/unimate/scripts/install_blender_shim.sh   # 一次性：让 UniMate 的 blender 调用走 bpy

# 3. 体检：关节数、是否绑定、有没有空权重顶点
bash pipelines/unimate/scripts/unimate-inspect.sh --input /path/to/model.fbx --no-bones
#    超限先精简（Mixamo 绑定用 --mode mixamo，其它骨架用 --drop 正则）
bash pipelines/unimate/scripts/unimate-simplify.sh --input /path/to/model.fbx --mode mixamo

# 4. 一条龙：[无骨骼自动绑定] -> 体检 -> 精简 -> 打标签 -> 采样 -> 导出
#    没有骨骼的网格（FBX/GLB）可直接给，自动绑定产物落 outputs/rig/<名>_auto/
bash pipelines/unimate/scripts/unimate-pipeline.sh --input /path/to/model.fbx --reps 3
#    单独只做绑定：bash pipelines/unimate/scripts/unimate-auto-rig.sh --input mesh.glb --kind auto
#    四足/动物/机器人（非 Mixamo 22 关节人体）要换成通用权重：
#    ... --exp-dir models/unimate_uniml3d_f60_v3

# 5. 循环化 + 打包 Unity
bash pipelines/unimate/scripts/unimate-loop.sh --samples <采样目录> --name <资产名> --rig <资产.glb>
```

Windows 上通过 WSL 调：

```powershell
wsl -e bash /mnt/h/..../AIGenAnimPrj/pipelines/unimate/scripts/unimate-pipeline.sh --input "..."
```

## 快速开始 B：动补（真人视频 → Mixamo 动作）

**前提**：`assets/` 里已有 `body_models/smplx/SMPLX_NEUTRAL.npz`、`body_models/mano/MANO_RIGHT.pkl`、
`mixamo/<角色>.fbx`，以及一段单人在画面内的视频（许可与下载见 `AGENTS.md` §11.2）。

```powershell
# 解释器只有一个：动补专用的 venv（不在引用库目录里）
$py = 'H:\aiworks\motionPrj\AIGenAnimPrj\.venv_m2mr\Scripts\python.exe'
$t  = 'H:\aiworks\motionPrj\AIGenAnimPrj\Motion2MixamoRig\tools'
Set-Location 'H:\aiworks\motionPrj\Motion2MixamoRig_fork'   # 工作仓（fork）

# 0. 体检：SMPL-X / MANO / 角色 / 素材 / 依赖
& $py "$t\motion2mixamo_command.py" doctor --detect-hands

# 1. 跑一条（--body-smooth 会自动做“抽取→平滑骨架→重跑”，推荐）
& $py "$t\motion2mixamo_command.py" run --video 'assets\video\test1_fingers.mp4' `
  --rig 'assets\mixamo\X_Bot.fbx' --device cuda --detect-hands `
  --distance 4.0 --person-height 1.70 --body-smooth 1.5 `
  --output-dir 'H:\aiworks\motionPrj\AIGenAnimPrj\outputs\video_cap\cap_test1'

# 2. 落地修正（上游只按脚骨估鞋底，实测 30~40% 的帧浮空/陷地）
& $py "$t\ground_character_on_floor.py" outputs\video_cap\cap_test1

# 3. 出 Unity 能吃的 FBX（65 骨）
& 'H:\Program Files\blender-5.2.0-windows-x64\blender.exe' -b --factory-startup `
  --python "$t\blender\export_character_fbx.py" -- `
  outputs\video_cap\cap_test1\mixamo_character_grounded.glb `
  outputs\video_cap\cap_test1\mixamo_character_grounded.fbx 30

# 4. 写契约 + 重建索引（和模型/库动作排进同一张表）
& $py core\action_meta.py --dir outputs\video_cap\cap_test1 --name cap_test1 `
  --source capture --rig X_Bot --origin 'test1_fingers.mp4' --not-in-place `
  --capture-run outputs\video_cap\cap_test1
& $py core\action_index.py
```

尺度怎么给（最容易出错的一步）：`--distance 4.0 --person-height 1.70` 会自动按
“像素身高”反推焦距；也可以直接 `--focal-pixels 1065`。**都不给**时上游按 ~43mm 等效估，
位移会虚高约一倍。

三个平滑旋钮（数字见 `AGENTS.md` §11.4）：`--body-smooth`（全身抖动，**需显式给**，推荐 1.5）、
`--foot-lock-smooth`（膝抖，默认 0.05）、`--foot-rotate-smooth`（脚掌扭转，默认 0.10）。

**脚部还不够稳**时可以换第二后端（可选，默认关闭）：`--set-extractor footmr`。
实测脚锁修正 4.4/15.4 cm（默认 GVHMR 是 6.9/18.9）；加 `--detect-hands` 也能出 HaMeR 手指；
需要 WSL 环境，步骤见 [`docs/动补操作手册.md`](docs/动补操作手册.md) §6.5。

跑完先看这两个文件：`diagnostics.json`（自穿插）和 `videos/compare.mp4`（四宫格对照）。
详细参数、批量、双机位融合、排错见 [docs/动补操作手册.md](docs/动补操作手册.md)。
## 目录

按能力分目录（v1.0.5.0 起，详见 `docs/目录重构说明.md`）：

```
AIGenAnimPrj/
├── core/              跨来源共用：env.sh、pipeline_config、action_meta、action_index
├── pipelines/
│   └── unimate/       UniMate 抽卡与库片段接入（scripts/ 入口 + tools/ 实现）
├── Motion2MixamoRig/  动补模块：自研工具 + config（编码在这里）
├── scripts/  tools/   兼容层：老命令仍可用，只转发并打印弃用提示
├── assets/            ★ 素材与受许可模型/权重（不入库）：video/ image/ mixamo/ body_models/ weights/
├── .venv_m2mr/        ★ 动补专用 venv（不入库，7 GB）
├── models/            ★ UniMate 权重（不入库）
├── outputs/           ★ rig / samples / actions / video_cap（不入库）
├── dataset/           ★ UniML3D 数据集（可选，不入库）
├── docs/              操作手册、产线规范、能力清单、重构说明
└── tmp/  .trash/      临时文件 / 回收站（不入库）
```

## 循环化：两条路线

模型生成的是固定 60 帧、起点随机的片段，首尾接不上，而且根节点在往前走。

| 动作类型 | 路线 | 实测接缝（1.0 = 和普通一步一样） |
|---|---|---|
| 走 / 跑（有周期） | `make_loop.py`：起点 + 周期一起搜，切出来 | 0.62 ~ 1.10 |
| 待机（本来没周期） | `loop_close.py`：钉末 2 帧，模型重算中间 | 1.36 ~ 2.21 |
| 都要 | `flatten_root.py`：拉平根位移，位移交给引擎 | — |

```bash
# 走/跑
bash pipelines/unimate/scripts/unimate-loop.sh --samples <dir> --name X_Bot --rig <rig.glb>

# 待机
bash pipelines/unimate/scripts/unimate-loop.sh --samples <dir> --name X_Bot --rig <rig.glb> --close
```

关键点：**循环起点不一定在第 0 帧**。只在第 0 帧找周期会漏掉一半的片段；
同时搜起点和周期、并且把「下一帧是否也接得上」算进代价，才能既接姿势又接速度。

## 环境要求

| 项 | 要求 | 说明 |
|---|---|---|
| Python | 3.10 | pip 的 `bpy` 只有 cp310 轮子 |
| bpy | 4.0.0 | Blender 作为 Python 模块，导出 GLB/FBX 用 |
| torch | 与本机 GPU 匹配 | RTX 5090 是 sm_120，需要 cu128（仓库默认的 cu124 跑不了） |
| 磁盘 | 权重约 2 GB | 通用 1.2 GB + 人体专用 0.73 GB |

网络注意（本机实测）：`download.pytorch.org` 不通时用镜像；HuggingFace 要设
`HF_HUB_DISABLE_XET=1`（xet 后端会挂住）；pip 太慢就换 `uv`。
细节见 `docs/快速上手.md`。

## 已知限制

**UniMate 产线**：

- 关节数上限 71（人体专用权重固定 22）。超了必须先精简。
- 动作是**原地**的，位移交给 CharacterController。
- 没有脚部 IK，脚底可能滑动。
- 循环只保证姿势和速度接得上，**不保证步态周期正确**。
- 关节标签靠规则 / LLM，异常绑定可能标错，必须看 `preview.png` 和 `REVIEW.md`。

**动补（m2mr）产线**：

- **单人**：多人入镜或人出画面会失败（预检会拦）。
- 输出固定 **30 fps**（源 60 fps 会被降采样）。
- 绝对位移取决于焦距：不给焦距/距离时世界尺度会虚高（见上）。
- **手指需要足够像素**：1080p 下离相机 4 m，手指只有约 6 px，HaMeR 只能给出抖动的手势；
  要评手指质量请拍 1.2–1.5 m。
- 落地与脚部稳定靠本工程的工具 + fork 补丁（`ground_character_on_floor.py`、
  `--foot-lock-smooth`、`--foot-rotate-smooth`），不是上游默认行为。

## 版本

见 `VERSION` 和 `CHANGELOG.md`。版本号规则：x.y 由人决定，z 大功能、w 小改动由 agent 维护。

## 许可与致谢

本工程代码 MIT（见 `LICENSE`）。

| 组件 | 许可 | 商用 |
|---|---|---|
| 本工程代码 | MIT | ✅ |
| [UniMate] 代码 / 权重 | MIT / **CC BY-NC 4.0** | 权重不可商用 |
| SMPL-X、MANO | 学术免费 | 商用需向 MPI 购买 |
| Mixamo 角色与动画 | Adobe 条款 | 可 |
| Ultralytics YOLO（2D 检测） | AGPL-3.0 | 需商业授权或开源 |
| **GVHMR（动补核心）** | **仅研究用途** | **无公开商用渠道，这是动补商用的唯一硬阻塞** |

动补产线要商用，必须先解决 GVHMR 的授权，或换可商用的单目动补方案；
UniMate 两条产线不受影响。训练数据另受 Mixamo / Objaverse / Truebones 各自条款约束。
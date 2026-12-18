# AGENTS.md —— 给在这个工程里干活的 agent 看

本工程把 [UniMate](https://github.com/Friedrich-M/UniMate) 包成一条动画产线。
读这个文件的人（或 agent）默认要动代码或跑流程，所以先讲清楚边界和数据在哪。

## 0. 三条边界

1. **不改 UniMate**。它是只读依赖，用 commit 锁定（见 `unimate_version.txt`）。
   真需要改模型或采样逻辑，去 fork，另开补丁，不要动这里的依赖。
2. **权重、产物、数据集都不入库**。`assets/`、`models/`、`outputs/`、`dataset/` 都在 `.gitignore` 里。
   素材、受许可模型(SMPL-X / MANO / Mixamo 角色 / 拍摄视频)与推理权重一律放 `assets/`；
   **运行用的 fork** 里 `assets/{video,image,mixamo,body_models}` 与 `weights/*` 都是指向它的
   junction(同一份文件,不是拷贝),所以**用户只需要操作 `AIGenAnimPrj/assets`**。
   交付物只写 `AIGenAnimPrj/outputs/`；动补入口没给 `--output-dir` 时会自动兜底到
   `outputs/video_cap/<名字>_<时间>`,不会写进引用库。
   它们体积大，下载方式见本文第 2、3 节。
3. **临时文件进 `tmp/`，删文件进 `.trash/`，同名不覆盖（加 `_v2`）**；版本号遵循
   `Agent工作纪律.md` 第 6 条：x.y 由人定，z（大功能）和 w（小改动）由 agent 维护，
   唯一来源是 `VERSION`。

## 1. 目录

按能力分目录（v1.0.5.0 起，细节见 `docs/目录重构说明.md`）：

```
AIGenAnimPrj/
├── core/              跨来源共用：env.sh、pipeline_config、action_meta、action_index
├── pipelines/
│   └── unimate/       UniMate 抽卡与库片段接入（scripts/ 入口 + tools/ 实现）
├── Motion2MixamoRig/  动补重定向（独立模块，保持原位）
├── scripts/  tools/   兼容层：老命令仍可用，只转发到新位置并打印弃用提示
├── assets/            ★ 素材与受许可模型(video/image/mixamo/body_models)，不入库（2026-11-12 定）
├── models/            ★ 权重，不入库          （本文第 2 节）
├── outputs/           ★ rig / samples / actions，不入库（本文第 4 节）
├── dataset/           ★ UniML3D 数据集，不入库，可选（本文第 3 节）
├── docs/  tmp/  .trash/
```

两个"UniMate"别混：`$UNIMATE_HOME` 指**外部只读仓库**，`pipelines/unimate/` 是**我们的封装**。

**动补只有一个工作仓：fork（2026-11-13 定，B 方案）**

| 层 | 在哪 | 规则 |
|---|---|---|
| 上游代码 | fork 的 `main` 分支 | 平时与 `upstream/main` 同点；**允许提交**，但功能改动优先走 `fix/*` |
| 我们的库补丁 | fork 的 `fix/*` 分支 | 只改必要文件、每处带开关、一次提交一件事 |
| 我们的自研工具 | `AIGenAnimPrj/Motion2MixamoRig/tools/` | 新功能全在这里，**不进 fork** |

配套约定：

- 工作仓 `H:\aiworks\motionPrj\Motion2MixamoRig_fork`（origin=我们的 fork，upstream=原作者）；
  原作者的本地克隆已退役到 `.trash`，**更新上游不需要它**。
- venv 在 `AIGenAnimPrj\.venv_m2mr`，editable 安装指向 fork。
- fork 的 `assets/*`、`weights/*` 是指向 `AIGenAnimPrj/assets` 的 junction，素材只有一份。
- `config.env` 的 `MOTION2MIXAMO_HOME` = fork；上游地址是 `config.py` 里的常量。
- **不要给原作者提 PR、不要往它的 main 推任何东西**；改动只推到 `redcool/Motion2MixamoRig`。
- 分支习惯:`fix/*` 放功能/修复;直接往 `main` 提交也行(**允许**)——只要提交信息写清主题。
  `main` 与上游偏离时,记得 `rebase upstream/main`,别让偏离越滚越大。
- 同步上游：`git -C Motion2MixamoRig_fork fetch upstream` →
  `git -C Motion2MixamoRig_fork rebase upstream/main`（在 fix/* 上）→ 重跑冒烟。
- 想在纯净上游上复现问题：`git checkout upstream/main --detach`，或 `git stash` 后在 `main` 上试。

## 2. 下载权重（必做）

两个权重都发布在 HuggingFace 的 `Linzhan/UniMate`（model repo）：

| 目录 | 用途 | 关节 | 大小 | 需要的文件 |
|---|---|---|---|---|
| `models/unimate_mixamo_f60_v2` | 人体专用，**推荐** | 固定 22 | 约 730 MB | config.json、dataset_stats.npy、checkpoints/checkpoint_step_120000.pt |
| `models/unimate_uniml3d_f60_v3` | 通用，任意骨架 | 5~70 | 约 1.2 GB | config.json、dataset_stats.npy、checkpoints/checkpoint_step_150000.pt |
| `models/unimate_truebones_f60_v2` | **动物专用** | 5~85 | 约 730 MB | config.json、dataset_stats.npy、checkpoints/checkpoint_step_80000.pt |

### 用 Python（推荐，可控）

```bash
export HF_HUB_DISABLE_XET=1     # 必须：xet 后端在不少网络下会挂住，表现为"缓存 0 字节"

python - <<'EOF'
from huggingface_hub import snapshot_download

# 人体专用
snapshot_download("Linzhan/UniMate", repo_type="model", local_dir="models",
    allow_patterns=["unimate_mixamo_f60_v2/config.json",
                    "unimate_mixamo_f60_v2/dataset_stats.npy",
                    "unimate_mixamo_f60_v2/checkpoints/checkpoint_step_120000.pt"])

# 通用
snapshot_download("Linzhan/UniMate", repo_type="model", local_dir="models",
    allow_patterns=["unimate_uniml3d_f60_v3/config.json",
                    "unimate_uniml3d_f60_v3/dataset_stats.npy",
                    "unimate_uniml3d_f60_v3/checkpoints/checkpoint_step_150000.pt"])
EOF
```

### 用 hf 命令行

```bash
hf download Linzhan/UniMate --repo-type model --local-dir models \
    --include "unimate_mixamo_f60_v2/*.json" --include "unimate_mixamo_f60_v2/*.npy" \
    --include "unimate_mixamo_f60_v2/checkpoints/checkpoint_step_120000.pt"
```

### 三个坑

- **别下整个模型目录**。`unimate_mixamo_f60_v2/checkpoints/` 里有 13 个历史 checkpoint，
  每个约 765 MB，全下要 10 GB。只要最新的那一个。
- **必须带 `config.json` 和 `dataset_stats.npy`**。前者定义模型结构，后者是归一化统计，
  缺任何一个 sampler 都起不来。
- **网络慢**（实测国内约 1 MB/s）：可设 `HF_ENDPOINT=https://hf-mirror.com` 换镜像；
  下完核对：`du -sh models/*` 应接近上表体积。

### 校验下载结果

```bash
ls models/unimate_mixamo_f60_v2/checkpoints/checkpoint_step_120000.pt   # 必须存在
bash setup.sh                                                          # 6 项依赖 + 版本检查
```

### 动补（m2mr）的权重是另一套

动补不读 `models/`，它在 `assets/weights/` 下自动下载 GvHMR / ViTPose / YOLO / HaMeR
（约 7.9 GB）。HaMeR 那 6 GB 建议手动抓，见 **§11.2 与 §11.6**。

## 3. 下载 UniML3D 数据集（可选）

只有两种情况需要：① 想用训练集的 caption 当 prompt 参考；② 想训练或做数据侧对比。
**日常生成动作不需要它。**

```bash
# 只要 caption（很小，写 prompt 时查用例）
hf download Linzhan/UniML3D --repo-type dataset --local-dir dataset \
    --include "features/*/captions*.json"

# 训练用的特征（几十 GB；README 给的完整下载见上游仓库）
hf download Linzhan/UniML3D --repo-type dataset --local-dir dataset \
    --include "features/*" --exclude "features/*/videos/*" --exclude "features/*/tpose/*"
```

全量约 88 GB。下载后目录是 `dataset/features/<dataset>/`，
其中 `captions*.json` 就是官方 prompt 的写法来源（`"An object ..."` 句式）。

## 4. 采样产物：自己生成，不用下载

`outputs/` 里的东西都是本地跑出来的，换机器要重跑，不要指望下载：

```
outputs/
├── rig/<资产名>/          rig_preprocess 产物：cond.npy、<资产名>.glb、preview.png、summary.json
│   └── motions/           （用 --save_clips 才有）资产自带的片段，供插帧/编辑用
└── samples/<批次>/
    ├── motions/*.npy      模型生成的 12 维动作特征（每帧 J×12）
    ├── animations/*.mp4   骨骼预览视频（--only_save_motion 可跳过）
    ├── animated/*.glb     ★ 带动画的网格，Unity 用这个（另有 .fbx）
    ├── manifest.json      这批用了哪个权重、哪个资产、什么 prompt
    └── captions.json      文件名 → prompt 的对照
```

想复刻别人的结果，靠的是 `manifest.json` 里的 `exp_dir / cond_path / prompt / cfg_scale`，
不是下载产物。注意 manifest 里存的是**绝对路径**，换机器后这些路径会失效，
需要重新采样（或者在 manifest 里改路径再跑 `unimate-animate.sh`）。

## 5. 资产从哪来：没有骨架会自动绑定

**UniMate 本身不做自动绑定**（输入要 armature + 蒙皮网格，输出只有动作）。但本工程会在
`unimate-pipeline.sh` 体检之前检查有没有骨骼：没有骨骼的网格（FBX/GLB）先跑自动绑定，
再继续体检/打标签/采样（有骨架但没蒙皮也会重新绑；多个 armature 会报错要求先合并）。
人形输出 **Mixamo 22 标准骨名**（人体专用权重可直接用），四足 18 根；
类型 `auto` 按底部脚团数判断（2 团人形、3+ 团四足）。`--no-auto-rig` 可关、`--rig-kind` 可指定。
自动绑定不支持的形体（鸟/蛇/多足等）仍先在外部工具里绑定，再回到本工程。

### 5.1 rig_preprocess 不是「自动绑骨」

名字容易误会。它做四件事，没有一件是生成骨架：

| 步骤 | 做 | 不做 |
|---|---|---|
| 1 Export | 读入你的骨架，剪掉不带动画的辅助骨 | 不生成骨 |
| 2 Annotate | 把**已有**骨头映射到标签词表、选朝向对 | 不改骨名与层级 |
| 3 Features | 算 T-pose / 层级 / 拓扑，写 `cond.npy` | 不算蒙皮权重 |
| 4 Bake | 把网格与骨架烘到 canonical 帧（站地、朝 +Z） | 不改绑定拓扑 |

第 2 步默认停下来等 review（`REVIEW.md`、`annotation_preview.png`）。
标签或朝向错了整段动作就废——所以它不是全自动的。

### 5.2 四条硬条件

| 条件 | 怎么查 | 不过怎么办 |
|---|---|---|
| 关节数 5~70（模型吃 ≤71；truebones 权重到 85） | `unimate-inspect.sh` 的「关节数」 | `unimate-simplify.sh` |
| 单 armature（一个文件一套骨架） | inspect 输出的 armature 列表 | 先合并或删掉多余骨架 |
| 关节能映射到标签词表 | `REVIEW.md` 里 flagged 的骨头 | 手改 `annotation.json` 的 `label` |
| 朝向对可判定（两关节水平分开） | `annotation_preview.png` 的绿箭头 | `--face_r` / `--face_l` 手动指定 |

### 5.3 哪些形体支持

训练数据覆盖 bipedal（两足）、quadrupedal（四足）、avian（鸟）、marine（水生）、
insectoid（虫）、serpentine（蛇）、articulated rigid objects（带关节的刚体物件）。

| 权重 | 关节 | 说明 |
|---|---|---|
| `unimate_uniml3d_f60_v3` | 5–70 | 通用，推荐 |
| `unimate_mixamo_f60_v2` | 22 固定 | 只吃 Mixamo 22 关节人体 |
| `unimate_truebones_f60_v2` | 5–85 | 动物专用，能吃到 85 关节（唯一不支持 Dragon） |

实测过的四个：X Bot 65→22（两足）、Eagle 51（鸟）、shark 16（鱼）、unitree_go2 18（四足机器人）。

容易翻车的情况：比例极端、密集骨架（全套手指 + 表情）、部件语义模糊（抽象雕塑）、
rest pose 躺倒或倒置（加 `--rest_rotation x180` 摆正）、训练里稀有的体形。

### 5.4 外部绑定工具

| 工具 | 适合 | 出来之后怎么接 |
|---|---|---|
| Mixamo 自动绑定（免费） | 人形首选 | 65 关节 → `--mode mixamo` 削到 22 |
| Blender Rigify | 人形，可定制 | 骨名不固定 → `--mode keep/drop` 指定正则 |
| AccuRig / Meshy / Tripo | 人形、四足 | 视工具输出，先跑 `unimate-inspect.sh` 看关节数 |
| 手工绑定 | 蛇、虫、花等特殊体形 | 目前没有可靠的全自动方案 |

**自动绑定（已接入 `unimate-pipeline.sh` 第 0 步）**：
- 通用入口：`bash pipelines/unimate/scripts/unimate-auto-rig.sh --input <网格.fbx|glb> [--kind auto|humanoid|quadruped] [--out <目录>]`
  （Python：`pipelines/unimate/tools/auto_rig.py`）。`--check-only` 探测状态：`skeleton N`（单骨架且已蒙皮，跳过）/
  `mesh_only`（无骨架，自动绑定）/ `unskinned_skeleton N`（有骨架没蒙皮，也重新绑定）/ `multi_skeleton N`（管线报错要求先合并）。
  已有可用骨架默认跳过，`--force` 重绑。Blender 按 `--blender` > `AUTO_RIG_BLENDER` > `BLENDER` > PATH 的 `blender`
  > 当前 Python 同目录的 blender（UniMate 环境的 bpy shim）顺序找；WSL 下直接用 shim。
- 实现在 `tools/blender/auto_rig.py`：网格 → 量腿/臂/脚簇 + 比例模板（`--kind auto`）→ 权重
  （侧别按左右成对骨头量出的侧轴定，不假设世界 X；腿髋水平距离门控 + 沿边 18 轮平滑；热扩散失败或补点后都走平滑）
  → 闸门（无权重顶点 / 权重和偏差 / 影响数 ≤4 / 死骨 / 逐骨 30° 拉伸）→ `<名>_rigged.glb` + `<名>_rig_report.json`
  （报告含 `weight_method`、`dropped_meshes` 等），输出默认 `outputs/rig/<名字>_auto/`。
- 人形骨架是 Mixamo 22 标准骨名（`Hips, Spine, Spine1, Spine2, Neck, Head, LeftShoulder..LeftHand, LeftUpLeg..LeftToeBase` + 右侧）；
  T-pose 时手臂按肩高带横向展开量出（X_Bot 实测），垂臂时用比例模板；腿按脚簇定位。四足 18 根（root/spine/chest/neck/head/tail + 4×3 腿骨），
  左右/前后按前方符号（最高 15% 顶点判头）与左右轴定，不假设坐标轴。
- 阈值 p99≤1.30、max≤3.50（按 alpaca 参考绑定 2.27/9.51 校准）；核心脚本闸门不过返回非零（包装器与管线都会停）；
  包装器调用 Blender 带 `--python-exit-code 1`，旧报告会先删除、绝不把上次结果当成功。
- 2026-12-18 实测（`--kind auto`，审核修复权重侧轴/方向/闸门后）：
  · X_Bot.fbx（T-pose，有旧骨架 65→重绑 22）：humanoid，p99 1.04 / max 1.98（nearest-bone-smooth）
  · 网格版 X_Bot（无骨架）：humanoid，p99 1.05 / max 1.46（heat+patch，补点后平滑）
  · alpaca.glb：quadruped，p99 1.08 / max 2.95；Dog_001_character.fbx：quadruped，p99 1.03 / max 1.25（heat+patch）
- 管线实测（WSL / UniMate bpy 4.0）：`--input tmp/meshonly_xbot.glb --name test_auto_xbot --stop-after rig`
  → 自动绑定 22 根 Mixamo 名 → 体检通过（无权重顶点 0，Icosphere 辅助对象不再计入）→ rig_preprocess `fits=True`；
  `meshonly_alpaca.glb` 走默认 mixamo 权重会提前报「不是 Mixamo 22 关节绑定（骨数 18）」并要求换通用权重；
  加 `--exp-dir models/unimate_uniml3d_f60_v3 --stop-after rig` → 18 根、`fits=True`。
  `--dry-run` 现在只打印计划、不调用 Blender；各阶段失败（体检/精简/rig_preprocess/采样/导出）都会报错退出，不再静默成功。
- 观感材料：合成步态 MP4 在 `outputs/rig/auto_rig_test/{alpaca,X_Bot,Dog_001}_gait.mp4`
  （`tools/blender/auto_rig_gait_check.py` 已支持 Mixamo 骨名与四足对角同相；`auto_rig_preview_mp4.py` 录制）；**观感仍待用户确认**。
- 已知边界：只支持人形/四足；T-pose/垂臂按高度带的横向展宽自动选（A-pose 可能落垂臂模板）；
  人形默认假设面朝 -Y、左手 +X（旋转过的资产可能左右/朝向错，需先摆正）；人形腿/脚位置来自脚簇，骨架是代理级别（无手指/表情）；
  四足前后端用最高 15% 顶点（头）判前。
- 路线与实测记录见 [`docs/自动绑定路线评估.md`](docs/自动绑定路线评估.md)。

**四足特别提醒**：前腿按手臂标签（`Shoulder` / `Upper Arm` / `Forearm` / `Hand`），
后腿按腿标签（`Thigh` / `Shin` / `Foot` / `Toe`），朝向对仍取左右大腿。
完整规范在 UniMate 的 `data_process/rig_preprocess/AGENTS.md`，改标签前先读它。

### 5.5 四足检查清单（实测数据）

拿两个四足验过：一个机器人（`unitree_go2`，骨头是 `FR_hip` / `RL_calf` 这类编码名），
一个动物（Khronos glTF 示例的 Fox，骨头是 `b_RightUpperArm_06` / `b_LeftLeg01_015`）。

**标签质量**（`--annotate rule`，不走 LLM）：

| 资产 | 关节 | 结果 |
|---|---|---|
| unitree_go2 | 18 | 17/18 与官方标注一致；唯一分歧是根骨 `Body` vs `Root`，两个都是合法词 |
| Fox | 24 → 22 | 22 个标签全部来自 template 匹配（training rig 同构），0 个 flag |

**两处要人工确认**（两个资产都出现了）：

1. **朝向对**。规范首选左右大腿，但规则标注在 Go2 上选了前髋（官方标注自己也带告警），
   在 Fox 上选了前肢上臂（`source=upper arm`）。左右轴是对的，能用；
   但如果动作明显朝侧面走，用 `--face_r` / `--face_l` 显式指定**后腿大腿**。
2. **脚趾没拆开**。Fox 的 `b_LeftFoot01_017` 与 `b_LeftFoot02_018` 都被标成 `Left Foot`。
   规范里更合适的是 `Foot` + `Toe`。影响不大，但会丢一点踝部细节。

**权重必须换成通用版**。默认配置是人体专用（22 关节固定），四足会被判成"不是 Mixamo 绑定"。
v1.0.0.5 起管线会直接说清楚并退出，提示这样跑：

```bash
bash pipelines/unimate/scripts/unimate-pipeline.sh --input fox.glb --exp-dir models/unimate_uniml3d_f60_v3
```

**动作质量先用数字看，再决定要不要看视频**：

```bash
python pipelines/unimate/tools/gait_report.py --samples outputs/samples/Fox
```

输出四条腿的竖直摆幅 + 两两相位相关系数，并给一句判定：

| 判定 | 含义 |
|---|---|
| 对角同相 + 左右反相 | 小跑 / 快走，正常 |
| 前后各自同相 | 袭步 / 跳跃式，跑动正常 |
| 相位很弱 | 不像成型步态，多采几条挑 |
| 有腿几乎不动 / 几乎不动 | 这条废了，换一条 |

Fox 实测 4 条（2 prompt × 2 reps）：walk 一条是「对角同相 +0.59 / 左右 -0.78」的成型步态，
另一条整体强度只有 0.006（废条）；run 两条都是袭步（左右 +0.95 / +0.61）。
结论：**四足同样要按 `--reps` 多采、按指标挑**，不要指望第一条就能用。

### 5.5.1 动物骨架的实测边界

| 资产 | 关节 | 动作 | 结果 |
|---|---|---|---|
| Khronos Fox | 22（标准四足骨名） | walk/run | **出过成型步态**（对角同相 +0.59 / 左右 -0.78） |
| alpaca（用户提供） | 43（耳朵×3、脖子×5、带 IK 控制骨） | run/trot/gallop | **四腿同相 +0.93~1.00 = 整体弹跳**，换动物专用权重也一样 |
| alpaca | 43 | 待机 | 可用（幅度 0.004，符合待机） |

**Unity Store 动物包合格用**（Chicken / Deer / Dog / Horse / Kitty / Pinguin / Tiger，
20~45 关节、单 armature、蒙皮 1/1、骨名规范、自带动画）：规则标签 **0 个 flag**，
全部由骨名匹配。Dog 实测 `run` 4 条里有 1 条是成型袭步（左右 +0.94），
其余 3 条相位真实交替（后腿对 -0.73/-0.75，不是整体弹跳），待机幅度 0.0013 正确。
唯一注意：前腿被标成 `Left Front Thigh/Shin/Foot`（机器人式命名），
若步态看着别扭，可手工改成手臂链（Shoulder / Upper Arm / Forearm）。

结论：**骨架越接近训练里的标准四足（骨名干净、20~30 关节），步态越容易成型**；
耳朵/脖子一大串、带 IK 控制骨的复杂骨架，模型容易退化成整体起伏。
两条应对：① 换库里的四足步态；② 简化骨架（去掉耳朵/尾巴末节这类不参与步态的骨头）再跑。

### 5.6 模型做不出的动作：整圈翻转

实测：所有生成动作里根骨相对首帧的最大偏转只有 **26°**，旋转轴永远是竖直方向。
也就是说根节点旋转通道是"朝向"（偏航），训练数据里没有俯仰/侧倾翻转。

结论：**360° 前滚翻、后空翻、侧翻这类动作，模型生成不出来**，换 prompt 也没用
（试过 forward roll / combat roll / rolls on the ground / rolls and stands up 四种说法，
累计转角只有 9°~126°）。

补救有两条路，按实测效果排：

1. **用动作库（推荐）** —— 见 5.8。Mixamo 的 `Sprinting Forward Roll` 接到 X Bot 后实测：
   根骨累计 484°、主轴横向、四肢动作幅度 49.9%（相对骨架）—— 真翻滚。
2. **程序补旋转**（`add_root_spin.py`）—— 只适合**刚体**（车轮、滚筒、螺旋桨）或者
   基础片段本身四肢动作就很足的情况。实测把"贴地不动"的生成片段补一圈，
   四肢动作只有 **7.4%**，观感是"躺着被转一圈"，不能当翻滚用。

判断一段动画够不够好，用 `tools/verify_anim.py`：它**分开量**
整体翻转（根骨累计转角 + 主轴）和四肢动作（在根骨坐标系里的位置变化）。
只有两者都够才是真翻滚 —— 这一条是踩坑补上的：只看转角会把
"整体转一圈但姿势不动"判成合格。

### 5.7 动作能不能做：先查分布

模型只做训练分布内的动作。判定依据是 caption 占比（13,769 条统计，见
docs/动作能力清单.md）：

| caption 里的占比 | 判断 | 做法 |
|---|---|---|
| > 5% | 分布中心 | 直接用 |
| 1% ~ 5% | 学过但稀有 | `--reps 6` 以上 + 指标挑（gait_report / roll_check / 循环报告） |
| < 1% | 边缘 | 暴力多采，同时准备替代方案 |
| 查不到 | 没学过 | 别在 prompt 上耗，走替代方案 |

自查：`python pipelines/unimate/tools/caption_stats.py --meta tmp/meta --grep <动作词>`
（元数据几 MB，不用下 88 GB 数据集）。

**循环点怎么定**（v1.0.4.3 起，v1.0.5.6 调整）：**四足按脚、两足按姿态** ——
四条腿才用四肢末端轨迹（两个接触点太容易碰巧对上，上身可能拧着：
实测人形按脚时旋转接缝从 0.75 劣化到 1.4）；两条腿退回按全身旋转，结果与历史一致。
四足的规则是：
在整段里找两帧"几只脚几乎相同"，前一帧当起点、后一帧当终点
（`make_loop.py --basis feet`，四足默认走这条）。判"像不像"用的是**脚的行程比例**
（`--foot-tolerance 0.12`），不是绝对距离，否则大小体型不能用同一套阈值。
脚几乎不动时（待机）自动不切周期，避免切成几帧的假循环。
报告里的 `foot_seam_ratio` 是接缝处脚差了几倍正常步长 —— **≤1.1 才算能用**，
1.4 以上会在循环处看得见一顿。

已知的结构性边界：**整圈翻转不可表达**（根朝向由关节位置水平投影算出，只含偏航；
根骨旋转又被朝向顶替）。翻滚在数据里有 191 条也生成不出来——走动作库（5.8），
或者只在刚体场合用 `add_root_spin.py`（5.6）。

### 5.8 外部动作库接入（模型做不到时的第一选择）

库里有的动作，直接用；模型做不到的动作大多属于这一类（翻滚、攀爬、受击倒地）。

一条命令（片段与角色同一套骨架时）：

```bash
bash pipelines/unimate/scripts/unimate-import-clip.sh \
    --clip "Arts/Sprinting Forward Roll.fbx" \
    --rig outputs/rig/X_Bot --name X_Bot \
    --out outputs/samples/roll_lib_test
```

内部走四步：

1. `simplify_rig.py --mode mixamo` 把片段骨架削到目标关节数；
2. `rig_preprocess --save_clips` 把片段转成 UniMate 特征 npz；
3. `remap_motion_joints.py` 按骨名把关节顺序对齐到角色
   （同一套骨架不同导出，左右兄弟骨顺序可能相反，UniMate 会报
   "joint order is not the motion's"）；
4. 用角色的 cond + `run_animate_motion.sh` 驱动导出 GLB/FBX。

实测：Mixamo 的 `Sprinting Forward Roll`（36 帧）接到 X Bot 上，
根骨累计转角 484°、主轴横向、髋部 0.135~0.843 —— 是真正的翻滚。
两个版本（库 vs 模型+程序补）在 `outputs/samples/roll_compare/` 可以直接对比。

## 6. 从零到出片

资产可以是已绑定的 armature+蒙皮，也可以是**只有网格的 FBX/GLB**：`unimate-pipeline.sh` 会先自动绑定（见 §5.4）；不想自动绑定加 `--no-auto-rig`，或先用 `unimate-auto-rig.sh` 单独绑。

```bash
cp config.example.env config.env      # 填 UNIMATE_HOME / UNIMATE_PYTHON
bash setup.sh                          # 依赖自检
bash pipelines/unimate/scripts/install_blender_shim.sh   # 一次性：让 UniMate 的 blender 调用走 bpy

# 0. （可选）先单独体检，避免跑完管线才发现关节不对
bash pipelines/unimate/scripts/unimate-inspect.sh --input /path/to/model.fbx --no-bones
#    超了先精简：Mixamo 绑定用 --mode mixamo，其它骨架用 --drop 正则
bash pipelines/unimate/scripts/unimate-simplify.sh --input /path/to/model.fbx --mode mixamo

# 1. 一条龙：体检 -> 精简（超标才跑）-> 打标签 -> 采样 -> 导出
bash pipelines/unimate/scripts/unimate-pipeline.sh --input /path/to/model.fbx --reps 3

# 2. 循环化 + 打包 Unity
bash pipelines/unimate/scripts/unimate-loop.sh --samples outputs/samples/<资产名> --name <资产名> \
    --rig outputs/rig/<资产名>/<资产名>.glb
```


## 7. 硬约束（踩过坑的）

| 约束 | 原因 / 后果 |
|---|---|
| Python 必须是 **3.10** | pip 的 `bpy` 只有 cp310 轮子，装不上就没有 GLB/FBX 导出 |
| torch 必须匹配 GPU | RTX 5090 是 sm_120，默认 cu124 会报 no kernel image，用 `env/requirements.cu128.txt` |
| 关节 ≤ 71（人体专用固定 22） | 超了 sampler 直接不吃；先跑 `unimate-simplify.sh` |
| 必须有 `blender` 命令 | UniMate 的导出脚本写死调用它；没有装 Blender 就用 shim |
| 模型吃的是**标签**不是骨名 | 标签错 = 动作错；每个资产都要看 `preview.png` 和 `REVIEW.md` |
| 动作是原地（in-place） | 位移交给引擎；不要期待根位移 |
| **资产要有骨架，或交给管线自动绑定** | 人形/四足可自动绑定（§5.4）；鸟/蛇/多足等自动绑定不支持，仍需外部绑定（第 5 节） |

## 8. 排错速查

| 现象 | 原因 | 处理 |
|---|---|---|
| `Fetching N files` 卡住、缓存 0 字节 | xet 后端 | `export HF_HUB_DISABLE_XET=1` |
| `No config.json in ...` | 权重只下了 .pt | 补 `config.json` 和 `dataset_stats.npy` |
| `blender: command not found` | 没装 shim | `bash pipelines/unimate/scripts/install_blender_shim.sh` |
| `fits=false` | 关节超 71 | 先精简 |
| 生成的动作"抖"或"不像" | prompt 风格不对 / cfg 太低 | 照 `An object ...` 句式；`--cfg_scale 5~7` |
| 循环处一跳 | 周期没找对 | 走 `unimate-loop.sh`；四足看 `loop_report.json` 的 `foot_seam_ratio`（>1.4 就是脚没接上，换一条） |

## 9. 两条产线与输出契约

**来源优先级（硬规则）**：先试模型，做不出/做不好再走库。库动作是候选，不是默认。
交付必须标来源（`action.json` 的 `source` / `origin`），索引表能直接看出来。

动作来源只有两类，**都要在 `AIGenAnimPrj` 里落成同一种产物**：

| 产线 | 命令 | 适用 |
|---|---|---|
| A 模型生成 | `unimate-pipeline.sh` → `unimate-loop.sh` | 训练分布内（≥1% caption 占比） |
| B 动作库接入 | `unimate-import-clip.sh` | 分布外、库里有的（翻滚/攀爬/受击） |

每个动作目录都要有 `action.json`（`core/action_meta.py` 写）：
记 `source`（model/library）、`origin`（prompt 或片段名）、`loopable`、`in_place`、`qa`。
**照着做事就打开 `docs/操作手册.md`**（五个场景：新角色出整套动作 / 补单条库动作 /
批量补库 / 盘点索引 / 判断该不该走库）。

完整规范（决策流程、命名、闸门、Unity 约定）见 `docs/动作产线规范.md`；
哪些动作该从库补、优先级怎么排，见 `docs/待补动作清单.md`。

动作目录：**`outputs/actions/<动作>/` 是交付物**（每个含 `action.json`），
`outputs/samples/` 只是采样中间产物。动补交付落 `outputs/video_cap/<cap_*>/ `。

**输出必须报路（2026-11-13 定）**：每一次运行都要把最终输出路径打印一次，
用户据此直接去取；动补入口对"显式给的"和"兜底生成的"都会打印 `输出目录 …`。
新写的工具照此办理——跑完不报路，等于让用户去猜。

**循环动作一律出两版**（用户 2026-11-04 定）：`anim/` 是程序处理过的循环版，
`full/` 是**未处理的完整序列**（Tiger/Horse 的 walk/run 是 160 帧 3 段串接）
外加 `cycle_candidates.txt` 列出候选循环点（帧号 + 脚差）。
人工发现循环不对时，按清单帧号在完整序列里自己切。
出这两版用一条命令（内部会挑片、拉平、写清单、写 action.json）：

```bash
bash pipelines/unimate/scripts/unimate-pack.sh \
    --samples outputs/samples/Dog_001 --loop-dir <循环化产物> \
    --name Dog_001 --out outputs/actions/Dog_001_pack
```

清单随时可重生成：`python pipelines/unimate/tools/cycle_candidates.py --samples <目录> --top 12`。

批量接入 + 索引：

```bash
bash pipelines/unimate/scripts/unimate-import-batch.sh --clips Arts/mixamo/rolls \
    --rig outputs/rig/X_Bot --name X_Bot --expect roll --prefix act_
python core/action_index.py
```

## 10. 改动本工程时

- 改完先跑 **冒烟测试**：`bash tests/smoke.sh`（UniMate 解释器实测 68 项通过，约 10 秒；动补相关节会 skip）。
  动了 `Motion2MixamoRig/` 再补跑一遍 m2mr 侧：
  `AIGenAnimPrj\.venv_m2mr\Scripts\python.exe tests/smoke.py`（111 项，含第 7/8/9 节动补、ExMR、FootMR、手部/面部与自动绑定工具断言）。
  再跑 `AIGenAnimPrj\.venv_m2mr\Scripts\python.exe tests/slow.py`（8 项指标基线：腿抖/足扭/切换顿挫/
  手指/穿模/落地，不跑推理；加 `--face-run <面捕目录>` 另 4 项面部；数字漂了就说明改动有副作用，见 §11.7）。
  覆盖：关节识别、循环检测（合成周期数据）、静止保护、切循环语义、模块边界、
  动作契约字段、动作索引重名、工具可导入。
- 再跑 `bash -n`（脚本）和 `python -m py_compile`（工具）。
- 版本号只有一个来源 `VERSION`；工具里要版本就读 `pipeline_config.version()`，
  不许写死字面量（审核时抓到两处写死的，已修）。
- 失败要吵：读不到中间产物就 `exit` + 说明原因，不许回落默认值继续跑
  （`unimate-pipeline.sh` 的体检分支是范例）。
- 对上游的调用只允许出现在 `pipelines/unimate/tools/unimate_api.py`；其它文件不许 `import unimate`。
- 改循环算法去 `cycle_search.py`（找哪段），改切法去 `loop_cut.py`（怎么切），
  `make_loop.py` 只是编排层，不要往里加算法。
- 端到端回归：拿 `Arts/X Bot.fbx` 跑一次 `unimate-loop.sh`，接缝倍数应与上次一致
  （走/跑 0.6~1.3，待机走 `--close` 后 1.4~2.2）。
- **提交前先 `git status`**：只 `git add` 自己改过的文件（写显式路径，不用 `-A`）。
  这个仓库有多个会话并行改动，`-A` 会把别人未完成的改动一起提交（已经发生过两次）。
  看到不属于自己的改动就停下来问。
- 动作契约（`source` 允许值、必填字段、`loop_mode`）唯一出处是
  `core/action_schema.py`；加来源/加字段只改那里，工具与文档跟着走。
- 提交信息格式：`type: 一句话说明，vX.Y.Z.W`（type 用 feat/fix/refactor/test/docs/chore），
  版本号与 `VERSION` 一致；一次提交只做一件事。

### 版本号规则（原文照抄 `docsRules/Agent工作纪律.md` 第 6 条）

`x.y.z.w` 四段：

| 段 | 谁改 | 什么时候动 |
|---|---|---|
| `x` 世代版本 | **人手** | 换一代 |
| `y` 大版本 | **人手** | 跨阶段 |
| `z` 大功能版本 | 一版人手操作，之后 agent 可操作 | **该版本承诺的功能清单全部完成并有验证**才升 |
| `w` 小版本 | agent | CRUD 级改动（修 bug、补文档、调参数） |

**`z` 的判定**：承诺的功能清单没完成前，**不升 z，只升 w**。
例：`0.0.1` 的功能还没完结，期间所有修正与新增都记 `0.0.1.2` / `0.0.1.3`；功能完结后才到 `0.0.2`。

落到本工程的执行方式：`CHANGELOG.md` 里每个 z 版本对应一个**功能清单**；
清单条目没打完之前，提交只把 `w` 加一，并在提交信息里说明这是清单里的哪一条。

### 工程纪律（外部规则，原文在别处）

本工程的编码与协作纪律来自 `H:\ai_works\SimpleMcpServer\docsRules\`：
`Agent工作纪律.md`（流程、版本号、夜班、目录卫生）与 `Agent代码工程纪律.md`（架构、命名、日志、红线）。
**动补 fork 的落地写法在 fork 自己的 `AGENTS.md` 末节**（那边是英文上游代码，注释保持英文），
本工程自己的代码一律：类型注解、`logging` 不用 `print`、中文注释说明「为什么」、一函数一件事。
夜班（22:00–10:00 自主决策）要留的记录放 `docs/夜班/`（模板见那里的 `README.md`）。

## 11. 动补产线（m2mr）—— 新用户从这里开始

> 一句话：**一段真人视频 → Mixamo 骨架角色动画（GLB + FBX）**，带手指、落地修正、脚部稳定与穿模报告。
> 这条产线与 UniMate 平行，产物也汇总到 `outputs/`，但**交付目录是 `outputs/video_cap/`**。

### 11.1 两个仓库：只有一个在工作

| 角色 | 位置 | 规则 |
|---|---|---|
| **工作仓（我们跑的就是它）** | `H:\aiworks\motionPrj\Motion2MixamoRig_fork` | `main` ≈ 上游；我们的补丁在 `fix/*` 分支 |
| 上游（只在 git remote 里） | `upstream` = https://github.com/MaxLiu22/Motion2MixamoRig | 不本地克隆、不提 PR、不推它的 main |

- 原作者的本地克隆已退役到 `.trash`；**更新上游不需要它**：
  `git -C Motion2MixamoRig_fork fetch upstream` → `git rebase upstream/main`（在 `fix/*` 上）→ 重跑冒烟。
- venv 在 **`H:\aiworks\motionPrj\AIGenAnimPrj\.venv_m2mr`**（不在引用库目录里），
  editable 安装指向 fork。**所有动补命令都用这个解释器**，不要用系统 python。
- fork 里 `assets/{video,image,mixamo,body_models}` 与 `weights/*` 都是指向
  `AIGenAnimPrj/assets` 的 junction —— **素材只有一份，用户只操作 `AIGenAnimPrj/assets`**。

### 11.2 必须先备好的文件（许可受限，用户提供）

| 文件 | 放到 | 来源 |
|---|---|---|
| `SMPLX_NEUTRAL.npz` | `assets/body_models/smplx/` | https://smpl-x.is.tue.mpg.de/ （注册后下载完整包，**瘦身版会缺 hands/lmk 字段**） |
| `MANO_RIGHT.pkl`（+LEFT） | `assets/body_models/mano/` | https://mano.is.tue.mpg.de/ 的 `mano_v1_2.zip` |
| `X_Bot.fbx` 等 Mixamo 角色 | `assets/mixamo/` | https://www.mixamo.com/ |
| 拍摄视频 / 图片 | `assets/video/`、`assets/image/` | 单人、全身在画面内 |

推理权重（GvHMR / ViTPose / YOLO / HaMeR，约 7.9 GB）在 `assets/weights/`，
首次运行自动下载；**HaMeR 那 6 GB 建议手动抓**（见 11.6）。

### 11.3 一条命令跑通（含平滑，推荐起点）

```powershell
$py = 'H:\aiworks\motionPrj\AIGenAnimPrj\.venv_m2mr\Scripts\python.exe'
$t  = 'H:\aiworks\motionPrj\AIGenAnimPrj\Motion2MixamoRig\tools'
Set-Location 'H:\aiworks\motionPrj\Motion2MixamoRig_fork'

# 先体检：SMPL-X / MANO / 角色 / 素材 / 依赖
& $py "$t\motion2mixamo_command.py" doctor --detect-hands

# 跑一条：给距离（4m/1.7m）就自动反推焦距；也可以直接给 --focal-pixels
& $py "$t\motion2mixamo_command.py" run --video 'assets\video\test1_fingers.mp4' `
  --rig 'assets\mixamo\X_Bot.fbx' --device cuda --detect-hands `
  --distance 4.0 --person-height 1.70 --body-smooth 1.5 `
  --output-dir 'H:\aiworks\motionPrj\AIGenAnimPrj\outputs\video_cap\cap_test1'
```

跑完会打印 `输出目录 …`；接着做落地 + 出 FBX + 写契约 + 重建索引：

```powershell
& $py "$t\ground_character_on_floor.py" outputs\video_cap\cap_test1
& 'H:\Program Files\blender-5.2.0-windows-x64\blender.exe' -b --factory-startup `
  --python "$t\blender\export_character_fbx.py" -- `
  outputs\video_cap\cap_test1\mixamo_character_grounded.glb `
  outputs\video_cap\cap_test1\mixamo_character_grounded.fbx 30
& $py core\action_meta.py --dir outputs\video_cap\cap_test1 --name cap_test1 `
  --source capture --rig X_Bot --origin 'test1_fingers.mp4' --not-in-place `
  --capture-run outputs\video_cap\cap_test1
& $py core\action_index.py
```

### 11.4 四个旋钮（三个有默认值，一般不用改）

| 旋钮 | 默认 | 治什么 | 实测（test1_fingers, 366 帧） |
|---|---|---|---|
| `--body-smooth <帧>` | 无默认，需显式给（推荐 1.5） | 全身抖动：一步完成“抽取→平滑骨架→重跑” | 腿 0.53→0.19 °/帧² |
| `--foot-lock-smooth <秒>` | 0.05 | 脚锁 IK 追噪声 → 膝盖抖 | 腿 −42% |
| `--foot-rotate-smooth <秒>` | 0.10 | 着地时脚掌绕前掌“扭转” | 足偏航 1.34→0.00 °/帧 |
| `--foot-blend <秒>` | 0.25 | 着地/离地那一下的“顿”（脚被猛地钉住） | 切换帧脚位移 29.7→21.5mm（−27%），平稳段不变 |

后三个从 `Motion2MixamoRig/config.env` 读默认值（`MOTION2MIXAMO_FOOT_LOCK_SMOOTH`、
`_FOOT_ROTATE_SMOOTH`、`_FOOT_BLEND`），入口自动补成命令行参数，显式传参则覆盖；
`--body-smooth` 是**显式开关**（它会多跑一遍管线，所以不默认打开），
只有手动两步模式才会用到 `MOTION2MIXAMO_SMOOTH_SIGMA`。

### 11.5 其它常用命令

| 场景 | 命令要点 |
|---|---|
| 只换角色、不重跑抽取 | `run --skeleton outputs/.../skeleton_motion.npz --rig ...` |
| 批量 + 质检门禁 | `tools/run_batch_captures.py --videos assets/video --distance 4.0`（报告落 `<out>/_batch_reports/`） |
| 双机位融合 | `tools/fuse_camera_views.py out.npz cam1/skeleton_motion.npz cam2/...` |
| 版本对比 | `tools/plot_trajectory_compare.py`、`tools/make_comparison_video.py` |
| 静止图 | `run --image assets/image/x.jpg` |

参数总表、配方、排错：`docs/动补操作手册.md`（比本节更细）。

### 11.6 排错速查（都踩过）

| 现象 | 原因 | 处理 |
|---|---|---|
| `body model not found` | 先 import 了 gvhmr 再导出路径 | 用本工程入口跑（它先 `export_gvhmr_env`） |
| `CERTIFICATE_VERIFY_FAILED` | python 的 urllib 没有 CA 包 | 入口已自动设 `SSL_CERT_FILE` 到 certifi；手动跑库内命令时自己设 |
| HaMeR 权重“卡住不动” | 库里边下边解、无进度无超时 | 用 `tools/fetch_hamer_weights.py`（可续传，只留 2 个文件） |
| 手指几乎不动 | 人离相机太远（1080p 下手指 6px） | 用 `--distance` 正确反推焦距；拍 1.2–1.5 m 近景 |
| 位移比实际大/小 | 没给焦距或距离 | `--focal-pixels` 或 `--distance`；两者都给时焦距优先 |
| 轮到哪一步报错看不懂 | 中间产物缺失 | 看 `run.json` / `diagnostics.json`；`diagnose <run>` 可重算 |

### 11.7 测试（改完必跑）

```powershell
$py tests\smoke.py        # 111 项，含第 7 节动补 + 第 8/9 节 ExMR、FootMR、手部/面部/自动绑定工具断言，约 10 秒
$py tests\slow.py         # 8 项指标基线（腿抖/足扭/切换顿挫/手指/穿模/落地），不跑推理
$py tests\slow.py --run outputs\video_cap\lab_footmr_test1_hands --face-run <面捕目录>   # 另测 4 项面部指标
bash tests/smoke.sh        # UniMate 侧实测 68 项通过；动补那节会 [skip]
```

`tests/slow.py` 是**回归红线**（8 项）：腿抖 ≤0.30 °/帧²、足部偏航/横滚 ≤0.15 °/帧、
着地切换脚位移 ≤30mm、手指行程 ≥300°、自穿插 ≤5% 且 ≤3cm、不被地面穿透。数字漂了就是改坏了。
`--face-run` 另加 4 项面部：覆盖率≥50%、系数无 NaN 且在 0~1（含 `face_arkit.npy` 51 列检查）、
有效帧抖动 p99≤0.15、有效帧活动幅度≥0.02（只在检出脸的帧上算）。

### 11.8 产物与契约

```
outputs/video_cap/<cap_*>/
├── mixamo_character.glb / _grounded.glb   # glTF（Blender / Unity 都能读）
├── mixamo_character_grounded.fbx          # Unity 用这个（65 骨）
├── mixamo_rotations.npz / skeleton_motion.npz
├── diagnostics.json                       # 自穿插报告
├── videos/{compare,mixamo_character,…}.mp4
├── _extract/                              # --body-smooth 时的第一段抽取
└── action.json                            # 契约：source=capture, qa.check=motion_capture
```

契约唯一出处是 `core/action_schema.py`；`action_index.py` 会把它和模型/库的动作排在同一张表里。

### 11.9 第二后端：FootMR（首选，无 gated 权重）／ExMR（暂缓）

动补默认走 GVHMR。要更好的**脚部与脚接触**时，用 **FootMR**（3DV 2026，ExMR 的脚部那半边）：
它只需要公开权重（GVHMR checkpoints + FootMR ckpt + YOLO，可选 Sapiens），**没有任何 gated 模型**。
手指：加 `--detect-hands` 时，runner 会把 FootMR 预处理出的 2D 位姿（`preprocess/vitpose.pt`、`preprocess/bbx.pt`）复制到 hands cache，自动接 HaMeR（实测 test1_fingers 左 362 / 右 365 帧有手）。

**ExMR 暂缓**：它把手部也做了（HandMR），但强依赖 Meta 的 **SAM 3D Body**（gated）；
连带的后果不只是我们自己等审批——**别人用我们的库也要去申请**，这是分发层面的硬伤。
代码已经写好并测过（`extractors/exmr.py`，默认关闭），等哪天 gated 不再是障碍再启用。

**为什么能做进来**：`motion2mixamorig/extractors/base.py` 定义了 `MotionExtractor` 协议
(输出 24 个 SMPL 关节、Y-up、米、连续世界系)，两个后端都往这个契约里映射；
手指是 MANO 约定，直接复用已有的 `hand_retarget`。所以**加后端 = 加一个映射模块**。

| 项 | FootMR（首选） | ExMR（暂缓） |
|---|---|---|
| 代码 | `extractors/footmr.py` | `extractors/exmr.py` |
| 开关 | `M2MR_FOOTMR_REPO` + `M2MR_FOOTMR_PYTHON` | `M2MR_EXMR_REPO` + `M2MR_EXMR_PYTHON` |
| 其它 | `_STATIC`(1=静态机位)、`_SAPIENS`(1=用 Sapiens)、`_F_MM`(焦距mm)、`_POSTPROC`(0=关后处理)、`_RUNNER`(不渲染的运行器) | `_MODE`、`_STATIC`、`_SNAP` |
| gated 权重 | **没有**（GVHMR ckpt + 它自己的 ckpt + YOLO，全公开） | **SAM 3D Body（Meta，人工审批）** |
| 输入产物 | `hmr4d_results.pt`(`smpl_params_global`) | `results.npz`(76 关节) |
| 脚接触 | 优先取模型里的 contact；没有就按**世界速度**推（静止=着地） | `static_conf_logits[:, :4]` → sigmoid |
| 手指 | HaMeR（`--detect-hands`；runner 准备 cache 后自动跑，实测可用） | 它自带 HandMR（`hand_pose` 45 → 复用 `hand_retarget`） |

启用 FootMR（**只有人能做安装这一步**）：

1. 在 WSL2 里克隆 FootMR 并按它的 `docs/INSTALL.md` 建环境（需要 pytorch3d，Windows 原生很难装）；
2. 下它的 `footmr_checkpoint.ckpt`（作者学校网盘）+ GVHMR checkpoints + YOLO，放进 `inputs/checkpoints/`；
3. `config.env` 写 `M2MR_FOOTMR_REPO` / `M2MR_FOOTMR_PYTHON`；
4. `doctor --set-extractor footmr` 看两项（checkout、checkpoints；`--detect-hands` 还会查 HaMeR）；
5. `config.env` 再写 `M2MR_FOOTMR_RUNNER=…/Motion2MixamoRig/tools/footmr_runner.py`：
   官方 demo 会顺带渲染预览，而渲染要 **SMPL**（与 SMPL-X 是两份注册文件）；我们只要动作，
   这个运行器复用它的预处理与推理、跳过渲染，**不用再申请 SMPL**。
6. `run --set-extractor footmr --video … --rig … --detect-hands`，产物与 GVHMR 完全同构。

### 11.9.1 实测（test1_fingers 366 帧，WSL2 + RTX 5090；手指 2026-12-16 补齐）

| 指标 | GVHMR（我们的 v3） | **FootMR** |
|---|---|---|
| 脚锁修正 均值 / 最大 | 6.9 cm / 18.9 cm | **4.4 cm / 15.4 cm** |
| 脚锁需要挪髋的帧 | 27 帧 | **0 帧** |
| 提取耗时 | 抽取 213 s + 复跑 17 s | 预处理 62 s + 推理 ~40 s |
| 手指 | HaMeR（`--detect-hands`） | **HaMeR**（左 362/366、右 365/366 帧；手部 34 s） |

脚部结论：**FootMR 的接触与轨迹明显更稳**——同样素材，修正量更小，且完全不需要靠挪髋去够。

**手指（M2，已打通）**：FootMR 的 2D 位姿在 `preprocess/vitpose.pt` 与 `preprocess/bbx.pt`，
HaMeR 要的正是这两个文件放在 hands cache 的 `preprocess/` 下（早先误放到 cache 根，导致「找不到 bbx.pt」）。
runner 的 `--hands-cache` 现在按 HaMeR 的布局复制，`--detect-hands` 时自动接 HaMeR；
若没有 runner（手拿不到缓存）则降级为只出身体+脚并打印提示。
「FootMR + HaMeR」整跑 `tests/slow.py`：腿抖 0.225°/帧²、足偏航/横滚 0.000、切换 17.20 mm、
手指行程 751°、自穿插 0 帧 —— **7 项通过**（落地项因缺 `*_grounded.glb` 跳过）。

**环境坑（都踩过）**：torch 必须 cu128（它的 requirements 钉 2.3+cu121，5090 跑不了）；
pytorch3d 用 CPU 版即可（模型路径只用 `pytorch3d.transforms`）；`yacs`/`pycolmap`/`wis3d`/
`transforms3d`/`av==13` 需要单独装（WSL 里 pypi 不通时，在 Windows 下载 wheel 再装）；
`wis3d` 用空壳顶掉，避免拖进 cherrypy 依赖链；torch≥2.6 的 `weights_only` 默认值要放宽。

**contact 字段已对齐**（2026-12-11）：它的六通道静态 logits 在 `net_outputs/static_conf_logits`，
形状 `(1, frames, 6)`；适配器取前四通道 + `squeeze` + sigmoid，正是脚锁要的 (F,4)。
字段缺失时回退「按世界速度推」，这条路径在冒烟里用合成数据测过（静止脚 0.84、移动脚 0）。

### 11.10 手部与面部（面捕、双手、契约标记、回归；计划见 docs/手部与面部开发计划.md）

计划与进度见 [`docs/手部与面部开发计划.md`](docs/手部与面部开发计划.md)（M1–M5 均已完成）。

**面部（可用）**：`Motion2MixamoRig/tools/face_capture.py`，依赖 `mediapipe`（`.venv_m2mr`）+
`assets/weights/mediapipe/face_landmarker.task`（缺则自动下载）。输出：`face_blendshapes.npy/csv`、
`face_arkit.npy/csv/txt`（ARKit 标准名；MediaPipe 实际 51 个，缺 `tongueOut`）、`face_landmarks.npy`（478 点）、
`face_head_pose.npy`、`face_presence.npy`、`meta.json`；默认输出 `outputs/video_cap/<视频名>_face/`。
```powershell
& $py Motion2MixamoRig\tools\face_capture.py --video assets\video\<片段>.mp4
```
注意：现有素材 `test1_fingers` / `test1` / `punch` 里没有可检测的脸（抽样 0/11 帧），要用有脸的片段验证。
整段无脸时按已知的 52 个 MediaPipe 类别名补零（CSV 列数正常），`face_arkit` 始终 51 列（缺 tongueOut）；ARKit 导出按名字对齐固定列序。

**手部（可用，M3）**：`Motion2MixamoRig/tools/hand_capture.py`，依赖 `hand_landmarker.task`（自动下载）。
MediaPipe Hand Landmarker（Apache 2.0）每帧双手 21 点 + 像素框；`--hamer`/`--skeleton` 时用这些框跑 HaMeR 得
MANO 手指（或写进 `skeleton_motion.npz`）。默认按非镜像视频交换左右（MediaPipe 假定自拍镜像）；自拍素材加 `--mirrored`。
```powershell
& $py Motion2MixamoRig\tools\hand_capture.py --video assets\video\<片段>.mp4 [--hamer] [--skeleton <skeleton_motion.npz>]
```
输出：`hand_landmarks.npy` (F,2,21,3)、`hand_world_landmarks.npy`、`hand_boxes.npy`、`hand_presence.npy`、
`hand_scores.npy`、可选 `hand_pose.npy`/`hand_valid.npy`、`meta.json`；默认 `outputs/video_cap/<视频名>_hands/`。
实测：合成双手片段 48/48 帧双手检出，HaMeR 48/48 左/右；`--skeleton` 写入 `hand_pose`/`hand_valid` 成功。
现有素材 `test1_fingers`/`test1` 的 MediaPipe 手检出 0，`punch` 抽样 3/13 帧 —— 第一人称真实素材仍待补测。
审核修复：左右标签冲突/未知时按分数落空槽（不再丢手）；整段无手时 `--hamer/--skeleton` 跳过并不覆盖骨架；
第二遍读视频提前结束会报错不写手指；MediaPipe 模型下载抽到 `mediapipe_model.py` 原子写入；fps 非正/NaN 兜底 30。

**契约（M4）**：`core/action_schema.py` 增加可选对象 `hands` / `face`（必须带非空 `model` 字符串）；
`core/action_meta.py` 增加 `--hands-model` 与 `--face-run`：`--capture-run` 的 `skeleton_motion.npz` 有
`hand_valid` 时自动写 `hands`（model/左/右帧数；显式 `--hands-model` 优先），`--face-run` 的 `meta.json`
自动写 `face`（model/帧数/检出比/blendshape 数）；显式 `--face-run` 缺 `meta.json` 会报错退出，
自动查找还会按 `run.json` 的源视频名找 `<视频名>_face/`，skeleton 数据损坏不再静默吞掉。

**回归（M5）**：`tests/smoke.py` 当时 106 项全绿（现 111 项）；`tests/slow.py --face-run <面捕目录>` 新增 4 项面部阈值
（覆盖率≥50%、无 NaN 且在 0~1、抖动 p99≤0.15、活动幅度≥0.02）。

**不采用 ViDiHand2**（仓库/HF 未声明许可，且是 5B 扩散模型）；WiLoR 为备选未接入。
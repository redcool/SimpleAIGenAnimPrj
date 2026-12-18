# 变更记录

版本号规则（见 Agent工作纪律.md 第 6 条）：
x 世代版本（人手）、y 大版本（人手）、z 大功能（agent 可动）、w 小改动（agent 可动）。

## 1.0.7.25

代码审核（使用者体验 / 架构 / 健壮性 / 可维护性）与修复：自动绑定、UniMate 管线、手部面部、契约、测试与文档。

**自动绑定 / 管线**
- 四足兜底权重侧别改为从左右成对骨头量侧轴（不再假设世界 X；此前前向沿 X 的四足会把前后半身分错侧）；
  四足 `detect_legs`/`quadrant_legs` 左右也按前方向量定；四足比例模板兜底按 `box["axis"]` 正确解包前后/横向。
- `unimate-pipeline.sh`：体检/精简/rig_preprocess/采样/导出全部检查退出码并落日志，失败报错退出（4/5/7/8/9），
  核对必要产物、精简前删旧报告；`--dry-run` 只打印五步计划（不调用 Blender、不写文件）；
  `--rig-kind` 取值校验；探测 stderr 写 `tmp/<名字>/auto_rig_probe.log` 并显示；只支持单骨架且已蒙皮才跳过，
  未蒙皮骨架会重新绑、多 armature 报错要求先合并。
- Mixamo 22 骨校验原来只在 `BONES > 22` 时执行（18 骨四足会漏过），现在只要用 mixamo 权重就校验核心骨名。
- `tools/blender/auto_rig.py`：闸门不过返回非零；闸门补上权重和偏差 ≤1e-3 与 `dead_bones` 为空；
  报告记录 `dropped_meshes`；`probe`/import 过滤 glTF 导入器的 Icosphere 骨骼显示球（custom_shape）；
  `import_mesh` 返回被丢道具名（修复删对象后再取 name 的 ReferenceError）；四足模板注释 20→18 关节。
- 包装器 `pipelines/unimate/tools/auto_rig.py`：Blender 加 `--python-exit-code 1`、UTF-8 解码（errors=replace）、
  运行前删除旧报告、失败也打印闸门与报告、去掉重复日志前缀、只在通过后输出 `AUTO_RIG_OUTPUT`；
  `--check-only` 输出 `skeleton N / mesh_only / unskinned_skeleton N / multi_skeleton N`；Windows 同目录也找 `blender`（无扩展名）。
- `inspect_rig.py`：过滤 custom_shape 辅助对象；无权重顶点只统计已蒙皮网格（不再误报 Icosphere 42 个）。
- `auto_rig_gait_check.py`：支持 Mixamo 骨名（原来大写导致匹配不到，X_Bot 步态变成全 1.000）与四足对角同相，
  兼容无 `--` 的 shim 调用；重新生成 `outputs/rig/auto_rig_test/` 的 rig/gait/MP4。

**手部 / 面部 / 契约**
- `face_capture.py`：整段无脸时 CSV 表头补齐 52 个 MediaPipe 类别名（原表头仅 frame、行 52 列），`face_arkit.*`
  无脸/有脸都固定 51 列并按名字对齐（不再误用 52 个 ARKit 名含 tongueOut）；fps 非正/NaN 兜底 30；
  校验 blendshape 列数；视频打不开时不先下载模型；`--num-faces` 帮助写明只取第一张脸。
- `hand_capture.py`：左右标签冲突/未知时按分数落空槽（不再丢手）；整段无手时 `--hamer/--skeleton` 跳过并警告，
  不覆盖骨架；第二遍读视频提前结束报错不写手指；`--num-hands >= 1`；fps 兜底；不再 import fork 私有 `_blank_pose`。
- 新增 `Motion2MixamoRig/tools/mediapipe_model.py`：两个工具共用模型下载（`.part` 原子替换、大小校验、先校视频）。
- `action_schema.py`：`hands/face` 必须带非空 `model`；`action_meta.py`：显式 `--hands-model` 优先、
  `hands`/`hand_valid` 形状与读取错误不再吞、显式 `--face-run` 缺 meta 报错、自动查找增加按 `run.json` 源视频名找
  `<stem>_face`、读取 `meta.json` 的 `model_name`、`_scalar_text` 处理 np 字节串。
- `tests/slow.py`：面部指标只在检出帧上算（有效帧不足 3 帧 skip）、范围容差 `[0,1+1e-4]`、同时校验 `face_arkit.npy`。

**测试与文档**
- `tests/smoke.py`：更新 ARKit 按名对齐断言 + 新增「契约要求 hands/face 带 model」→ **111 项全绿**（UniMate 环境 68 项通过）。
- 文档同步：AGENTS §5/§5.4/§10/§11.7/§11.10、README、操作手册（场景 A 第 0 步 + 断言数）、动补手册 §6.6、
  动作产线规范、第一版封版说明、手部与面部开发计划（52/51 列、Live Link 未实现、§7.6 审核修复）、路线评估 §9.11/§9.12。

## 1.0.7.24

自动绑定做成通用工具，并接入 UniMate 管线：输入没有骨骼时先自动绑定再生成动作。

- 通用入口：`pipelines/unimate/scripts/unimate-auto-rig.sh` + `pipelines/unimate/tools/auto_rig.py`
  （自动找 Blender：`--blender` / AUTO_RIG_BLENDER / PATH / 同目录 shim；`--check-only` 探测骨架；
  已有骨架默认跳过、`--force` 重绑；输出 `outputs/rig/<名字>_auto/<名字>_rigged.glb` + 报告）。
- 核心 `tools/blender/auto_rig.py`：新增 `--kind auto`（底部 2 团脚=人形、3+ 团=四足）、`--check` 探测；
  人形改输出 **Mixamo 22 标准骨名**（UniMate 人体专用权重可直接吃）；T-pose 手臂按肩高带展宽量出；
  人形腿从脚簇定位；热扩散补点后沿网格边 18 轮平滑（meshonly X_Bot max 5.26→1.46）；
  `_bone_class` / `bend_gate` 支持 Mixamo 骨名。
- `unimate-pipeline.sh` 新增第 0 步（体检之前）：无骨骼自动绑定并以其产物继续；
  新开关 `--rig-kind auto|humanoid|quadruped`、`--no-auto-rig`；dry-run 显示绑定计划。
- 实测（Windows Blender 5.2 与 WSL UniMate bpy 4.0 均通过）：
  X_Bot.fbx T-pose 22 骨 p99 1.04/max 1.94；meshonly X_Bot 1.05/1.46；alpaca 1.08/2.95；Dog 1.07/1.26；
  `meshonly_xbot.glb --stop-after rig` → 自动绑定→体检→rig_preprocess `fits=True`；
  `meshonly_alpaca.glb --exp-dir unimate_uniml3d_f60_v3 --stop-after rig` → 18 骨 `fits=True`。
- 测试：`tests/smoke.py` 新增 `test_auto_rig_tool` 3 项 → **109 项全绿**；`docs/操作手册.md` 断言数同步。
- 文档：AGENTS §5/§5.4/§6/§7、README、操作手册、自动绑定路线评估 §9.11 全部更新。

## 1.0.7.23

代码审核收尾：清掉手部/面部计划文档里一行过期「待办」，写明仍缺的两项。

- 过期行（「面部映射 M4、手部 M2/M3 按原计划」）→ 改为：仍缺「`face_arkit.*` 应用到带 ARKit
  shape key 的角色」与「第一人称真实素材的手/脸检测样本」。
- 审核其余改动：`hand_capture.py` 去掉未用 import、帧尺寸兜底、skeleton 帧数前置校验；
  `face_capture.py` 文档改 51 个 ARKit 列；契约与慢测测试全绿（smoke 106、slow 11/0/1）。

## 1.0.7.22

手部与面部开发计划 M3–M5 收尾（双手抓取 + 契约标记 + 回归），并做一次代码审核。

- M3 新增 `Motion2MixamoRig/tools/hand_capture.py`：MediaPipe Hand Landmarker（Apache 2.0，
  模型 7.82 MB 自动下载）→ 每帧双手 21 点 + 像素框 + 置信度；`--hamer` 用这些框给 HaMeR 裁切得
  MANO 手指（`hand_pose.npy`/`hand_valid.npy`），`--skeleton` 写入 `skeleton_motion.npz`。
  默认按非镜像视频交换左右（MediaPipe 假定自拍镜像），自拍加 `--mirrored`。
  实测：合成双手片段 48/48 帧左手、48/48 帧右手；HaMeR 48/48 左/右；`--skeleton` 写入成功。
- M4 面部 ARKit 导出：`face_capture.py` 增加 `face_arkit.npy/csv/txt`（MediaPipe 52 category 去掉
  `_neutral` 后为 51 个 ARKit 标准名，缺 `tongueOut`）；`core/action_schema.py` 增加可选对象
  `hands` / `face`；`core/action_meta.py` 增加 `--hands-model`、`--face-run`，自动写入标记
  （实测 `hands: {model: hamer, frames: 366, left 362, right 365}`、`face: 51 blendshapes`）。
- M5 回归：`tests/smoke.py` 新增 `test_hands_face_tools` 4 项 → **106 项全绿**；
  `tests/slow.py` 新增 `--face-run` 4 项面部阈值（覆盖率/NaN/抖动≤0.15/活动≥0.02），实测全过。
- 代码审核修正：hand_capture 去掉未用的 `_as_numpy`、帧尺寸为 0 时从首帧补、skeleton 帧数不匹配
  改为跑 HaMeR 前就拒绝；face_capture 文档修正 51（不是 52）个 ARKit 列。
- 文档：AGENTS §11.10、操作手册 §6.6、手部与面部开发计划（M1–M5 全部标完成）同步。

## 1.0.7.21

M2：FootMR 后端接上 HaMeR 手指（之前因 hands cache 布局错位一直报找不到 `bbx.pt`）。

- 根因：HaMeR 要 `cache/preprocess/vitpose.pt` 和 `cache/preprocess/bbx.pt`；runner 之前把 `vitpose.pt`
  放到了 cache 根。runner 的 `--hands-cache` 与适配器的 `prepare_hands_cache` 都改成两者都放 `preprocess/`。
- `--detect-hands` 时 FootMR 现在**默认**接 HaMeR（不再需要 `M2MR_FOOTMR_HANDS=1`）；缓存缺失时降级并提示。
- 实测 test1_fingers：左 362/366、右 365/366 帧有手，手部 34 s，整跑 63.5 s；
  `tests/slow.py --run outputs/video_cap/lab_footmr_test1_hands`：腿抖 0.225、足扭 0.000、切换 17.20mm、
  手指行程 751°、自穿插 0 帧 —— **7 项通过**（落地项缺 grounded 跳过）。
- 同步更新 AGENTS §11.9/§11.9.1/§11.10、README、操作手册 §6.5、手部与面部开发计划（M2 标完成）。

## 1.0.7.20

自动绑定步态预览录成 MP4（三个资产各一段，供人看观感）。

- 新增 `tools/blender/auto_rig_preview_mp4.py`：Blender Workbench 无头渲染 + ffmpeg，
  按网格包围盒自动取景并加地板；有动画按循环录（`--loops`），无动画走 360° 转台；
  渲染的 PNG 帧序列是中间产物，编码后删除。
- 产出 `outputs/rig/auto_rig_test/{alpaca,X_Bot,Dog_001}_gait.mp4`：48 帧 @ 24 fps、960×720、2 个循环。
- 帧间像素检查确认动画确实在播放（第 0 帧 vs 第 6 帧峰值：alpaca 2.56 万 / X_Bot 3.0 万 / Dog 1.77 万像素变化）。
- AGENTS §5.4 与 `docs/自动绑定路线评估.md` §9.10 记录：观感待用户确认，尚未接入产线。

## 1.0.7.19

面部动捕 M1：用 MediaPipe Face Landmarker 跑通「视频 → 关键点/表情系数/头姿」。

- 新增 `Motion2MixamoRig/tools/face_capture.py`：mediapipe 1.4.0（已装 `.venv_m2mr`）
  + `assets/weights/mediapipe/face_landmarker.task`（3.76 MB，自动下载）；
  输出 `face_blendshapes.npy/csv`(52 个 ARKit 风格系数)、`face_landmarks.npy`(478 点)、
  `face_head_pose.npy`(4×4)、`face_presence.npy`、`meta.json`；默认落 `outputs/video_cap/<视频名>_face/`。
- 实测：48 帧肖像合成视频 **48/48 帧检测到脸**，52 系数/478 点/头姿齐全，CPU 1.1 s；
  现有素材 `test1_fingers`/`test1`/`punch` 抽样 0/11 帧有脸（构图是身体/手部）→ 需另找有脸的片段验证。
- `docs/手部与面部开发计划.md` 补 §7 进展；AGENTS §11.10 更新（面部可用、手部计划、
  不采用 ViDiHand2）。

## 1.0.7.18

自动绑定观感验证准备：套一段合成步态动画，量逐帧拉伸并导出带动画 GLB。

- 新增 `tools/blender/auto_rig_gait_check.py`：24 帧对角同相正弦步态（upper ±18° / lower ±14°），
  逐帧算边长拉伸，导出 `<名>_gait.glb` + `<名>_gait_report.json`。
- 实测逐帧最差：alpaca 1.10/2.28、X_Bot 1.11/1.70、Dog_001 1.08/1.18（p99/max）。
- 带动画 GLB 复制到 `outputs/rig/auto_rig_test/*_gait.glb`，供人在 Blender/Unity 里看观感。
  （本机素材视频 test1_fingers / test1 / punch 的画面里没有可检测的人脸，见下一条。）

## 1.0.7.17

手部与面部：查清许可后写进开发计划（ViDiHand2 不用，面部/双手换开源替代）。

- 许可核查（2026-12-16）：
  · RGBMocap 的 **Track Face = MediaPipe Face Landmarker**（Apache 2.0，pip wheel + `face_landmarker.task`，
    CPU 可跑，478 点 + 52 个 ARKit 风格 blendshape）→ **采用**；
  · **ViDiHand2**：仓库 `NTUYWANG103/ViDiHand` 未见 LICENSE、HF `WANG-XIXI/ViDiHand` 未声明许可，
    且是 5B 视频扩散（10.8 GB，依赖 Wan2.2-Fun）→ **不采用**；
  · HaMeR 代码 MIT（LCENSE.md，UC Regents），依赖 MANO（已有授权）→ 保留主路径；
  · MediaPipe Hand Landmarker（Apache 2.0）做检测/第一人称备选；WiLoR 备选（依赖 MANO）。
- 新增 `docs/手部与面部开发计划.md`：目标、现状、许可表、方案、里程碑（M1 面部 → M5 回归）。
- AGENTS 增 §11.10 指向该计划，明确「尚未实现」。

## 1.0.7.16

自动绑定原型 `tools/blender/auto_rig.py` 修完实测暴露的问题，**三个人物资产都过闸门**。

- 修 7 个问题：道具网格混入（alpaca 的 Icosphere/默认 Cube）、glTF 父级旋转丢失（网格躺倒）、
  形态键（alpaca 4 个 blendshape 让热扩散直接失败）、人形模板轴错位（左右骨挤在 X=0）、
  腿追踪被躯干带跑（只追到 0.8 倍髋高 + 坡度外推）、左右/前后硬切缝（改侧别+水平距离门控 + 18 轮沿边权重平滑）、
  闸门阈值校准（按 alpaca 参考绑定 p99 2.27/max 9.51 定为 p99≤1.30/max≤3.50）。
- 实测：alpaca 1.08/2.95、X_Bot 1.08/1.45、Dog_001 1.07/1.26，全部通过；
  体重方式为 nearest-bone-smooth（Blender 热扩散在这两个网格上仍整体失败）。
- AGENTS §5.4、`docs/自动绑定路线评估.md` §9.8 补用法、结果与仍未做的事（未接入管线、人形无截面吸附、未做观感验证）。

## 1.0.7.15

自动绑定第一步：腿的位置改从网格量出来（仍不达标，但方向验证了）。

- `auto_rig.py` 新增 `quadrant_legs()`：最低切片（自适应 8/15/25/35%）按前后左右四分取质心，
  腿不再放在固定比例的位置；膝/踝改为按**腿长**比例（矮腿动物用全身比例会塞进躯体）。
- alpaca 实测：左前腿权重顶点 2 → **1844**，但**左右仍不对称**（右下腿 1026 vs 左下 86），
  `stretch_p99` 14.6 → **3.89**，仍未通过闸门。原因已定位：四象限质心在左侧落进了躯体。
- 修掉三个实现坑：`np.ptp` 在 numpy 2 被移除、`(fwd, lat)` 解包错位、`created_bones` 初始化顺序。
- `docs/自动绑定路线评估.md` 补 §9.7（三版对比 + 下一步用连通域聚类替换四象限）。

## 1.0.7.14

自动绑定：查清参考实现的前提，并落地一个 Blender 原型（v0，未达标但链路通）。

- 读完 GameFactory-3A 的 `vibe_motion_utils`：它的绑定**不是**「网格进骨架出」，
  而是渲染多视角 + **VLM 标注关节点**（或人工标注）再三角化；我们看不了图，这条路不能直接抄。
  但 `skin_generate.py`（骨距权重+测地门控）与 `checks.py` 是纯几何，可借。
- 新增 `tools/blender/auto_rig.py`：网格 → 比例模板骨架（人形 22 / 四足 20）→ 自动权重 →
  闸门（无权重顶点、权重和、影响数、逐骨 30° 弯曲的边长拉伸 p99/max）→ GLB + `rig_report.json`。
- 实测暴露三个问题，全部记进文档与代码注释：旧绑定不清会让热扩散「假通过」；
  热扩散在成品游戏网格上会整体失败（alpaca 0% 覆盖）；闸门只看 p99 会漏掉局部炸开（X_Bot max 28×）。
- `docs/自动绑定路线评估.md` 补 §9.6 实测表与下一步（截面吸附 + 测地门控权重兜底）。

## 1.0.7.13

文档一致性审核 + 自动绑定路线评估。

- 新增 `docs/自动绑定路线评估.md`：拆解 GameFactory-3A 的 `vibe_motion`
  （参数化骨架/动作 JSON + 确定性执行器 + `rig_report`/`skin_report`/`vibe_report`），
  给三条路线（自研最小 auto_rig / 引入它的执行器 / 云绑定兜底）与三步验证顺序；
  AGENTS §5.4 加了指向，明确写着「尚未接入」。
- 修三处文档与实现不一致：
  · AGENTS §11.9 原称 FootMR 能出「脚+手」，实际只出身体+脚（HaMeR 拿不到 bbx.pt）→ 已改；
  · 同一节的「contact 字段待对齐」已过期 → 改为实测到的 `net_outputs/static_conf_logits`；
  · `docs/第一版封版说明.md` 里的冒烟 79 项 → 标注「封版时 79，现已 102」。
- `docs/动补操作手册.md` 新增 **§6.5 第二后端 FootMR**：启用步骤、实测数字、
  手指限制、6 条环境坑（torch cu128 / pytorch3d CPU 版 / yacs·pycolmap·wis3d / av==13 / weights_only / 相对路径）。
- `README.md` 补一行：脚不稳时可换 `--set-extractor footmr`（附实测与限制）。

## 1.0.7.12

FootMR 第二后端**首次真跑通**（WSL2 + RTX 5090），并把结果记进文档。

- 环境：conda `footmr`(py3.10) + 本地 wheel `torch 2.7.0+cu128`（它钉的 2.3+cu121 在 5090 上跑不了），
  CUDA 运行时库从 UniMate 环境软链（省 2.5 GB 下载）；pytorch3d 编 **CPU 版**——
  模型路径只用 `pytorch3d.transforms`，渲染才需要 CUDA，而我们的运行器不渲染。
- 新增 `footmr_runner.py` 的三处兼容：`wis3d` 空壳（避免 cherrypy 依赖链）、
  放宽 torch≥2.6 的 `weights_only` 默认值（ultralytics 8.2.42 没跟上）、`chdir` 到仓库根
  （它内部大量相对路径）。
- 适配器修了 6 处：contact 从 `net_outputs/static_conf_logits` 取并 squeeze、
  WSL 路径渲染/存在性检查、`wsl -e` 时不传 Windows cwd、`export_gvhmr_env()`、
  手指在后端不支持时降级为提示（`M2MR_FOOTMR_HANDS=1` 才尝试）。
- **实测**（test1_fingers 366 帧）：脚锁修正 **4.4/15.4 cm**（GVHMR 6.9/18.9）、
  **挪髋 0 帧**（GVHMR 27 帧）、预处理 62 s + 推理 ~40 s。
- 已知限制：FootMR 会清掉预处理缓存，HaMeR 拿不到 `bbx.pt`，所以**该后端只出身体+脚**；
  手指仍走 GVHMR 后端。

## 1.0.7.11

FootMR 接入补齐「不渲染」这条路，并为 WSL 环境做准备。

- 新增 `Motion2MixamoRig/tools/footmr_runner.py`：复用 FootMR 的预处理与推理、**跳过渲染**。
  原因是官方 demo 渲染要 **SMPL**（与 SMPL-X 是两份不同的注册文件），我们只要动作数据，
  没必要再申请一套模型；同时省掉几分钟渲染。
- fork 的 `extractors/footmr.py` 支持 `M2MR_FOOTMR_RUNNER`：设了就跑运行器，没设仍走官方 demo。
- `config.example.env` / `config.env` 增加 `M2MR_FOOTMR_RUNNER` 一行；AGENTS §11.9 补第 5 步。

环境（WSL2，进行中）：conda env `footmr` 已建；torch cu128 下载中；
FootMR 的 `footmr_checkpoint.ckpt`（178.9 MB）已从作者学校网盘取到 173.9 MB；
GVHMR/HMR2/ViTPose/YOLO/SMPL-X 用软链复用 `assets/` 里的同一份。
下一步是编 pytorch3d（需要 nvcc，脚本已含 cuda-nvcc）并跑一段素材。

## 1.0.7.10

第二后端改选 **FootMR**（无 gated 权重），ExMR 转为暂缓。

起因：ExMR 强依赖 Meta 的 SAM 3D Body（HF 人工审批）。除了我们自己等，
**别人用我们的库也得去申请** —— 这是分发层面的硬伤，不只是排期问题。
FootMR 是同一作者的脚部模型（3DV 2026），权重全部公开，正好补我们最弱的一环。

- fork 新增 `extractors/footmr.py`：跑 FootMR 的 demo，读 `hmr4d_results.pt`，
  用既有的 GVHMR 关节助手把 `smpl_params_global` 变成 24 关节；
  脚接触优先取模型字段（5 种常见 key 都试），没有就**按世界速度推**（静止=着地，soft sigmoid）；
  `--detect-hands` 仍走我们的 HaMeR，所以「脚 + 手」两半都齐。
- 开关：`M2MR_FOOTMR_REPO` / `_PYTHON` / `_STATIC` / `_SAPIENS` / `_F_MM` / `_POSTPROC`；
  Windows 上解释器是 POSIX 路径时自动 `wsl -e` 并改写 `/mnt/<盘>/` 路径。
- `doctor --set-extractor footmr` 报 checkout 与 checkpoints 两项（`--detect-hands` 追加 HaMeR）。
- 冒烟新增第 9 节 12 条断言（展平/参数挑选/contact 归一化/速度推导），总计 **102 项**。
- ExMR 代码保留（`extractors/exmr.py`，默认关闭），文档标注暂缓。

未验证（Stage 1）：FootMR 的 contact 字段真实 key 名；真实素材上与 GVHMR 的脚部对比。

## 1.0.7.9

动补第二后端 **ExMR** 进入工程（Stage 0：接口与映射先立住，不依赖 gated 权重）。

- fork 新增 `motion2mixamorig/extractors/exmr.py`：实现既有 `MotionExtractor` 协议，
  跑一个 ExMR checkout（`M2MR_EXMR_REPO` / `M2MR_EXMR_PYTHON`，Windows 上自动拼 `wsl -e`）
  并把它的 `results.npz` 映射到共享骨架契约：
  · 76 个 SMPL-X 关节 → 24 个 SMPL 关节（按名字取；SMPL-X 无 hand 关节，用四个指根均值合成）；
  · `static_conf_logits[:, :4]` → sigmoid → (F,4) 脚接触，正是脚锁读的四通道；
  · `left/right_hand_pose (L,45)` → (F,2,15,3,3) 旋转矩阵，MANO 平手模板约定，复用 `hand_retarget`；
  · `smplx_global_transl` → 根位移；`--snap_to_ground` / `--mode` / `-s` 都有开关。
- `convert_results()` 是**纯函数**：冒烟测试用合成数据验证映射与契约，**不需要下载任何权重**。
  冒烟从 79 项增至 **90 项**（新增第 8 节 11 条断言）。
- `doctor --set-extractor exmr` 会报四项：ExMR checkout / SMPL-X / MANO / SAM 3D Body 权重
  （最后一项在权重就位前恒为红，属预期）。
- ExMR 侧未做：真实素材对比（等 SAM 3D Body 审批 + WSL 环境）；`docs/动补操作手册.md` 的启用章节。
- 按你的决定，上一轮的 RGB MoCap 脚手架已移除（`.trash/rgbmocap_scaffold_20261203`），
  `config.example.env` 的开关改成 ExMR 那一组。

## 1.0.7.8

把外部规则（`H:\ai_works\SimpleMcpServer\docsRules\`）落到工程里。

- `AGENTS.md` §10 新增两个小节：
  · **版本号规则**：照抄原文的 `x.y.z.w` 四段表，写明「承诺的功能清单没完成前不升 z、只升 w」，
    并规定 `CHANGELOG` 里每个 z 对应一份功能清单；
  · **工程纪律出处**：指向两份规则文件，说明本工程代码要求（类型注解 / `logging` 不用 `print` /
    中文注释讲为什么 / 一函数一件事），以及动补 fork 的例外写在 fork 自己的 `AGENTS.md`。
- 新增 `docs/夜班/README.md`：夜班时段（22:00–10:00）、文件命名、三段式记录
  （问题描述 / 分析过程 / 决定）、判定表（涉及删除、下载、花钱的一律等白天）、收尾交接模板。
- `AGENTS.md` §10 的慢测项数从 7 项改成 8 项（已含切换顿挫）。

配套：fork 侧 `AGENTS.md` 末节写了同一套规则的**落地写法**（73f469c，待推送），
两处合起来，agent 打开任一仓库都能看到该守的规矩。

## 1.0.7.7

P1 两项:治着地那一下的"顿" + 手指降抖对照。

- **顿挫**(fork 提交 c644fc8,已推送):脚锁原来在 0.15 秒窗口内硬切进去,着地瞬间脚被猛地钉住。
  新增 `--foot-blend <秒>`(默认 0.25),位置修正与朝向锚定共用同一窗口一起渐入。
  实测切换帧脚位移:0.15→29.7mm、**0.25→21.5mm(−27%,新默认)**、0.30→19.8mm、0.40→16.8mm;
  平稳段每帧位移恒为 1.8mm,足骨朝向跳变恒为 0.00° —— 变软没有牺牲脚锁。
- 配置新增 `MOTION2MIXAMO_FOOT_BLEND=0.25`,入口自动注入。
- **手指**:实测 `--hand-smooth 0.16` 把逐帧转角中位 0.85°→0.56°、p95 6.77°→3.29°、反向率 24%→14%,
  但总行程 775°→407°(会抹掉真实小动作)。结论:**默认保持 0.08**,远距离素材(手指仅 6px)再手动给 0.16;
  已写进手册。
- `tests/slow.py` 新增**切换帧脚位移 ≤30mm** 断言(现共 8 项),默认 run 指向 `cap_test1_fingers_v3`。
- 交付 `outputs/video_cap/cap_test1_fingers_v3/`(含 `compare_blend_fix.mp4` 前/后对照)。

验证:slow 8 项全过(v3:腿 0.181、足 0.000、切换 20.07mm、手指 774.6°、穿模 1.9%/1.58cm、陷地 0);
落地复核 0 浮空/0 陷地;FBX 3,267,164 B / 65 骨 / 366 帧。

## 1.0.7.6

补两处深文档,把 1.0.7.5 的"两条产线"说法落到细节文档里。

- `docs/快速上手.md`:开头加指引——本文件只讲 UniMate,动补请看 `动补操作手册.md`,
  两条产线的总览与最小上手在 `README.md`。
- `docs/动作产线规范.md`:
  · 开头从"两条产线"改成"三条产线(模型/库/动补)";
  · 新增 **§3.1.1 三个旋钮与回归红线**:`--body-smooth` / `--foot-lock-smooth` /
    `--foot-rotate-smooth` 的默认值、治什么、实测数字,以及 `tests/slow.py` 的验收基线
    (腿 0.181、足 0.000、手指 774.6°、自穿插 1.9%/1.58cm、陷地 0)。

验证:两文件小节结构正常(规范 §3.1.1 位于 §3.1 与 §4 之间);冒烟 79 项不变。

## 1.0.7.5

补文档:让**新接手的 agent 只看 AGENTS.md / README.md 就能上手两条产线**。

- `AGENTS.md` 新增 **§11 动补产线(m2mr)**:两个仓库怎么分工、必须先备的许可文件、
  一条命令跑通的完整流程(doctor → run → 落地 → FBX → 契约 → 索引)、三个平滑旋钮与实测数字、
  其它常用命令、6 条排错、测试红线、产物结构。§2 补"动补权重是另一套(assets/weights, 7.9GB)",
  §10 补 `tests/slow.py`。
- `README.md` 从"只讲 UniMate"扩成**两条产线**:开头加产线对照表(A 模型 / B 库 / C 动补),
  新增"快速开始 B:动补"(PowerShell 六步,含尺度怎么给、三个平滑旋钮、先看哪两个文件),
  目录树补 `assets/`、`.venv_m2mr/`、`outputs/video_cap/`,已知限制按产线拆开(动补:单人/30fps/
  手指像素/落地与脚部靠本工程工具),许可段改成表格并点明 **GVHMR 仅研究用途**。
- 文档里出现的 11 个路径已逐一核对存在(venv、fork、SMPL-X、MANO、X_Bot、素材、HaMeR 权重、
  action_meta、smooth_skeleton、fetch_hamer、Blender)。

## 1.0.7.4

P0 两件:平滑合成一条命令 + 指标写成回归基线。

- 入口新增 `--body-smooth <sigma>`:自动"抽取 → 平滑骨架 → 用平滑骨架重跑"两步,
  中间产物放 `<最终目录>/_extract/`(含 `skeleton_smoothed_b15.npz`)。
  实测 test1_fingers:阶段 1 抽取 213.7s,关节二阶差分 11.37→3.49 mm/帧²,阶段 2 复跑 16.7s。
- `tests/slow.py` 重写为**指标基线**(不跑推理,十几秒):腿部抖动、足部着地偏航/横滚、
  手指总行程、自穿插占比与深度、落地是否陷地,共 7 项断言;阈值比实测放宽,只拦明显退化。
  实测(近景交付):腿 0.181°/帧²、足 0.000°/帧、手指 774.6°、自穿插 1.9%/1.58cm、陷地 0 帧 —— 7 项全过。
- 手册 4.2.1 改成一条命令版,原手工两步降为 4.2.2。

## 1.0.7.3

修用户观察到的**脚部扭转**:腿已不抖,但脚在原地会转。

- 诊断:原来只钉住踝/前掌的位置,足骨的世界朝向仍取自抽取。实测着地帧里足骨朝向每帧变化
  偏航 1.34°、横滚 0.34°(p95 7.70° / 3.92°),整段累计漂移数百度 —— 就是绕着前掌拧。
  先试过低通足骨局部通道,几乎无效果:胫骨是每帧 IK 解的,抖动又被重新注入。
- fork 修复(3bff953,已推送):着地段内把足骨世界朝向锚定到该段均值,摆动段保持原样,
  段口用现有 blend 窗渐入渐出;新增 --foot-rotate-smooth <秒>(默认 0.10,0 关闭)。
- 结果:着地时足骨朝向每帧变化 偏航 1.34°->0.00°(p95 7.70->5.71)、横滚 0.34°->0.00°(p95 3.92->1.76);
  脚锁统计不变(6.9cm / 27 帧),自穿插 1 处 / 7 帧 / 1.58cm。
- 配置新增 MOTION2MIXAMO_FOOT_ROTATE_SMOOTH=0.10,入口自动补 --foot-rotate-smooth。
- 交付 outputs/video_cap/cap_test1_fingers_v2/(含 compare_foot_fix.mp4 前/后对照)。

## 1.0.7.2

按 B 方案收敛成**单仓三层**:只留 fork,上游只以 git remote 形式存在。

- 原作者的本地克隆退役(74 MB 代码 → `.trash`,可恢复);更新上游不再需要它。
- venv 从 `Motion2MixamoRig\.venv` 搬到 `AIGenAnimPrj\.venv_m2mr`(7.0 GB,同盘秒级);
  搬完实测 torch 2.7.1+cu128 / cuda 可用 / gvhmr 可导入 / editable 仍解析到 fork。
- fork 建 `main` 分支作为**纯上游镜像**(f05a718 == upstream/main),我们的补丁只在
  `fix/foot-lock-ik-smooth`;**规则:永不往 main 提交**。
- 配置:`MOTION2MIXAMO_HOME` = fork,`MOTION2MIXAMO_PYTHON` = 新 venv 路径;
  删掉 `MOTION2MIXAMO_UPSTREAM_HOME`,上游改成 config.py 里的常量 URL。
- 文档:AGENTS 与手册改为"单仓三层"(上游镜像 / fix 分支补丁 / 工程内自研工具),
  同步上游 = `fetch upstream` + `rebase upstream/main`;所有旧 venv 路径同步更新。

回归:doctor 全 [ok];`tests/smoke.py` 79 通过;复用骨架真实跑一条正常(脚锁 6.9cm / 髋位移 27 帧)。

## 1.0.7.1

按用户规则把动补拆成**两个仓库**:原作者仓库保持纯净,fork 承载全部改动。

- 原库 `Motion2MixamoRig` 回到 `main`(f05a718),删掉本地分支,移除 `assets` / `weights` 的 junction,
  恢复被跟踪的占位文件 → `git status` 干净、`origin` 只指原作者,**随时可 `git pull` 同步**。
- 新建 `Motion2MixamoRig_fork`(克隆 fork 的 `fix/foot-lock-ik-smooth` 分支),
  里面 `assets/{video,image,mixamo,body_models}` 与 `weights/{hamer,gvhmr,hmr2,vitpose,yolo,.cache}`
  全部 junction 到 `AIGenAnimPrj/assets`(素材仍只有一份)。加了 `upstream` remote 便于同步。
- 共享 venv 的 editable 安装**改指向 fork**(PEP660 finder 会压过 PYTHONPATH,只能重装):
  `import motion2mixamorig` → `Motion2MixamoRig_fork\motion2mixamorig\__init__.py`。
- 配置:`MOTION2MIXAMO_HOME` = fork,新增 `MOTION2MIXAMO_UPSTREAM_HOME` = 原作者仓库;
  自检会同时打印两者。
- AGENTS 与动补手册写明两仓分工、**不给原作者提 PR**、同步上游的三步命令。

验证:原库 `git status` 干净且 `## main...origin/main`;fork `doctor --detect-hands` 全 [ok];
复用骨架跑一条 no-preview 正常(脚锁 6.9cm / 髋位移 27 帧 = 平滑生效);
`import` 解析到 fork 路径。

## 1.0.7.0

把平滑的两个默认值收进配置,并把 fork 的修复推到远端。

- 推送:`redcool/Motion2MixamoRig` 新增分支 `fix/foot-lock-ik-smooth`(提交 3bd3452),
  main 未动;GitHub 给出 PR 链接,是否合回 main 由你定。
- 配置新增 `MOTION2MIXAMO_SMOOTH_SIGMA=1.5`(骨架低通 sigma,帧)与
  `MOTION2MIXAMO_FOOT_LOCK_SMOOTH=0.05`(脚锁 IK 低通,秒)。
- 入口:`run` 未显式给 `--foot-lock-smooth` 时按配置自动补上(给了就尊重命令行);
  `--no-foot-lock` 时不注入,避免无意义参数。
- `smooth_skeleton.py`:`--sigma` 缺省改读配置(仍是独立一步,不在入口里偷偷改流程)。
- 端到端核对:不传任何平滑参数跑出来的结果与手写 0.05 完全一致(腿部抖动均 0.191°/帧²)。

## 1.0.6.9

引用库改为自己的 fork(用户 2026-11-13 提供 redcool/Motion2MixamoRig),并在库里修了腿抖根因。

- 本地 Motion2MixamoRig:origin -> fork,upstream -> 原作者(两者原来同点 f05a718)。
  改动放在分支 fix/foot-lock-ik-smooth,尚未推送。
- 根因:脚锁两骨 IK 拿 FK 的髋/膝/踝/球位置当输入,这些位置带抽取噪声;接触目标虽然被钉住
  (脚不滑),但每帧解出的股/胫摆动仍在追噪声。实测腿部 0.53°/帧²、躯干 0.07°,
  关掉脚锁降到 0.30 —— 一半抖动是 IK 放大的。
- 修复:对 IK 输入做零相位高斯低通(每侧 hip/knee/ankle/ball),钉住的接触目标取自同一条平滑
  轨迹(段均值不变,脚仍锁住)。新增 --foot-lock-smooth SECONDS(默认 0.05,0 关闭)。
- 组合效果(366 帧片子):原始 0.526 -> 骨架 σ1.5 + IK 0.05 = 0.191°/帧²(-64%);
  脚锁统计基本不变(修正 7.0->6.9cm,髋位移帧数 28->27)。
- 交付:outputs/video_cap/cap_test1_fingers_best/(Ground+FBX+action.json),
  对照视频 compare_original_vs_best.mp4 与 compare_skeleton_vs_best.mp4。
- 手册补库内修复与组合数据。

## 1.0.6.8

解决"腿抖":新增 `smooth_skeleton.py`,并查清抖动来源。

- **诊断**:关掉脚锁后腿部旋转抖动 0.526 → 0.301°/帧²,**一半抖动来自脚锁 IK**
  逐帧对着带噪声的着地目标求解(不是 GVHMR 单独的问题)。
- **修复**:在送进 retarget **之前**对关节位置做零相位高斯低通(只动 `joints_3d` 与
  `root_translation`,`hand_pose` / `foot_contact` 原样保留),再用 `--skeleton` 重跑。
  实测腿部中位:**0.526 → 0.216(σ=1.5,-59%)/ 0.177(σ=2.5,-66%)**,
  比"关脚锁"还好,且脚仍然钉住(脚锁修正 7.0/19.3cm,与原版一致)。
- 新工具 `tools/smooth_skeleton.py`(`--sigma` 默认 2.0);手册增"4.2.1 抖得厉害时"配方与参数表。
- 交付:`outputs/video_cap/cap_test1_fingers_s1.5/`(Ground+FBX 已出),
  以及两个对照视频 `compare_original_vs_smoothed.mp4`、`compare_s1.5_vs_s2.5.mp4`。

验证:三档抖动 0.526 / 0.216 / 0.177°/帧²;自穿插 1.9%→1.9%(不变),最深 1.7→1.6cm;
FBX 65 骨 / 3,267,692 字节;索引 capture 共 5 条。

## 1.0.6.7

两条使用规则落到入口与文档:**junction 是既定做法**、**每次运行必须报输出路径**。

- `motion2mixamo_command.py`:`--output-dir` 显式给出时也打印 `输出目录 …`;
  兜底生成时打印 `未指定 --output-dir,输出落到 …`。两种路径都可见。
- `AGENTS.md` §9 增"输出必须报路"条目(新工具照此办理),§0/§1 已有 junction 与
  `assets/` 单一入口的说明。
- 手册同步这两条。

验证:`inject_default_output_directory` 四种入参;显式/兜底各打印一次;冒烟 79 项通过。

## 1.0.6.6

把"用户只操作 `AIGenAnimPrj`"这条规则补成完整的闭环:入口与输出也收进工程。

- `motion2mixamo_command.py`:`run` 没给 `--output-dir` 时**自动兜底**到
  `AIGenAnimPrj/outputs/video_cap/<素材名>_<时间>`,并打印实际路径。
  此前会落到引用库的 `outputs/`,不符合"交付只进工程 outputs"的约定。
- `assets/weights` 纳入统一资产:`<引用库>/weights` 改为指向它的 junction
  (GvHMR 155MB / HaMeR 2.5GB / ViTPose 2.4GB / YOLO 137MB,合计 7.9GB),
  库代码未改,`doctor` 与权重读取实测正常。
- 引用库里遗留的 8 个旧 run 目录(179MB,`outputs/`)已移入 `.trash/`,
  库的 `outputs/` 现在是空目录。
- 文档:AGENTS §0/§1 与动补手册写明"素材/模型/权重全在 `assets/`(junction),
  交付只在 `outputs/`",并补上输出兜底的行为说明。

验证:`inject_default_output_directory` 四种入参(带/不带 output-dir、image、doctor)
行为正确;`doctor --detect-hands` 全 [ok];`HAMER_CKPT` 通过 junction 可读(2564 MB);
`tests/smoke.py` 79 通过 / 0 失败。

## 1.0.6.5

新规则:素材与受许可模型统一放 `AIGenAnimPrj/assets/`,**不入库**(用户 2026-11-12 定)。

- `.gitignore` 增 `assets/`;AGENTS §0/§1 写明这条边界与目录用途
  (`video/ image/ mixamo/ body_models/{smplx,mano}/`)。
- 引用库 `Motion2MixamoRig/assets` 改为指向它的 **目录 junction**,库代码一行没改,
  两边读到同一份文件;原有的 SMPL-X、视频、Mixamo 角色已迁入。
- `motion2mixamo_config.py` 新增 `assets_home()`(默认 `<工程>/assets`),
  `assets_video` / `default_rig` 改为相对它解析;自检输出带 `assets_home`。
- 新增 `tools/fetch_hamer_weights.py`:可续传下载 HaMeR 官包(6 GB)并只解出
  `hamer.ckpt` 与 `mano_mean_params.npz`。引用库自带的下载**无进度、无超时、不设 CA**,
  网络差时表现为"卡在 Preprocess done 之后不动"。
- `motion2mixamo_command.py` 启动时把 `SSL_CERT_FILE` 指到 certifi(若有),
  修掉 Windows 上 `CERTIFICATE_VERIFY_FAILED` 导致权重下载失败。
- 文档:`docs/动补操作手册.md` 补 assets 规则、`MOTION2MIXAMO_ASSETS_HOME`,
  以及两条排错(证书失败、手指像素不足)。

验证:配置自检 `assets_home=…\AIGenAnimPrj\assets`、`assets_video=…\assets\video`;
`doctor --detect-hands` 全部 [ok](含 `MANO hand model`);MANO pkl→npz 转换成功(778 顶点)。
HaMeR 权重 6 GB 正在下载(官方源约 0.4 MB/s,脚本可续传)。

## 1.0.6.4 —— 第一版封版

**这一版作为第一版封版**(details 见 `docs/第一版封版说明.md`)。

- 新增 `docs/第一版封版说明.md`:三条产线的能力清单、实测数字基线(punch v2/v3 对照)、
  **明确不做的事**(双机位 L0、手指链、多人素材、30fps 上限、真实焦距未知)、
  **许可提醒**(GVHMR 仅研究用途,是商用唯一硬阻塞)、换机器复现步骤、封版后怎么改。
- `docs/动作产线规范.md` 补 **§3.1 产线 D:视频动补(`source: capture`)**:落位、入口、尺度、
  落地要求、契约字段、判定阈值、适用/不适用场景。此前规范只写了 A/B/C 三条。
- 封版基线:`tests/smoke.sh` 59 项、`tests/smoke.py` 79 项、`tests/slow.py` 3 项,
  全部通过;动补模块 11 个 py 文件 `py_compile` 全通过。

## 1.0.6.3

批量产线也能直接填**距离**,不用逐条算焦距。

- `run_batch_captures.py` 新增 `--distance` / `--person-height`(默认取配置)。
  批量场景下"每条片子的人站得远近不同",所以不在这里统算焦距,而是把距离交给子进程,
  由每条片子自己按像素身高反推焦距(入口逻辑复用 `camera_distance`)。
  焦距与距离同时给时,**焦距优先**并告警说明。
- `docs/动补操作手册.md` 批量参数表补这两行。

验证(8 秒段):`--distance 3.4 --person-height 1.75` → 日志
"尺度 距离 3.40m / 身高 1.75m(按每条片子反推焦距)" → 子进程注入 `f_px≈1453` → PASS,
报告落 `<out>/_batch_reports/`。

## 1.0.6.2

动补产线**不再依赖 PATH 里的 ffmpeg/ffprobe**。

- `motion2mixamo_config.py`:新增 `ffmpeg_executable()` / `ffprobe_executable()`,
  解析顺序 环境变量(`MOTION2MIXAMO_FFMPEG` / `_FFPROBE`) > PATH > 明确报错;
  自检输出带上两项(缺了也不会让 describe() 抛错)。
- `run_batch_captures.py`:读时长改用配置解析的 ffprobe;ffmpeg 缺失只告警并跳过时长,不中断批量。
- `make_comparison_video.py`:合成视频改用配置解析的 ffmpeg;缺失时报错退出(返回 3)。
- `config.example.env` 与 `docs/动补操作手册.md` 补两个配置项与一条排错。
- 冒烟第 7 节加 3 项:ffprobe/ffmpeg 解析、坏路径被拒(共 79 项全通过)。

顺带修一个真 bug:smoke 里在函数内 `import os` 导致同名局部化,前面的 `os.path.join`
抛 UnboundLocalError(测试当场抓到,已删该 import 并留注释)。

验证:配置自检解析到 `H:\Program Files\ffmpeg\bin\{ffmpeg,ffprobe}.EXE`;
`probe_duration_seconds(punch.mp4) = 75.3s`;对比视频用配置的 ffmpeg 重新合成成功(12.5 MB);
`tests/smoke.py` 79 通过 / 0 失败。

## 1.0.6.1

查"打包后没有角色 FBX"这件事，结论要更正：**管线本身没问题**。

- 复现：完整日志下重跑一次，`unity/Dog_001_character.fbx` 正常生成（0.14 MB），
  `角色:` 与 `FBX export starting` 两行都在。之前那个缺角色的目录，
  是我用 `| tail -2` 过滤输出、进程被打断留下的残次品，不是代码缺陷。
- 真缺口是"打包完不检查"。`unimate-loop.sh` 第 3 步后加自检：
  `unity/` 存在但没有 `*_character.fbx` 时打印警告，并给出单独重跑该步的命令。
  自检已实测：正常跑不触发（0 次），删掉角色后能触发。

## 1.0.6.0

把"两版交付"从一次性脚本变成产线能力（此前只有我在 tmp 里手写脚本做过，仓库无法复现）。

- 新增 `pipelines/unimate/tools/deliver_pack.py`：一条命令产出
  `anim/`（循环版，自动挑真实周期 + 接缝最接近 1 的那条）、
  `full/`（完整序列：原地版 `*_full.fbx` + 带位移 `*_full_motion.fbx`）、
  `full/cycle_candidates.txt`（候选循环帧号）、`<名>_character.fbx` 与 `action.json`。
- 新增 `pipelines/unimate/scripts/unimate-pack.sh` 作为入口。
- 角色本体：循环目录里没有时，会在循环目录与采样目录下递归找 `*_character.fbx`；
  仍没有就明确警告"去 rig 目录用 GLB 建 Avatar"，不再静默缺文件。
- 冒烟测试 56 → **59 项**：新增两版交付的挑片逻辑（gait 解析、真周期优先）。
- AGENTS §9 与产线 README 补上打包命令。

## 1.0.5.9

动补产线出**操作手册**,并把 punch 的 v3 升为正式条目。

- 新增 `docs/动补操作手册.md`:配置项全表、**尺度怎么给**(焦距/距离/启发式 + 针孔换算)、
  9 个可直接抄的命令配方、每个工具的参数总表、交付契约字段、排错表、已知边界。
  `Motion2MixamoRig/README.md` 顶部加了指向它的链接。
- `outputs/video_cap/cap_punch_v3/`:补齐 `action.json`(`name=cap_punch`, 当前版本)、
  `mixamo_character_grounded.glb/.fbx`(落地 937 帧陷地 → 0)。
  原 v2 改为 `name=cap_punch_v2` 作对照;索引现在有两条 capture:
  `cap_punch`(v3,脚锁 13.4cm)与 `cap_punch_v2`(脚锁 16.8cm)。

验证:`action_index.py` 的 `capture=2`;`tests/smoke.py` 73 通过 / 0 失败。

## 1.0.5.8

补两个对照用的辅助工具,并首次出 **v2/v3 并排对比视频**。

- `Motion2MixamoRig/tools/plot_trajectory_compare.py`:读两次 run 的 `skeleton_motion.npz`,
  画俯视轨迹(世界 XZ)与髋部高度随时间,标注各自位移;标签用英文(matplotlib 默认字体无中文字形)。
- `Motion2MixamoRig/tools/make_comparison_video.py`:把两次 run 的 `mixamo_character.mp4`
  并排合成一个 mp4,标签用 PIL 预生成 PNG 再 overlay —— 避开 Windows 下 ffmpeg drawtext
  字体路径的冒号转义坑。
- 实测(punch.mp4,75.3s):启发式焦距 travel **0.62m** / 脚锁 2.94–16.77cm / 穿模 77 帧;
  按距离 3.4m 反推焦距(~1481px)travel **0.50m** / 脚锁 2.38–13.39cm / 穿模 88 帧、最深 5.39cm。
  产物:`outputs/video_cap/cap_punch_v3/{compare_v2_v3.mp4,trajectory_compare.png}`。
- AGENTS §10 里 m2mr 侧冒烟条数 61 → 70。

## 1.0.5.7

动补尺度:**可以让用户直接给"人到相机的距离"**,不必知道焦距。

- 背景:GVHMR 的绝对深度由**焦距**决定;没给焦距时按 ~43mm 等效估,手机主摄
  (约 26mm)的深度会高估约 65%(实测同一段片子:给 f_px=1400 世界位移 32.6cm,
  启发式 45.8cm;而骨盆→头的 60.1cm 不变 —— 焦距只影响位移/深度,不影响姿势)。
- 新增 `Motion2MixamoRig/tools/camera_distance.py`:用 YOLO 量画面里人的像素身高 s,
  按 `f_px = s × 距离 ÷ 真人身高` 反推焦距。
- 入口 `motion2mixamo_command.py` 新增参数(委派前摘掉,不污染 m2mr CLI):
  `--distance <米>`、`--person-height <米,默认 1.70>`、`--focal-pixels <px>`。
  优先级:**焦距 > 距离 > 启发式**;两者都没有会明确告警。
- 配置键新增 `MOTION2MIXAMO_DISTANCE_METRES`、`MOTION2MIXAMO_PERSON_HEIGHT_METRES`。
- 冒烟第 7 节新增 4 项:换算数值、线性关系、非法参数报错;总数 61 → **70**。
- 文档:`Motion2MixamoRig/README.md` 增"尺度怎么给(焦距 or 距离)"一节。

实测(punch 8 秒段):像素身高 747.7px(5 帧中位数)→ 距离 3.40m / 身高 1.75m
→ 焦距 **1453 px** → 注入后 foot lock 1.4/7.3cm,跑通。

## 1.0.5.6

两件事:§10 补一条协作约定;动补落地测量**向量化**,并加一个可选的慢测入口。

- `AGENTS.md` §10 补**提交信息格式**:`type: 一句话说明，vX.Y.Z.W`(feat/fix/refactor/test/docs/chore),
  一次提交只做一件事。(git status 先看、只 add 自己文件、不用 `-A`、契约出处 `core/action_schema.py`
  这几条上一版已存在,本次未重复添加。)
- `Motion2MixamoRig/tools/ground_character_on_floor.py`:`measure_lowest_vertex_per_frame`
  改为**按帧块向量化**(默认 32 帧/块,只算插值后的 y 一行,不构造完整 (顶点,4,4) 矩阵)。
  实测 cap_punch_v2(2259 帧):**11.9s → 4.3s(2.7 倍)**,与参考实现逐帧偏差 **0.00000 mm**。
  中途踩坑:第一版用 `rows[..., :3] @ positions.T` 做成了 (V,V) 矩阵乘,已改为
  `np.einsum("fvj,vj->fv", ...)` 并加注释。
- 新增 `tests/slow.py`(手动跑,不进 smoke):在真实 GLB 上对照向量化实现与逐帧完整蒙皮,
  断言逐帧偏差 < 1 微米、无穿地帧,并打印两个实现的耗时。缺 GLB 或换了解释器则整体跳过。

验证:`python tests/slow.py` → 3 通过 / 0 失败(偏差 0.00000 mm,2.7 倍);
`tests/smoke.py`(m2mr)61 通过、`bash tests/smoke.sh`(UniMate)48 通过,均 0 失败。

## 1.0.5.5

动补产线补**自动化测试**(审核遗留 P1-7),并修掉测试暴露的一个真 bug。

- `tests/smoke.py` 新增第 7 节"动补工具",13 项断言:
  · 落地偏移:着地帧最低点归零、任何帧不穿地、`--always-ground` 每帧贴地;
  · GLB 读写往返 + Hips translation 通道定位(字节偏移/步长/分量数)+ 写回偏移量;
  · 机位融合:25° 旋转 + 1.08 缩放的合成点云能被拟合回来(残差 2.7e-15),恒等输入给单位变换;
  · 动补契约:`capture` 合法、未知来源被拒。
- 修复真 bug:`ground_character_on_floor.py` 的 `read_glb` / `write_glb` 原来只接受 Path,
  传字符串会在 `path.write_bytes` 处 AttributeError。现在两个入口都接受 `str | Path`。
- 冒烟增加**环境跳过**:动补工具需要 m2mr 的解释器(numpy + 引用库),在 UniMate 环境里
  第 7 节打印 `[skip]` 与正确跑法,不记 FAIL —— 否则 UniMate 侧冒烟会长期红。
- AGENTS §10 补两行:两套解释器怎么各跑一遍冒烟。

验证:`Motion2MixamoRig\.venv\Scripts\python.exe tests\smoke.py` → **61 项通过 / 0 失败**;
`bash tests/smoke.sh` → **48 项通过 / 0 失败**(第 7 节跳过)。

## 1.0.5.4

动补产线**去硬编码**:路径改配置驱动(审核发现 3 处写死 `H:\aiworks\motionPrj\Motion2MixamoRig`)。

- 新增 `Motion2MixamoRig/tools/motion2mixamo_config.py`:统一解析路径与可执行文件,
  顺序为 **环境变量 > Motion2MixamoRig/config.env > 从当前工作目录逐级向上找(认含 motion2mixamorig/ 的目录)
  > 明确报错**。不再回落到假路径;找不到时打印三种配法。
- 新增 `Motion2MixamoRig/config.example.env`(模板,入库)与 `config.env`(本机,不入库)。
  可配:`MOTION2MIXAMO_HOME / _PYTHON / _ASSETS_VIDEO / _DEFAULT_RIG / _OUTPUT_ROOT / _FOCAL_PIXELS`、`BLENDER_EXECUTABLE`。
  自检命令:`python tools/motion2mixamo_config.py`。
- `run_batch_captures.py`:
  · 默认交付根改为 `outputs/video_cap`(原 `outputs/motion2mixamo/batch` 与新约定不符);
  · 新增 `--device`(原来写死 cuda)与 `--python`(默认取配置,并校验存在,缺了就报错不猜);
  · 批量报告改落 `outputs/video_cap/_batch_reports/`,不再与动作目录混放;
  · 启动时打印"引用库 / 解释器 / 设备 / 交付根"四行,便于核对。
- `ground_character_on_floor.py`、`fuse_camera_views.py`:改为经 config 导入引用库。
- `motion2mixamo_command.py`:没提供焦距时**明确告警**(世界尺度按 43mm 估算),不再静默。
- 文档:`Motion2MixamoRig/README.md` 增加"配置"一节(解析顺序 + 配置项表)。

验证:`bash tests/smoke.sh` 42 项全通过;五个工具 `py_compile` 通过;
配置在三种启动目录下解析正确(工程根 / 系统临时目录 / 引用库子目录);
批量冒烟(8 秒片)按默认配置跑通并判 PASS。

## 1.0.5.3

审核后 P1 两项。

- **拆 `make_loop.py`**（原 470 行、12 个参数、混了四件事）：
  - `cycle_search.py`（236 行）：找周期。`CycleOptions` / `CycleChoice` 两个数据类，
    `choose_cycle()` 收敛"按脚 / 按旋转 / 静止保护 / 候选打分"四种决策。
  - `loop_cut.py`（126 行）：切片段。`cut_loop` / `seam_metrics` / `foot_seam` / `loop_verdict`。
  - `make_loop.py`（228 行）：只剩 CLI 与报告；旧名字（`make_loop`、`find_cycle_feet` 等）
    仍从这里导出，外部调用与测试不用改。
  验证：同一批 Dog 采样，重构前后 `loop_report.json` **逐字段一致**（唯一允许的差异见下条）。
- **`foot_seam_ratio` 语义修正**：整段收拢（head-hold）时首尾被强行拉平，原值恒为 0.0，
  读起来像"接缝完美"。现在返回 `null`，判定文案由 `loop_mode` 说明是"停一帧"。
- 冒烟测试扩到 **42 项**：新增切循环语义（周期模式 / 收拢模式 / 脚接缝为 null）、
  判定优先级（脚差太多优先报警）、拆分后的模块边界（`cycle_search` 不依赖 `loop_cut`、
  `loop_cut` 不负责找周期、`make_loop` 仍导出旧名）。
- AGENTS §10 补一条：改算法去 `cycle_search.py`，改切法去 `loop_cut.py`，
  `make_loop.py` 只做编排。

## 1.0.5.2

代码审核后补 P0 三项（审核报告见会话记录）。

- **新增冒烟测试** `tests/smoke.py` + `tests/smoke.sh`：26 项断言，约 5 秒。
  覆盖关节识别（Mixamo / 四足 / 鸟）、循环检测（合成周期 20 帧）、静止保护、
  动作契约字段、动作索引重名检测、工具可导入。测试当场抓出一个语义问题：
  两足与鸟类都被归为"后肢"，已在 `rig_joints.py` 文档里写明（行为不变）。
- **版本号统一**：`unimate-import-clip.sh` 里写死的 "1.0.1.0" 改为读 `VERSION`；
  `add_root_spin.py` 里写死的 "1.0.0.6" 改为 `pipeline_config.version()`。
- **禁止静默失败**：`unimate-pipeline.sh` 体检读不到关节数、精简后读不到输出文件时
  直接 `exit 4/5` 并说明怎么单独复查，不再回落成 -1 继续跑。
  已用假 FBX 实测：输出"体检失败：读不到关节数…"并返回 4。
- AGENTS 第 10 节与操作手册加入"改完先跑 `bash tests/smoke.sh`"。

## 1.0.5.1

视频动补的交付落位与契约对齐(用户 2026-11-07 定:动补成品放**动补自己的目录**)。

- 新增约定:视频动补交付放 `outputs/video_cap/<cap_*>/v2`,不混进 `outputs/actions/`。
  理由:actions 下是模型与库两条产线的交付,质量语义是循环接缝/四肢幅度;
  动补的语义是自穿插/脚锁/落地,混在一起索引表读不出重点。
- `core/action_meta.py`:`--source` 增加 **`capture`**(视频动补),新增 `--capture-run`,
  从 `run.json` + `diagnostics.json` 填 qa(帧数、fps、穿模帧与占比、最深、脚锁均/最大、是否已落地)。
  动补不写循环接缝字段。
- 首个交付:`outputs/video_cap/cap_punch_v2/`(punch.mp4 → X_Bot)。
  `action_index.py` 已收录,`by_source` 变为 capture=1 / library=10 / model=9。
- `core/action_index.py`:qa_of() 认识 motion_capture(显示 穿模占比/最深/脚锁),
  帧列在顶层缺失时回落到 qa.frames。索引行现在读作
  cap_punch | capture | X_Bot | 2259 | 否 | 否 | 穿模 3.4% / 最深 5.5cm / 脚锁 16.8cm。
- 文档:`Motion2MixamoRig/README.md` 补"交付落位"一节。

## 1.0.5.0

新增 **m2mr(视频动补)产线**，落点 `Motion2MixamoRig/`（AIGenAnimPrj 专属子目录）。
引用库 `H:\aiworks\motionPrj\Motion2MixamoRig` 保持只读，改动一律在本工程内以包装层实现。

- `tools/motion2mixamo_command.py`：唯一入口。运行时给 `gvhmr.recover` 套一层注入相机焦距
  （`MOTION2MIXAMO_FOCAL_PIXELS` / `MOTION2MIXAMO_FOCAL_MILLIMETRES`）。上游不透出焦距，
  按 43mm 等效估深度会高估约 65%。同时修正了一个顺序坑：必须先导出 `GVHMR_BODY_MODELS`
  再 import gvhmr，否则会去 site-packages 找体模而报 "body model not found"。
- `tools/ground_character_on_floor.py`：按 GLB 自身蒙皮逐帧算**全部顶点**最低 y，着地帧压到 0、
  非着地帧插值并夹紧不低于 0。实测 punch 片：陷地 952 帧 → 0 帧，最低点恒为 0。
- `tools/run_batch_captures.py`：批量跑素材 + 质检门禁（FAIL 穿模≥15% 或最深≥8cm 或脚锁≥30cm），
  出 markdown + csv 报告，落地修正自动串在其中。
- `tools/fuse_camera_views.py`：双机位融合。姿态（root-relative Procrustes）与根轨迹分开拟合，
  报告拆 `pose_rms_cm` / `root_rms_cm`。自测：恒等 0.00cm；模拟第二机位能还原缩放 0.9237（真值 0.9259）。
- `tools/blender/`：glb → 二进制 FBX（Unity 原生导入）；带 z=0 地板的落地对照渲染。
- 对引用库焦距补丁存档于 `Motion2MixamoRig/tmp/motion2mixamorig_focal_patch_v1.diff`
  （如需并入库内实现，先 fork 引用库）。

依据：合格素材 punch 穿模 3.4% / 脚锁 2.9cm；不合格素材（2×2 合成片裁剪）穿模 47% / 脚锁 29.6cm。

## 1.0.4.6

- **完整序列也做原地化**：`full/` 默认给原地版（`*_full.fbx`），带根位移的原版保留为
  `*_full_motion.fbx`。实测首尾水平位移 Tiger run 0.779 → 0.034、Dog run 0.262 → 0.005、
  Horse walk 0.096 → 0.014（Tiger/Horse 的 walk/run 是 160 帧长序列）。
- 新增 `docs/目录重构方案.md`：按能力分目录（core / pipelines/{unimate,library,m2mr}），
  并指出一个命名坑——内部目录别叫 `UniMate`，会和外部只读的上游仓库 `UNIMATE_HOME` 混淆。
- 用户反馈 Horse 的循环动作可接受；Tiger/Horse 的 walk 与 run 仍以完整序列 + 候选帧号为准。

## 1.0.4.5

按用户要求：**每个循环动作出两版**，供人工在完整序列里自己找循环。

- 交付包结构改成 `anim/`（循环处理版）+ `full/`（未处理的完整序列）。
- Tiger / Horse 的 walk、run 用 `motion_expand` 串 3 段做成 **160 帧**完整序列
  （60 帧常放不下一个完整周期，人工也难找"两帧相同"）；其余仍是 60 帧。
- 新增 `tools/cycle_candidates.py`：列出一条动作的候选循环区间（起点/结束帧号、
  脚差、相当于几倍步长），写进每个包的 `full/cycle_candidates.txt`，
  人工可直接按帧号切。
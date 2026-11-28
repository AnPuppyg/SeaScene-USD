# 水下 USD 场景生成与通用资产平台 — 完整使用教程

本教程面向实验室同学及二次开发者，介绍如何配置环境、导入外部 3D 模型、通过中文/LLM 描述自动生成水下 USD 场景、导出跨机器便携包，以及运行水下光学/成像声呐与物理仿真验证。

---

## 1. 环境准备

### 1.1 基础要求
- **操作系统**：Ubuntu 22.04（推荐）
- **仿真与 USD 环境**：
  - [NVIDIA Isaac Sim 4.5.0](https://docs.isaacsim.omniverse.nvidia.com/)（提供 `pxr` OpenUSD 库与 RTX 渲染）
  - 可选：[OceanSim v4.5.0](https://github.com/umfieldrobotics/OceanSim)（水下光学相机与原生成像声呐）
  - 可选：MarineGym（用于 `BlueROV` 6 推进器水动力物理仿真）

### 1.2 修改本机路径配置
打开 `scripts/run_python.sh` 和 `scripts/run_usd_python.sh`，将其中两处路径改为你本机的实际路径：
- `ISAACSIM_PATH`：指向你的 Isaac Sim 4.5 安装目录
- Python 解释器路径：指向你的 Conda 环境或 Isaac Sim 自带的 `python.sh`

验证 `pxr` 环境是否就绪：
```bash
bash scripts/run_usd_python.sh -c "from pxr import Usd; print('OpenUSD OK:', Usd.GetVersion())"
```

---

## 2. 准备与扩展本地资产库

### 2.1 资产统一规范
本平台中所有可被自动布局的本地 USD 资产均遵循同一契约：
- 单位：`metersPerUnit = 1.0`（米制），坐标系：`upAxis = 'Z'`（Z 轴朝上）
- 原点：底面中心位于 `(0, 0, 0)`（放到海床上 `(x, y, z_seabed)` 即可精准贴地）
- 层级：
  - `/Asset/Visual`：带 PBR 材质（含法线贴图）的高精视觉网格（贴图用相对路径）
  - `/Asset/Collision`：启用 `UsdPhysics.CollisionAPI` 的低模碰撞体（`purpose = 'guide'`）
  - `/Asset/Acoustic`：声学属性（`acoustic:reflectivity`）及面向重资产的简化声学网格 `/Asset/Acoustic/AcousticMesh`（`purpose = 'proxy'`）
- 元数据登记在资产包根目录的 `catalog.json` 中。

### 2.1.1 构建光学 / 声学双网格资产包（加速声呐射线追踪）
针对含数十万至百万三角面的高模资产（如海岸礁石 81.3 万面、宝箱 10.3 万面），可使用内置体素聚类抽稀打包器自动生成约 1 万面的声学简化网格（兼顾声呐射线追踪速度与表面起伏细节）：

```bash
bash scripts/run_usd_python.sh scripts/build_dual_mesh_asset_pack.py   --output assets/converted/polyhaven-dual-mesh-v2
```

### 2.2 导入任意外部 USD / glTF 模型（如师兄给的资产、Blender 导出模型）
只需一条命令即可自动完成单位/Y-up→Z-up 轴向转换、底面归零、碰撞盒生成、声学反射率标记并注册进 `catalog.json`：

```bash
bash scripts/run_usd_python.sh scripts/ingest_asset.py \
  --source /path/to/your_model.usdc \
  --id lab_sonar_beacon \
  --pack-dir assets/converted/polyhaven-pack-20261128-v1 \
  --material-type metal \
  --tags-zh 声呐信标 水下信标 \
  --tags-en sonar_beacon beacon
```

常用参数说明：
- `--material-type`：`metal`(0.92) / `rock`(0.75) / `concrete`(0.72) / `plastic`(0.50) / `wood`(0.45) / `sand`(0.35)，也可用 `--reflectivity 0.8` 手动指定。
- `--collider`：`box`（默认）或 `cylinder`（适合圆桶/柱体）。
- `--scale` / `--rotate-xyz`：导入时做尺度或姿态校准。

入库后，无需修改任何代码，**文本解析器和 LLM 规划器会自动识别这个新资产**！

---

## 3. 从自然语言生成七层水下 USD 场景

### 3.1 离线规则模式（零 API 成本，秒级生成）
```bash
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner rule \
  --no-robot \
  --prompt "一个20x16米近岸地形起伏海底场景，中央有一个水下涵洞，左侧有一个人工鱼礁和一条海底管线，围绕人工鱼礁散落三个木桶，右侧有一个导管架、一个海洋浮标和成排三个塑料箱，涵洞后方放置一个目标救生圈。" \
  --seed 606 \
  --output outputs/my-underwater-scene \
  --preview
```

当前支持的关键语义：
- **场景尺寸与地形**：`20x16米`、`大型`/`紧凑`、`地形起伏`/`起伏沙地`/`沙丘`
- **水质预设**：`清澈`(`clear`)、`近岸`(`coastal`)、`浑浊`/`低能见度`(`turbid`)
- **6 类 G1 参数化结构**：`水下涵洞`、`人工鱼礁`、`导管架`、`悬挂绳索`、**`水下洞穴`/`溶洞`**（高起伏 3D 拱形岩石网格 + 精确网格碰撞）、**`大坝水闸`/`混凝土墙`/`桩基群`**
- **复合结构与道具**：`海底管线`（4 段法兰自动贴合）、`穿行门架`、`礁石`、`木桶`/`旧木桶`、`木箱`、`塑料箱`、`海洋浮标`、`救生圈`、`宝箱`、`塑料瓶`、`塑料袋`/`包装盒`、`塑料垃圾带`（支持多尺寸随机散落与三层通用资产解析）
- **空间关系**：`左侧`/`右侧`/`中央`/`远处`/`涵洞后方`/`洞穴后方`/`水闸后方`/`门架后方`、`围绕<锚点>`、`成排`、`散落`
- **操作/抓取任务开关**：追加 `--dynamic-target` 可自动为目标物 `/World/Targets/Target001` 启用 `UsdPhysics.RigidBodyAPI` + `UsdPhysics.MassAPI`（默认 `1.2 kg`）

### 3.1.1 一键快速生成脚本 (`scripts/make_scene.sh`)
无需手动指定输出目录（自动按时间戳创建目录，永不覆盖历史场景）：
```bash
bash scripts/make_scene.sh "一个20x14米近岸起伏沙地场景，中央有一个水下洞穴，左侧有两个旧木桶，洞穴后方放置一个目标救生圈。" --dynamic-target --preview
# 如需生成后直接打开 Isaac Sim GUI 查看，末尾追加 --open：
bash scripts/make_scene.sh "在沙质海床上生成一片废弃塑料垃圾带，包含不同尺寸的塑料袋、瓶子和包装盒，分布不规则。" --open
```

### 3.1.2 批量程序化基准数据集生成 (`scripts/generate_procedural_benchmark.py`)
面向导航/SLAM/三维重建/强化学习泛化评测，支持按 **7 套结构模板 × 3 档难度 (`easy`/`medium`/`hard`)** 批量生成并自动划分 `train`/`val`/`test`（校验 100% 场景唯一性与跨划分零泄露）：
```bash
bash scripts/run_usd_python.sh scripts/generate_procedural_benchmark.py   --output outputs/procedural-benchmark-v1   --seeds-per-cell 2   --dynamic-target
```

### 3.2 接入大模型自由长文本模式（DeepSeek / 通义千问 / OpenAI / Ollama）

**DeepSeek 示例**：
```bash
export DEEPSEEK_API_KEY="sk-xxxx"
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner llm --no-robot \
  --prompt "我想搭一个低能见度海域的海洋牧场巡检场景，海底有沙丘起伏，中间放一组悬挂绳索，左侧放人工鱼礁并在周围散落三个木桶，右侧放海洋浮标和成排两个木箱，远处藏一个宝箱作为搜索目标。" \
  --seed 808 --output outputs/my-llm-scene --preview
```

**本机 Ollama 示例（免 API Key）**：
```bash
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner llm --no-robot \
  --base-url http://localhost:11434/v1 --model qwen2.5:7b \
  --prompt "你的任意中文或英文长段水下场景描述" \
  --output outputs/my-ollama-scene --preview
```

### 3.3 输出目录结构说明
每个生成的场景目录包含 7 个标准 USD 子层与完整可追溯记录：
- `scene_standard.usda`：完整七层组合入口（含 ROV 挂点与传感器接口）
- **`environment_only.usda`**：**纯环境入口（不含任何机器人，推荐实验室共享使用）**
- `seabed.usda`：沙地海床（平面或起伏网格碰撞）+ 蓝绿水下穹顶光 + 生态层（海草/珊瑚/碎石/气泡）
- `structures.usda` / `targets.usda` / `sensors.usda` / `ground_truth.usda` / `base.usda`
- `scene_spec.json` / `layout_solution.json` / `verification.json` / `layout_preview.png`

---

## 4. 导出自包含便携包（发给实验室其他电脑）

直接拷贝 `outputs/my-underwater-scene` 会丢失外部贴图引用。使用便携导出器一键打包所有依赖层与贴图：

```bash
bash scripts/run_usd_python.sh scripts/export_portable_bundle.py \
  --scene outputs/my-underwater-scene/environment_only.usda \
  --output outputs/my-portable-bundle
```

导出的 `my-portable-bundle/` 内部全部为相对路径（并自动校验零缺失依赖 + 生成 `manifest.json` 哈希清单）。将该文件夹直接拷贝到任意装有 Isaac Sim 的机器上，打开其中的 `environment_only.usda` 即可看到完整的 PBR 材质、水下光效与物理碰撞体。

---

## 5. Isaac Sim GUI 查看、水下光学/声呐与物理仿真

### 5.1 一键在 Isaac Sim GUI 中打开场景
```bash
bash scripts/open_in_isaac.sh outputs/my-underwater-scene
# 切换到 ROV 第一视角：
bash scripts/open_in_isaac.sh outputs/my-underwater-scene --view rov
```

### 5.2 无头 RTX 三视角渲染
```bash
bash scripts/run_python.sh scripts/render_standard_scene_isaac.py \
  --scene outputs/my-underwater-scene/scene_standard.usda \
  --output outputs/my-underwater-scene/isaac_rtx
```

### 5.3 OceanSim 三档水下光学（clear/coastal/turbid）+ 原生成像声呐采样
```bash
bash scripts/run_python.sh scripts/capture_oceansim_sensors.py \
  --scene outputs/my-underwater-scene/scene_standard.usda \
  --output outputs/my-underwater-scene/oceansim_sensors
```
输出 `optics_acoustics_panel.png`（总对比图）、三档水质 PNG、原生声呐图 `imaging_sonar.png` 及原始 `.npy` 分箱矩阵。

### 5.4 MarineGym 真实 ROV 物理穿行验证
```bash
bash scripts/run_python.sh scripts/run_text_scene_physics_nav.py \
  --scene-dir outputs/my-underwater-scene \
  --output outputs/my-underwater-scene/physics_nav
```
输出 `physics-nav-report.json`（含到达状态、碰撞次数、最大接触力、涵洞穿行步数）及 `physics_nav_trajectory.png`（XY + XZ 剖面轨迹图）。

---

## 6. 运行单元测试

```bash
bash scripts/run_usd_python.sh -m unittest discover -s tests -v
```

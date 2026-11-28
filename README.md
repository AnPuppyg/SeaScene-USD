# Underwater USD Scene Generator

一个面向水下具身智能与海洋机器人仿真的 **文本/LLM 驱动水下 USD 场景与通用资产平台**（基于 OpenUSD、NVIDIA Isaac Sim 4.5、OceanSim 与 MarineGym）。

支持从**自然语言描述（中文/英文）+ 本地 USD/glTF 资产库**自动生成物理校验通过的**七层标准水下 USD 场景**，并支持一键导出**无机器人依赖的自包含便携资产包**（拷到实验室任意电脑即可在 Isaac Sim 打开）、三档水下光学渲染、原生成像声呐采样及真实 ROV 物理穿行验证。

---

## 效果展示

| 水下丰富生态场景（Isaac Sim RTX） | ROV 机载视角穿行中空涵洞 |
| :---: | :---: |
| ![Overview](docs/images/01_underwater_overview_rtx.png) | ![ROV POV](docs/images/02_rov_culvert_pov.png) |

| OceanSim 三档水下光学 + 原生成像声呐 | MarineGym 真实 BlueROV 零碰撞穿行涵洞 |
| :---: | :---: |
| ![Optics and Sonar](docs/images/03_oceansim_optics_sonar.png) | ![Physics Nav](docs/images/04_physx_culvert_traversal.png) |

| 密闭岩石洞穴 ROV 穿行视角（高起伏网格） | 大坝水闸 + 混凝土墙 + 桩基群场景 |
| :---: | :---: |
| ![Underwater Cave](docs/images/05_underwater_cave_rov_pov.png) | ![Dam Sluice](docs/images/06_dam_sluice_piles_rtx.png) |

---

## 核心特性

1. **统一水下 USD 资产规范与通用入库 (`scripts/ingest_asset.py`)**
   - 统一 `metersPerUnit=1`、`upAxis='Z'`、底面中心原点（`z_min=0`）、`/Asset/Visual` + `/Asset/Collision` + `/Asset/Acoustic`（含单资产声学反射率）。
   - 支持任意外部 `.usd/.usda/.usdc/.gltf` 一键归一化并注册到 `catalog.json`。
2. **混合资产库：光学/声学双网格 PBR + 6 类 G1 参数化水下结构**
   - 内置 Poly Haven CC0 双网格资产打包器（`build_dual_mesh_asset_pack.py`）：重资产自动体素聚类抽稀生成 `/Asset/Acoustic/AcousticMesh`（如 81.3 万面礁石抽稀至 ~1 万面，加速 81×，兼顾光学法线贴图与声学射线追踪速度）。
   - 内置 6 类 G1 参数化水下结构：**人工鱼礁**、**海洋平台导管架**、**中空水下涵洞**、**悬挂绳索架**、**密闭岩石洞穴（高起伏三角网格）**、**大坝水闸+混凝土墙+桩基群**（逐构件碰撞，保留内部可穿行空间）。
   - 支持 `--dynamic-target` 开关，为目标物自动启用 `RigidBodyAPI` + `MassAPI`，直接服务于水下抓取/操作类任务；支持 `generate_procedural_benchmark.py` 批量程序化生成 train/val/test 零泄露数据集。
3. **LLM / 规则双模式文本到场景 (`scripts/generate_from_text.py`)**
   - 支持 DeepSeek / 通义千问 / OpenAI / 本机 Ollama（纯 Python 标准库，无额外依赖），无 Key 时自动降级离线规则解析器。
   - 支持丰富空间语义：**区域（左/右/中央/远处/涵洞后方）**、**围绕（`around`）**、**成排（`in_row`）**、**散落（`scattered`）**、**管线法兰零间隙拼接**、**起伏沙地网格碰撞（`undulating`）** 及 **ROV 半径膨胀 2D A\* 可达性校验**。
4. **实验室级可移植交付 (`scripts/export_portable_bundle.py`)**
   - 每个场景同时生成完整 `scene_standard.usda` 与无机器人依赖的 `environment_only.usda`。
   - 一键打包所有子层 USD 与 2K 贴图为全相对路径自包含目录（附 `manifest.json` SHA256），发给实验室任意同学即可直接加载自己的 ROV/AUV/机械臂。
5. **水下环境、光学、声学与物理闭环**
   - 场景内置蓝绿水下穹顶光、远景海床裙边与海草/珊瑚/碎石/气泡生态层。
   - 内置 `open_in_isaac.sh` 一键 GUI 查看、`capture_oceansim_sensors.py` 三档水质相机与成像声呐、`run_text_scene_physics_nav.py` 真实 PhysX 穿行验证。

---

## 快速开始

详细安装、资产导入、LLM 配置与实验复现步骤请参阅 **[完整使用教程 (docs/TUTORIAL.md)](docs/TUTORIAL.md)**。

```bash
# 1. 一键从中文描述生成水下七层 USD 场景（自动时间戳目录，离线 CPU，无需 GPU/Key）
bash scripts/make_scene.sh "一个20x16米近岸起伏沙地场景，中央有一座大坝水闸，左侧有一条海底管线和一片礁石，右侧有两个木桶，水闸后方放置一个目标塑料瓶。" --dynamic-target --preview

# 或直接调用底层 CLI（支持 --dynamic-target 开启可抓取刚体目标、--render-isaac、--open）
bash scripts/run_usd_python.sh scripts/generate_from_text.py   --planner rule --no-robot --dynamic-target   --prompt "一个20x14米近岸起伏沙地场景，中央有一个水下洞穴，左侧有两个旧木桶，洞穴后方放置一个目标救生圈。"   --seed 701 --output outputs/demo-cave --preview

# 2. 批量程序化生成基准数据集（7 模板 × 3 难度，train/val/test 零泄露）
bash scripts/run_usd_python.sh scripts/generate_procedural_benchmark.py   --output outputs/procedural-benchmark --seeds-per-cell 2

# 3. 导出可发给实验室任意电脑的自包含便携包
bash scripts/run_usd_python.sh scripts/export_portable_bundle.py   --scene outputs/demo-cave/environment_only.usda   --output outputs/demo-cave-portable

# 4. 一键在 Isaac Sim GUI 中打开查看
bash scripts/open_in_isaac.sh outputs/demo-cave
```

## 目录结构

```text
├── configs/                  # OceanSim 三档水质参数 (clear/coastal/turbid)
├── docs/
│   ├── TUTORIAL.md           # 完整使用与二次开发教程
│   └── images/               # 渲染、声呐、洞穴、大坝与物理验证展示图
├── scripts/
│   ├── build_polyhaven_asset_pack.py      # Poly Haven glTF 批量标准化打包
│   ├── build_dual_mesh_asset_pack.py      # 光学/声学双网格资产打包（体素抽稀）
│   ├── ingest_asset.py                    # 通用外部 USD/glTF 一键入库工具
│   ├── make_scene.sh                      # 文本生成一键封装脚本（自动目录命名）
│   ├── generate_from_text.py              # 文本/LLM -> 七层水下 USD 核心入口
│   ├── generate_procedural_benchmark.py   # 7 模板 × 3 难度程序化批量基准生成器
│   ├── export_portable_bundle.py          # 自包含便携 USD 场景打包器
│   ├── open_in_isaac.sh                   # 一键 Isaac Sim GUI 预览
│   ├── render_standard_scene_isaac.py     # 无头 RTX 三视角渲染
│   ├── capture_oceansim_sensors.py        # OceanSim 水下光学 + 成像声呐采集
│   └── run_text_scene_physics_nav.py      # MarineGym 真实 ROV 物理穿行验证
├── src/underwater_scene/     # 核心 Python 包（含 acoustic_mesh、g1_parametric_assets、asset_resolver 等）
└── tests/                    # CPU 单元测试套件（含双网格、洞穴/大坝、程序化批量测试）
```

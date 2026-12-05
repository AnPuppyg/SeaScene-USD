# Underwater USD Scene Generator（水下具身智能 USD 场景与资产平台）

> **一句话说明这个工程是干什么的**：
> 这是一个面向海洋机器人与水下具身智能的 **OpenUSD 水下资产库 + 程序化/中文描述一键场景生成器**。它能直接生成**带法线贴图（光学真实）、带几何起伏与简化声学网格（声呐真实不卡顿）、无机器人耦合、拷到任意电脑都能直接打开**的水下 USD 场景，服务于组内的 **导航、SLAM、三维重建、水下操作抓取** 以及后续 **水下 VLA** 研究。

---

## 一、这个工程有什么用？（解决什么痛点）

| 组内常见痛点 | 本工程的解决方案 |
| :--- | :--- |
| 网上找的 3D 模型单位乱、Y-up/Z-up 不统一、没碰撞体、直接放进仿真会穿模 | 内置 **13 个已标准化 PolyHaven CC0 双网格 PBR 资产** + **6 类参数化水下结构** + 一键入库脚本 `ingest_asset.py`，统一米制、`Z-up`、底面归零 |
| 光学渲染需要 2K 法线贴图，但百万面高模在 FLS/DVL 声呐光追里极慢；纯方块又在声呐里显得太平 | 重资产内置 **光学/声学双网格**（`/Asset/Visual` + `/Asset/Acoustic/AcousticMesh`）；洞穴（>3,000 面）与大坝水闸（>1,000 面）均为带几何起伏的三角网格 |
| UE5/手动摆场景太费时间，难以批量造不同难度测试集 | 支持 **中文/英文自然语言一键生成**（离线规则或接入 LLM）及 **7 模板 × 3 难度程序化批量生成**（难度单调可控，带 3D ROV 净空 + A\* 可达性检查） |
| 换台电脑就丢贴图、或者场景和特定机器人绑死，别人没法直接用 | 每个场景自动生成无机器人依赖的 **`environment_only.usda`**，并用 `export_portable_bundle.py` 一键打包为全相对路径自包含目录 |

---

## 二、效果展示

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

## 三、开发者环境 & 适用环境说明（必看）

### 1. 开发者实测验证环境
- **操作系统**：Ubuntu 22.04.5 LTS (x86_64)
- **GPU / 驱动**：NVIDIA RTX 4060 Laptop (8 GB VRAM)，NVIDIA 驱动 580.x
- **Python**：Python 3.10.12
- **仿真平台**：NVIDIA Isaac Sim 4.5.0（Standalone）
- **可选扩展**：OceanSim v4.5.0（三档水下光学与成像声呐）、MarineGym（BlueROV 6 推进器动力学）

### 2. 你需要什么环境？（按使用场景对号入座）

| 使用模式 | 适用系统与硬件 | 需要装什么 | 能做什么 |
| :--- | :--- | :--- | :--- |
| **模式 A：纯 CPU 生成与导出场景（最轻量）** | **任意 Linux / macOS / Windows (WSL2)**，**无需显卡、无需 Isaac Sim** | Python 3.10+，`pip install -r requirements.txt`（30 秒装完） | 文本/批量生成水下 USD、3D 净空与 A\* 校验、导入外部模型、导出便携 USD 场景包 |
| **模式 B：接入组内 Isaac Sim 仿真 / 查看效果** | Linux + NVIDIA RTX GPU（建议显存 ≥ 8 GB） | **Isaac Sim 4.5.0**（标准 OpenUSD 亦兼容 4.x/5.x） | 直接加载 `environment_only.usda` 到组内光学雾化 + FLS/DVL 声呐仿真、GUI 预览、无头 RTX 渲染 |
| **模式 C：完整水下感知与物理闭环（可选）** | 同模式 B | 额外安装 OceanSim / MarineGym | 三档水质相机 + 成像声呐采样、BlueROV 物理穿行测试 |

---

## 四、3 分钟保姆级快速上手（复制粘贴就能跑）

### 第 1 步：克隆仓库（已内置全部 13 个标准化 USD 资产与 2K PBR 贴图）
```bash
git clone <你的GitHub仓库地址>
cd underwater-usd-scene-generator
```

### 第 2 步：安装纯 CPU 运行环境（30 秒，无需 Isaac Sim）
```bash
# 推荐新建一个干净的 conda 环境（或直接用现有 Python 3.10+ 环境）
conda create -n usd_gen python=3.10 -y
conda activate usd_gen
pip install -r requirements.txt

# 验证环境（看到 OpenUSD OK 即成功）
bash scripts/run_usd_python.sh -c "from pxr import Usd; print('OpenUSD OK:', Usd.GetVersion())"
```
> **提示**：如果你本机已经装了 Isaac Sim 4.5 且不想 `pip install usd-core`，也可以直接执行 `export ISAACSIM_PATH=/你的/isaac-sim-4.5.0路径`，脚本会自动复用 Isaac Sim 自带的 `pxr` 库！

### 第 3 步：生成你的第一个水下 USD 场景（离线秒出，无需 API Key）
```bash
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner rule --no-robot --dynamic-target \
  --prompt "一个20x16米近岸起伏沙地场景，中央有一座大坝水闸，左侧有一条海底管线和一片礁石，右侧有两个木桶，水闸后方放置一个目标塑料瓶。" \
  --seed 702 --output outputs/demo_dam --preview
```
运行完成后，`outputs/demo_dam/` 里会立刻生成：
- **`environment_only.usda`** ← **组内仿真直接加载这个文件！**（无机器人绑定，直接放进组里自己的 BlueROV / 传感器即可）
- `layout_preview.png` ← 2D 布局与 A\* 路径预览图
- `verification.json` ← 3D 净空、防穿模与 A\* 可达性校验报告

### 第 4 步：一键打包成“拷到哪都不丢贴图”的便携包
如果你想把刚生成的场景发给别人或拷到实验室另一台电脑：
```bash
bash scripts/run_usd_python.sh scripts/export_portable_bundle.py \
  --scene outputs/demo_dam/environment_only.usda \
  --output outputs/demo_dam_portable
```
直接把 `outputs/demo_dam_portable/` 整个文件夹拷走即可，所有子层 USD 和 2K 贴图均为相对路径。

### 第 5 步：批量生成组内 3 大类标准场景包（浅水礁石 / 大坝水闸 / 密闭洞穴）
```bash
# 一键生成 3 大类 × 3 难度 × 2 种子 = 18 个自包含便携场景包 + 3 场景试跑压缩包
bash scripts/run_usd_python.sh scripts/build_lab_scene_pack.py \
  --output outputs/lab_scene_pack_v1
```

---

## 五、直接接入组内 Isaac Sim 仿真库（给师兄师姐看这里）

1. **加载路径**：直接在你的 Isaac Sim 脚本里引用或打开 `environment_only.usda`（不要加载含默认机器人的 `scene_standard.usda`，避免和你自己的机器人冲突）。
2. **光学管线**：所有场景均按 `metersPerUnit=1`、`upAxis='Z'` 规范导出，海床与 PolyHaven 资产自带 2K 漫反射/粗糙度/法线贴图，可直接走 Isaac Sim 渲染 + 水雾后处理。
3. **声学管线（FLS / DVL）**：
   - 重型资产（如礁石）下提供 `/Asset/Acoustic/AcousticMesh`（`purpose='proxy'`，约 1 万面）用于声学光追加速；
   - 洞穴（>3,000 面）与大坝水闸（>1,000 面）已自带几何起伏，声呐回波不会退化为大平板。
4. **操作抓取任务**：生成时加上 `--dynamic-target`，目标物 `/World/Targets/Target001` 会自动附加 `RigidBodyAPI` + `MassAPI`。

---

## 六、详细教程与常见问题排错

更完整的指南（包括 **接入 DeepSeek/通义千问/Ollama 大模型**、**导入外部 `.usdc/.gltf` 模型**、**Isaac Sim GUI 预览与无头渲染**、**OceanSim 声呐采样** 以及 **高频报错 FAQ**），请直接阅读：

👉 **[完整保姆级使用手册与 FAQ（docs/TUTORIAL.md）](docs/TUTORIAL.md)**

---

## 七、目录结构一览

```text
├── requirements.txt                         # 纯 CPU 生成所需极简 Python 依赖
├── assets/
│   ├── converted/polyhaven-pack-20261128-v1/# 已内置 13 个标准化双网格 USD 资产 + catalog.json
│   ├── external/polyhaven-underwater-20261126-v2/ # 配套 2K PBR 贴图（含法线贴图）
│   └── library-v1/                          # 门架基础结构资产
├── configs/                                 # OceanSim 三档水质预设 (clear / coastal / turbid)
├── docs/
│   ├── TUTORIAL.md                          # 完整保姆级教程 + 环境矩阵 + FAQ 排错表
│   └── images/                              # RTX 渲染、声呐、洞穴、大坝、物理穿行展示图
├── scripts/
│   ├── run_usd_python.sh                    # 自动检测 pxr/Isaac 环境的通用启动器（无硬编码路径）
│   ├── run_python.sh                        # Isaac Sim GPU 脚本通用启动器（读取 $ISAACSIM_PATH）
│   ├── generate_from_text.py                # 文本/LLM -> 七层水下 USD 核心入口
│   ├── make_scene.sh                        # 一键生成并在 Isaac GUI 打开的快捷封装
│   ├── build_lab_scene_pack.py              # 一键打包 3 大类 × 3 难度 = 18 个自包含场景包
│   ├── generate_procedural_benchmark.py     # 7 模板 × 3 难度程序化批量基准生成器
│   ├── export_portable_bundle.py            # 自包含便携 USD 打包器（全相对路径 + SHA256）
│   ├── ingest_asset.py                      # 外部 USD/glTF 模型一键标准化入库
│   ├── build_dual_mesh_asset_pack.py        # 光学/声学双网格体素抽稀打包器
│   ├── open_in_isaac.sh                     # 一键在 Isaac Sim GUI 中预览场景
│   ├── render_standard_scene_isaac.py       # 无头 RTX 三视角渲染
│   ├── capture_oceansim_sensors.py          # OceanSim 三档水质相机 + 成像声呐采集
│   └── run_text_scene_physics_nav.py        # MarineGym 真实 ROV 物理穿行验证
├── src/underwater_scene/                    # 核心 Python 包
└── tests/                                   # 自动化单元测试套件
```

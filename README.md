# SeaScene-USD

> 当前版本：**v1.1**（更新记录见 [CHANGELOG.md](CHANGELOG.md)）｜使用中遇到报错、效果问题或有新场景/资产需求，组内同学可直接填飞书反馈表，或在 GitHub Issues 留言。

水下机器人仿真用的 OpenUSD 场景可视化生成与资产管理工具，面向导航、SLAM、三维重建、管道巡检及水下具身智能策略评测任务。

仓库已内置 **13 个标准化 PolyHaven PBR 资产**（含 2K 法线贴图和简化声学代理网格）以及 **8 类参数化水下结构**（DN650 重型海底主干管线、7.8m 倾斜沉船残骸、海洋导管架、密闭起伏岩石溶洞、大坝水闸桩基、中空涵洞、人工鱼礁、水产养殖浮绳挂架），提供 **零额外依赖的本地可视化 Web 工作室（Scene Studio）**、**资产库管理页面** 以及 **带 5 项门控验证（Verification Harness）的自然语言生成**，支持一键导出无机器人耦合的 `environment_only.usda`、`oceansim_water.yaml` 与 `episode_meta.json`。

## 效果预览

| 可视化工作室 · DN650 海底管线 3D RTX 实景 | 自然语言生成 · 5 项门控验证（Harness） |
| :---: | :---: |
| ![Studio Pipeline RTX](docs/images/07_studio_pipeline_rtx.png) | ![Studio Text Harness](docs/images/08_studio_text_harness.png) |

| 生态与障碍布局 (Isaac Sim RTX) | ROV 视角穿行涵洞 |
| :---: | :---: |
| ![Overview](docs/images/01_underwater_overview_rtx.png) | ![ROV POV](docs/images/02_rov_culvert_pov.png) |

| 三档水下光学 + 成像声呐 | BlueROV 物理穿行验证 |
| :---: | :---: |
| ![Optics and Sonar](docs/images/03_oceansim_optics_sonar.png) | ![Physics Nav](docs/images/04_physx_culvert_traversal.png) |

| 起伏岩石洞穴 | 大坝水闸与桩基 |
| :---: | :---: |
| ![Underwater Cave](docs/images/05_underwater_cave_rov_pov.png) | ![Dam Sluice](docs/images/06_dam_sluice_piles_rtx.png) |

## 环境说明

- **开发测试环境**：Ubuntu 22.04 LTS、Python 3.10、RTX 4060 (8GB)、NVIDIA Isaac Sim 4.5.0（可选 OceanSim / MarineGym）。
- **纯 CPU 生成场景 & 可视化工作室**（Linux / macOS / WSL2 均可，不需要显卡和 Isaac Sim）：安装 `requirements.txt` 即可。
- **3D 实景预览 / 仿真接入**：需要 Linux + NVIDIA RTX 显卡 + Isaac Sim 4.5.0，设置环境变量 `ISAACSIM_PATH` 指向安装目录。

## 快速开始

### 1. 安装

```bash
git clone https://github.com/AnPuppyg/SeaScene-USD.git
cd SeaScene-USD
pip install -r requirements.txt
```

如果本机已有 Isaac Sim 4.5，也可以跳过 `pip install`，直接指定：

```bash
export ISAACSIM_PATH=/path/to/isaac-sim-standalone-4.5.0-linux-x86_64
```

### 2. 启动可视化场景生成工作室（推荐）

```bash
bash scripts/run_studio.sh --open-browser
```

启动后浏览器自动打开 `http://127.0.0.1:8765/`，支持：
- **8 类水下预设模板 + 自定义模板保存**：海底管线巡检、海洋导管架、沉船遗迹搜寻、水下溶洞穿行、大坝水闸与桩群、水产养殖挂架、涵洞与人工鱼礁、高密度杂物场。
- **实时连续环境微调**：空间尺寸、海床起伏幅值、连续水体浑浊度（`0.0–1.0`）、光照强度、水下生态开关、同布局三档水质对照批量导出。
- **2D 拖拽布局 + Isaac Sim 3D 实景预览**：右侧画布可直接拖拽物体与 ROV 起点（自动重算海床贴地高度与 A* 航路），一键切换保活无头 Isaac Sim 3D RTX 预览（全局俯视 / ROV 第一视角）。
- **自然语言生成（LLM + 5 项门控验证）**：内置离线规则、本地免费 Ollama（`qwen2.5:3b`）、智谱 `glm-4-flash`（免费）、硅基流动（免费）、DeepSeek 等预设，自动执行「结构白名单 / 米制尺度 / 海床贴地 / A* 可达性 / 光学可视」5 项门控检查与自修复。
- **独立「资产库」页面**：浏览全部已注册资产、拖拽上传本地 `.usd/.obj/.stl/.gltf/.zip`（自动按目标最大米制尺寸归一化校准）、以及 Poly Haven CC0 模型直连下载入库。

### 3. 命令行生成场景 & 导出便携包

```bash
# 离线规则模式（无需 API Key）
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner rule --no-robot --dynamic-target \
  --prompt "在近岸起伏海床中央布置一条重型海底主干管线，两侧散落礁石和两个旧木桶，远处放一个海洋浮标作为巡检目标" \
  --seed 702 --output outputs/demo_pipeline --preview

# 导出自包含便携包（跨机器不丢贴图）
bash scripts/run_usd_python.sh scripts/export_portable_bundle.py \
  --scene outputs/demo_pipeline/environment_only.usda \
  --output outputs/demo_pipeline_portable
```

### 4. 批量生成标准场景包 / 运行单元测试

```bash
# 浅水礁石 / 大坝水闸 / 岩石洞穴 × 3 难度 × 2 种子 = 18 个便携场景
bash scripts/run_usd_python.sh scripts/build_lab_scene_pack.py --output outputs/lab_scene_pack_v1

# 运行全部单元测试
bash scripts/run_usd_python.sh -m unittest discover -s tests -p "test_*.py" -v
```

## 接入 Isaac Sim / OceanSim 仿真说明

- **加载入口**：直接加载 `environment_only.usda`（不含默认机器人，可直接放入组内自己的 ROV/传感器），同目录附带 `oceansim_water.yaml`（水下光学衰减/散射参数）与 `episode_meta.json`（起点、目标点与 A* 参考航路）。
- **坐标与单位**：统一米制、`Z-up`，海床基准面 `Z = 0`。
- **光学与声呐**：PolyHaven 资产及海床自带 2K PBR/法线贴图；重资产（如礁石）在 `/Asset/Acoustic/AcousticMesh` 下提供抽稀后的声学代理网格；洞穴、大坝水闸、重型海管与沉船船体均为参数化高精度几何与完整碰撞体。
- **抓取目标**：开启刚体目标或加上 `--dynamic-target` 后，`/World/Targets/Target001` 会启用 `RigidBodyAPI` 与 `MassAPI`。

## 更多文档

- **可视化生成器（Scene Studio）详细使用说明**（模板、自然语言 5 项门控、2D 拖拽、3D 实景预览、资产库导入与下载）：[docs/STUDIO_GUIDE.md](docs/STUDIO_GUIDE.md)
- **命令行工具、Isaac Sim 仿真接入与常见问题排错**：[docs/TUTORIAL.md](docs/TUTORIAL.md)

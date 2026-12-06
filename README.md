# SeaScene-USD

> 当前版本：**v1.0**（更新记录见 [CHANGELOG.md](CHANGELOG.md)）｜使用中遇到报错、效果问题或有新场景/资产需求，组内同学可直接填飞书反馈表，或在 GitHub Issues 留言。

水下机器人仿真用的 OpenUSD 场景生成与资产整理工具，面向导航、SLAM、三维重建及水下操作任务。

仓库已内置 13 个标准化 PolyHaven PBR 资产（含 2K 法线贴图和简化声学代理网格）以及 6 类参数化水下结构（浅水礁石、大坝水闸桩基、密闭起伏洞穴、涵洞、导管架、悬挂绳索），支持通过中文/英文描述或程序化批量方式生成七层标准 USD 场景，并导出无机器人耦合的 `environment_only.usda` 便携包。

## 效果预览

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
- **纯 CPU 生成场景**（Linux / macOS / WSL2 均可，不需要显卡和 Isaac Sim）：安装 `requirements.txt` 即可。
- **渲染 / 仿真接入**：需要 Linux + NVIDIA RTX 显卡 + Isaac Sim 4.5.0，设置环境变量 `ISAACSIM_PATH` 指向安装目录。

## 快速开始

### 1. 安装（纯 CPU 生成）

```bash
git clone https://github.com/AnPuppyg/SeaScene-USD.git
cd SeaScene-USD
pip install -r requirements.txt
```

如果本机已有 Isaac Sim 4.5，也可以跳过 `pip install`，直接指定：

```bash
export ISAACSIM_PATH=/path/to/isaac-sim-standalone-4.5.0-linux-x86_64
```

### 2. 生成场景

```bash
# 离线规则模式（无需 API Key）
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner rule --no-robot --dynamic-target \
  --prompt "一个20x16米近岸起伏沙地场景，中央有一座大坝水闸，左侧有一条海底管线和一片礁石，右侧有两个木桶，水闸后方放置一个目标塑料瓶。" \
  --seed 702 --output outputs/demo_dam --preview
```

### 3. 导出自包含便携包（跨机器不丢贴图）

```bash
bash scripts/run_usd_python.sh scripts/export_portable_bundle.py \
  --scene outputs/demo_dam/environment_only.usda \
  --output outputs/demo_dam_portable
```

### 4. 批量生成标准场景包 / 跑测试

```bash
# 浅水礁石 / 大坝水闸 / 岩石洞穴 × 3 难度 × 2 种子 = 18 个便携场景
bash scripts/run_usd_python.sh scripts/build_lab_scene_pack.py --output outputs/lab_scene_pack_v1

# 运行单元测试
bash scripts/run_usd_python.sh -m unittest discover -s tests -p "test_*.py" -v
```

## 接入 Isaac Sim 仿真说明

- **加载入口**：直接加载 `environment_only.usda`（不含默认机器人，可直接放入组内自己的 ROV/传感器）。
- **坐标与单位**：统一米制、`Z-up`，海床基准面 `Z = 0`。
- **光学与声呐**：PolyHaven 资产及海床自带 2K PBR/法线贴图；重资产（如礁石）在 `/Asset/Acoustic/AcousticMesh` 下提供抽稀后的声学代理网格；洞穴与大坝水闸均为带表面起伏的三角网格。
- **抓取目标**：加上 `--dynamic-target` 后，`/World/Targets/Target001` 会启用 `RigidBodyAPI` 与 `MassAPI`。

## 更多文档

LLM 接入、外部 USD/glTF 模型入库、Isaac Sim GUI 预览及常见问题排错见 [docs/TUTORIAL.md](docs/TUTORIAL.md)。

# SeaScene-USD 使用说明与常见问题

本文档说明 SeaScene-USD 的环境配置、常用命令、Isaac Sim 仿真接入方式及常见问题处理。

> 如果希望通过浏览器可视化界面生成、拖拽调整、3D 实时预览场景或管理资产库，请优先参阅：[可视化场景生成器（Scene Studio）使用说明](STUDIO_GUIDE.md)。

---

## 1. 工程用途

本工程用于生成和整理水下机器人仿真所需的 OpenUSD 场景与资产，适用于以下任务：

- **导航与避障**：支持 `easy / medium / hard` 三档难度控制、3D 净空检查及 A\* 可达性校验。
- **SLAM 与三维重建**：提供起伏细沙海床、大坝混凝土墙与桩基、起伏密闭岩石洞穴等结构场景。
- **水下操作与抓取**：支持 `--dynamic-target` 选项，为目标物体自动启用 `RigidBodyAPI` 与 `MassAPI`。
- **多模态感知与后续策略研究**：提供 2K PBR/法线贴图、重资产简化声学代理网格以及三档水质/声呐接口。

---

## 2. 环境要求与配置

### 2.1 开发测试环境

- 操作系统：Ubuntu 22.04.5 LTS (x86_64)
- 硬件：NVIDIA RTX 4060 Laptop (8 GB VRAM，驱动 580.x)，16 GB 内存
- 软件：Python 3.10.12、NVIDIA Isaac Sim 4.5.0 (Standalone)
- 可选组件：OceanSim v4.5.0、MarineGym

### 2.2 适用环境与安装方式

按实际需求选择以下两种配置之一：

#### 方式 A：纯 CPU 场景生成与导出

适用于 Linux / macOS / Windows (WSL2)，无需 GPU 和 Isaac Sim。

```bash
conda create -n usd_gen python=3.10 -y
conda activate usd_gen
pip install -r requirements.txt
```

验证安装：

```bash
bash scripts/run_usd_python.sh -c "from pxr import Usd; print('OpenUSD OK:', Usd.GetVersion())"
```

#### 方式 B：Isaac Sim 渲染与仿真接入

适用于 Linux + NVIDIA RTX GPU (≥ 8 GB VRAM) + Isaac Sim 4.5.0。无需修改仓库内脚本，仅需设置环境变量：

```bash
export ISAACSIM_PATH="/path/to/isaac-sim-standalone-4.5.0-linux-x86_64"
# 可选：仅在运行 MarineGym 物理穿行验证时需要
# export MARINEGYM_PATH="/path/to/MarineGym"
```

建议将上述 `export` 语句写入 `~/.bashrc`。

---

## 3. 常用命令

### 3.1 文本生成水下 USD 场景

**离线规则模式（默认，无需 API Key）**：

```bash
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner rule --no-robot --dynamic-target \
  --prompt "一个20x14米近岸起伏沙地场景，中央有一个水下洞穴，左侧有两个旧木桶，洞穴后方放置一个目标救生圈。" \
  --seed 701 --output outputs/my_cave --preview
```

**LLM 模式（支持 OpenAI 兼容接口及本地 Ollama）**：

```bash
# DeepSeek API 示例
export DEEPSEEK_API_KEY="your_api_key"
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner llm --no-robot --dynamic-target \
  --prompt "浑浊水域海上风电巡检场景，中间是大坝水闸，左侧有海底管道和礁石，右侧有木桶，水闸后方放置目标塑料瓶。" \
  --seed 801 --output outputs/my_llm_scene --preview

# 本地 Ollama 示例
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner llm --base-url http://localhost:11434/v1 --model qwen2.5:7b --no-robot \
  --prompt "场景描述文本" \
  --output outputs/my_ollama_scene --preview
```

### 3.2 导出自包含便携 USD 包

跨机器传输场景前，使用 `export_portable_bundle.py` 将所有子层 USD 与贴图打包为全相对路径目录：

```bash
bash scripts/run_usd_python.sh scripts/export_portable_bundle.py \
  --scene outputs/my_cave/environment_only.usda \
  --output outputs/my_cave_portable
```

### 3.3 批量生成三类标准场景包

一键生成浅水细沙礁石、大坝水闸桩基、密闭岩石洞穴三类场景（每类 3 档难度 × 2 个随机种子，共 18 个便携场景包，并附带 3 场景试跑压缩包）：

```bash
bash scripts/run_usd_python.sh scripts/build_lab_scene_pack.py \
  --output outputs/lab_scene_pack_v1
```

### 3.4 批量生成程序化基准数据集

按 7 类模板 × 3 档难度批量生成 `train / val / test` 零泄露数据集，并输出汇总统计与图表：

```bash
bash scripts/run_usd_python.sh scripts/generate_procedural_benchmark.py \
  --output outputs/bench_63 --seeds-per-combo 3
```

### 3.5 导入外部 USD / glTF 资产

将外部模型自动转换为米制、`Z-up`、底面中心归零格式，生成碰撞体与声学属性并登记到 `catalog.json`：

```bash
bash scripts/run_usd_python.sh scripts/ingest_asset.py \
  --source /path/to/model.usdc \
  --id lab_underwater_valve \
  --pack-dir assets/converted/polyhaven-pack-20261128-v1 \
  --material-type metal \
  --tags-zh 水下阀门 阀门 \
  --tags-en underwater_valve valve
```

---

## 4. Isaac Sim 预览与仿真接入

### 4.1 GUI 预览（需先设置 `ISAACSIM_PATH`）

```bash
bash scripts/open_in_isaac.sh outputs/my_cave
# 可选参数：切换 ROV 视角或显示碰撞体
bash scripts/open_in_isaac.sh outputs/my_cave --view rov --show-colliders
```

### 4.2 接入现有仿真框架

1. **加载入口**：直接加载 `environment_only.usda`。该文件不包含默认机器人，可直接与自定义 ROV 模型及传感器组合，避免重复刚体或 `PhysicsScene` 冲突。
2. **文件分层**：
   - `seabed.usda`：起伏沙地视觉网格（2K PBR/法线贴图）与网格碰撞体
   - `structures.usda`：PolyHaven 资产与 G1 参数化水下结构
   - `targets.usda`：任务目标 `/World/Targets/Target001`
   - `ground_truth.usda`：初始 ROV 与目标位姿真值
   - `sensors.usda`：传感器挂载参考位姿
3. **光学与声学适配**：
   - 光学管线：PolyHaven 资产与海床提供 2K 漫反射、粗糙度及法线贴图，可直接接入 Isaac Sim 渲染及水雾后处理。
   - 声学管线（FLS / DVL）：重型资产在 `/Asset/Acoustic/AcousticMesh`（`purpose='proxy'`）下提供抽稀后的简化网格；洞穴（>3,000 面）与大坝水闸（>1,000 面）为带表面起伏的三角网格。

---

## 5. 自动化测试

```bash
bash scripts/run_usd_python.sh -m unittest discover -s tests -p "test_*.py" -v
```

---

## 6. 常见问题（FAQ）

**Q1：运行提示未检测到 OpenUSD (`pxr`) 环境**
- 纯 CPU 使用：运行 `pip install -r requirements.txt`。
- 复用本机 Isaac Sim：设置 `export ISAACSIM_PATH=/path/to/isaac-sim-4.5.0`。

**Q2：在 Isaac Sim 中打开场景后物体呈白色或贴图缺失**
- 请勿单独复制 `environment_only.usda`。跨目录或跨机器移动前，应先运行 `scripts/export_portable_bundle.py`，再复制完整的便携包目录。

**Q3：加载自定义机器人后出现多余机器人或物理冲突**
- 请加载无机器人版本的 `environment_only.usda`，不要加载 `scene_standard.usda`。

**Q4：FLS 声呐仿真帧率偏低，或结构表面回波过于平坦**
- 帧率偏低：在声学射线追踪脚本中优先读取重型资产的 `/Asset/Acoustic/AcousticMesh`（`purpose='proxy'`）。
- 调整表面起伏：可在 `src/underwater_scene/g1_parametric_assets.py` 中修改 `relief_m` 参数。

**Q5：目标物体固定在海底无法抓取**
- 生成场景时添加 `--dynamic-target` 参数，或直接使用 `build_lab_scene_pack.py` 生成的场景包（默认启用 `RigidBodyAPI` 与 `MassAPI`）。

**Q6：批量生成数据集时如何避免划分泄露**
- 使用 `scripts/generate_procedural_benchmark.py`，脚本内置几何指纹去重与 `cross_split_leakage` 检查。

**Q7：没有外部 LLM API Key 能否生成场景**
- 可以。使用 `--planner rule` 为纯离线规则模式；也可以通过 `--base-url` 连接本地 Ollama 服务。

**Q8：Windows 平台是否支持**
- 纯 CPU 场景生成与导出支持 Windows 原生 Python 或 WSL2（安装 `requirements.txt` 后直接运行 `python scripts/generate_from_text.py ...`）。Isaac Sim GPU 仿真建议使用 Ubuntu 22.04。

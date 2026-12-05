# 水下 USD 场景生成与通用资产平台 — 保姆级使用手册与 FAQ

这份手册写给实验室师兄师姐及所有初次接手本工程的同学。目标只有一个：**照着每一步复制粘贴就能跑通，遇到常见问题直接查文末 FAQ，不用到处踩坑。**

---

## 1. 工程定位与核心用途

本工程用于**快速构建高质量、标准化的水下 OpenUSD 仿真场景资产**，服务于：
- **水下导航 / 避障**（支持难度可控的 `easy / medium / hard` 走廊障碍与 3D 净空/A\* 可达性校验）
- **水下 SLAM / 三维重建**（提供起伏细沙海床、大坝混凝土墙与桩基、高起伏密闭岩石洞穴等丰富几何特征）
- **水下操作与抓取**（支持 `--dynamic-target` 为目标物自动启用刚体与质量物理属性）
- **多模态感知与未来水下 VLA**（光学 2K 法线贴图 + 声学简化双网格 + 三档水质与成像声呐接口）

---

## 2. 开发者环境 vs 你的适用环境

### 2.1 开发者原始验证环境
- **系统**：Ubuntu 22.04.5 LTS
- **硬件**：NVIDIA RTX 4060 Laptop（8 GB 显存，驱动 580.x），16 GB 内存
- **核心软件**：Python 3.10.12、NVIDIA Isaac Sim 4.5.0（Standalone）
- **可选扩展**：OceanSim v4.5.0、MarineGym

### 2.2 按你的需求选择环境配置（二选一，不要多装！）

#### 场景 A：我只想生成场景、批量导出 USD 便携包（纯 CPU，最简单）
- **适用平台**：Ubuntu / 其他 Linux / macOS / Windows (WSL2)
- **硬件要求**：普通笔记本即可，**不需要显卡，不需要安装 Isaac Sim**
- **安装命令（30 秒搞定）**：
  ```bash
  conda create -n usd_gen python=3.10 -y
  conda activate usd_gen
  pip install -r requirements.txt
  ```
- **验证安装**：
  ```bash
  bash scripts/run_usd_python.sh -c "from pxr import Usd; print('OpenUSD OK:', Usd.GetVersion())"
  ```

#### 场景 B：我要在 Isaac Sim 里打开看效果、做 RTX 渲染或接入组内仿真
- **适用平台**：Linux + NVIDIA RTX 显卡（显存 ≥ 8 GB）+ **NVIDIA Isaac Sim 4.5.0**
- **配置方式（只需设置 1 个环境变量，不用改任何脚本代码！）**：
  ```bash
  export ISAACSIM_PATH="/你的实际路径/isaac-sim-standalone-4.5.0-linux-x86_64"
  # 如果你还要跑 MarineGym 物理穿行测试，再加这一行（可选）：
  # export MARINEGYM_PATH="/你的实际路径/MarineGym"
  ```
  *(建议把上面这行 `export ISAACSIM_PATH=...` 写进你的 `~/.bashrc`，以后就不用每次重敲了。)*

---

## 3. 五大核心用法（照着复制就行）

### 用法 1：用一句中文（或英文）生成水下 USD 场景
**离线规则模式（默认，无需 API Key，秒级出场景）**：
```bash
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner rule --no-robot --dynamic-target \
  --prompt "一个20x14米近岸起伏沙地场景，中央有一个水下洞穴，左侧有两个旧木桶，洞穴后方放置一个目标救生圈。" \
  --seed 701 --output outputs/my_cave --preview
```

**接入大模型模式（支持自由口语长文本，兼容 DeepSeek / 通义千问 / OpenAI / 本机 Ollama）**：
```bash
# 示例：DeepSeek API
export DEEPSEEK_API_KEY="你的Key"
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner llm --no-robot --dynamic-target \
  --prompt "帮我搭一个浑浊水域的海上风电巡检场景，中间是大坝水闸，左边有海底管道和礁石，右边放几个木桶，水闸后面藏一个目标塑料瓶。" \
  --seed 801 --output outputs/my_llm_scene --preview

# 示例：本机 Ollama（完全免费离线大模型）
bash scripts/run_usd_python.sh scripts/generate_from_text.py \
  --planner llm --base-url http://localhost:11434/v1 --model qwen2.5:7b --no-robot \
  --prompt "你的任意中文或英文水下场景描述" \
  --output outputs/my_ollama_scene --preview
```

### 用法 2：一键导出“换电脑不丢贴图”的便携 USD 包（推荐交给组内！）
```bash
bash scripts/run_usd_python.sh scripts/export_portable_bundle.py \
  --scene outputs/my_cave/environment_only.usda \
  --output outputs/my_cave_portable
```
打包完成后，把 `outputs/my_cave_portable/` 整个文件夹拷到任何机器，在 Isaac Sim 里加载里面的 `environment_only.usda` 即可，所有 USD 子层与 2K 贴图均为相对路径。

### 用法 3：一键生成“组内 3 大类标准场景包”（18 场景 + 3 场景试跑包）
针对组内最常用的 **浅水细沙礁石 / 大坝水闸桩基 / 密闭岩石洞穴** 三类场景，按 `easy / medium / hard` 三档难度一键打包：
```bash
bash scripts/run_usd_python.sh scripts/build_lab_scene_pack.py \
  --output outputs/lab_scene_pack_v1
```
同时会在 `outputs/lab_scene_pack_v1/send_to_senior_3_samples.zip` 自动生成一个精选 3 场景试跑包。

### 用法 4：批量程序化生成大规模基准（7 模板 × 3 难度，train/val/test 零泄露）
```bash
# seeds-per-combo=3 -> 生成 7x3x3 = 63 个场景（约 10 秒）
bash scripts/run_usd_python.sh scripts/generate_procedural_benchmark.py \
  --output outputs/bench_63 --seeds-per-combo 3
```
输出自动包含 `benchmark_summary.json`、`benchmark_table.csv`、`benchmark_stats.png` 与 `dataset_index.json`。

### 用法 5：把你自己的 3D 模型（`.usdc / .usda / .gltf`）一键入库
```bash
bash scripts/run_usd_python.sh scripts/ingest_asset.py \
  --source /path/to/your_model.usdc \
  --id lab_underwater_valve \
  --pack-dir assets/converted/polyhaven-pack-20261128-v1 \
  --material-type metal \
  --tags-zh 水下阀门 阀门 \
  --tags-en underwater_valve valve
```
脚本会自动完成：米制与 `Z-up` 对齐、底面中心归零、碰撞盒生成、声学反射率标记，并登记到 `catalog.json`，之后你就可以直接在中文描述里喊“水下阀门”把它摆进场景！

---

## 4. 在 Isaac Sim 中查看与接入组内仿真库

### 4.1 一键在 Isaac Sim GUI 中打开查看（需先设置 `ISAACSIM_PATH`）
```bash
bash scripts/open_in_isaac.sh outputs/my_cave
# 可选：直接切到 ROV 第一视角，或显示碰撞体线框
bash scripts/open_in_isaac.sh outputs/my_cave --view rov --show-colliders
```

### 4.2 接入组内现有仿真库（光学 + FLS 声呐 + DVL）
1. **务必加载 `environment_only.usda`**（而不是 `scene_standard.usda`）：
   - `environment_only.usda` 包含海床、水下穹顶光、所有障碍结构、目标物、传感器占位与初始真值，**不含任何固定机器人**，不会和你组里的 BlueROV2 Heavy 产生重复刚体或 PhysicsScene 冲突。
2. **七层结构说明**：
   - `seabed.usda`：起伏沙地视觉网格（2K 法线贴图）+ 网格碰撞
   - `structures.usda`：PolyHaven PBR 资产 + G1 参数化水下结构（大坝/洞穴/涵洞/导管架/鱼礁/悬挂绳索）
   - `targets.usda`：任务目标 `/World/Targets/Target001`（开启 `--dynamic-target` 时自带刚体物理）
   - `ground_truth.usda`：初始 ROV 位姿与目标位姿真值
   - `sensors.usda`：相机/声呐挂载参考位姿
3. **光学与声学优化说明**：
   - **光学真实感**：所有 PolyHaven 资产与海床均使用 2K `diff / arm(rough) / nor_gl(法线贴图)`，直接兼容 Isaac Sim 渲染及水雾后处理。
   - **声学效率与细节**：百万面重资产（如礁石）在 `/Asset/Acoustic/AcousticMesh` 下已通过体素抽稀生成约 1 万面的声学代理网格（`purpose='proxy'`）；大坝水闸与洞穴为 1,000～3,500 面的起伏三角网格，既保证声呐回波不发平，又不会拖慢射线追踪。

---

## 5. 运行自动化测试（验证一切正常）

```bash
bash scripts/run_usd_python.sh -m unittest discover -s tests -p "test_*.py" -v
```

---

## 6. 高频问题排错 FAQ（遇到问题先查这里！）

### Q1：运行报错 `❌ 未检测到 OpenUSD (pxr) Python 环境`？
- **原因**：当前 Python 没有装 `usd-core`，且没有设置 `ISAACSIM_PATH`。
- **解决**：二选一即可：
  1. 纯 CPU 使用：执行 `pip install -r requirements.txt`；
  2. 用本机 Isaac Sim：执行 `export ISAACSIM_PATH=/你的/isaac-sim-4.5.0路径`。

### Q2：在 Isaac Sim 里打开场景，物体全是白色/灰色、没有贴图？
- **原因**：直接把 `outputs/xxx/environment_only.usda` 单独拷走了，没连同相对路径贴图一起拷。
- **解决**：跨电脑或跨目录移动场景前，**一定要先跑一次 `export_portable_bundle.py`**，然后把生成的整个便携文件夹拷走。

### Q3：放进自己的 BlueROV 机器人后，发现场景里多了一台旧机器人或物理冲突？
- **解决**：请加载 `environment_only.usda`（无机器人版），不要加载 `scene_standard.usda`。

### Q4：FLS 声呐跑起来帧率太低，或者某些障碍物声呐回波太平？
- **解决**：
  - 如果高模礁石拖慢声呐光追，请在你的声学射线追踪脚本里优先读取 `/Asset/Acoustic/AcousticMesh`（`purpose='proxy'`）；
  - 本仓库的大坝水闸（`g1_dam_sluice`）与岩石洞穴（`g1_underwater_cave`）已内置千级三角面起伏，若仍想加大表面起伏幅度，可在 `src/underwater_scene/g1_parametric_assets.py` 中直接调大 `relief_m` 参数。

### Q5：我想用机械臂抓目标物，但目标物固定在海底不动？
- **解决**：生成场景时加上 `--dynamic-target` 参数，或者使用 `build_lab_scene_pack.py` 生成的场景（已默认开启 `RigidBodyAPI` + `MassAPI`）。

### Q6：我想生成 500 个不同场景，但怕 train/test 场景重复泄露？
- **解决**：直接用 `scripts/generate_procedural_benchmark.py`，它内置几何指纹去重与 `cross_split_leakage == 0` 自动校验。

### Q7：我没有 DeepSeek / OpenAI 的 API Key，还能用文本生成吗？
- **解决**：完全可以！加 `--planner rule` 走纯离线规则解析，0 费用、0.15 秒出一个场景；或者用本机 Ollama 跑免费开源模型。

### Q8：Windows 电脑能用吗？
- **解决**：纯 CPU 生成 USD 场景（模式 A）在 **Windows 原生 Python 或 WSL2** 下均可运行（`pip install -r requirements.txt` 后直接用 `python scripts/generate_from_text.py ...` 即可）。如需 Isaac Sim GPU 仿真，推荐使用 Ubuntu 22.04。

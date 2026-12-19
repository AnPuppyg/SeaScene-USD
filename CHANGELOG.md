# 更新日志 (Changelog)

本文件记录 `SeaScene-USD` 的主要版本迭代与组内反馈修复情况。版本号采用 `v主版本.功能版本.修复版本` 规则（如 `v1.0.1` 为问题修复，`v1.1` 为新增场景/资产或功能）。

## v1.1 (2026-12-19)

- **可视化场景生成工作室（Scene Studio）**：新增零额外依赖本地 Web 界面（`bash scripts/run_studio.sh --open-browser`），支持 8 类预设模板与自定义模板保存、连续浑浊度/光照/地形滑块、右侧 2D 拖拽布局微调（自动贴地与 A* 重算）、同布局三档水质对照导出以及保活式无头 Isaac Sim 3D RTX 实景预览（全局俯视 / ROV 第一视角）。
- **重型海底主干管线与沉船残骸结构**：新增参数化 `g1_subsea_pipeline`（DN650 0.68 m 外径钢质主干海管、90° 弯头、混凝土鞍座与 3.5 m 悬跨巡检段、黄色牺牲阳极环及末端 PLEM 阀门管汇）与 7.8 m 倾斜沉船船体 `g1_shipwreck`，加粗水产养殖浮绳并独立出「海洋导管架」模板，全面提升水下机器人巡检与搜寻场景的真实尺度。
- **独立「资产库」页面**：支持浏览全部已注册资产、拖拽导入本地 `.usd/.usda/.usdc/.obj/.stl/.gltf/.zip` 模型（带目标最大尺寸米制自动归一化校准）以及 Poly Haven CC0 资产直连下载、MD5 校验与自动转 USD 入库。
- **自然语言生成 + 5 项门控验证（Harness）**：内置离线规则、本地免费 Ollama（`qwen2.5:3b`）、智谱 `glm-4-flash`（免费）、硅基流动（免费）、阿里云百炼与 DeepSeek 预设及连接测试；解析结果自动经过「结构白名单 / 米制尺度 / 海床贴地 / A* 可达性 / 光学可视」5 项门控检查与自修复。
- **自动化测试扩展**：新增 `tests/test_scene_studio.py`，覆盖 Studio HTTP 接口、2D 拖拽、三档水质对照、`episode_meta.json` 导出、自定义资产导入校准以及 5 项门控 Harness 全链路测试。

## v1.0 (2026-12-06)

- **典型水下场景与参数化结构**：支持浅水细沙礁石、大坝水闸（带桩基与混凝土墙）、密闭起伏岩石洞穴、中空涵洞、导管架与悬挂绳索等 6 类结构及 `easy / medium / hard` 难度控制。
- **双网格光学/声学 PBR 资产**：内置 13 个标准化 PolyHaven PBR 资产（含 2K 法线贴图），为高面数重资产提供 `/Asset/Acoustic/AcousticMesh` 简化代理网格以兼顾声呐回波细节与光线追踪速度。
- **便携交付与任务支持**：支持生成无机器人耦合的 `environment_only.usda` 纯环境场景与全相对路径便携包导出（`scripts/export_portable_bundle.py`），支持 `--dynamic-target` 刚体目标物及基础碰撞/可达性校验。
- **文档与脚本**：补充一键生成三类标准场景包（`scripts/build_lab_scene_pack.py`）、外部资产入库（`scripts/ingest_asset.py`）与精简版使用手册（`docs/TUTORIAL.md`）。

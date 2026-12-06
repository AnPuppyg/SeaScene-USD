# 更新日志 (Changelog)

本文件记录 `SeaScene-USD` 的主要版本迭代与组内反馈修复情况。版本号采用 `v主版本.功能版本.修复版本` 规则（如 `v1.0.1` 为问题修复，`v1.1` 为新增场景/资产或功能）。

## v1.0 (2026-12-06)

- **典型水下场景与参数化结构**：支持浅水细沙礁石、大坝水闸（带桩基与混凝土墙）、密闭起伏岩石洞穴、中空涵洞、导管架与悬挂绳索等 6 类结构及 `easy / medium / hard` 难度控制。
- **双网格光学/声学 PBR 资产**：内置 13 个标准化 PolyHaven PBR 资产（含 2K 法线贴图），为高面数重资产提供 `/Asset/Acoustic/AcousticMesh` 简化代理网格以兼顾声呐回波细节与光线追踪速度。
- **便携交付与任务支持**：支持生成无机器人耦合的 `environment_only.usda` 纯环境场景与全相对路径便携包导出（`scripts/export_portable_bundle.py`），支持 `--dynamic-target` 刚体目标物及基础碰撞/可达性校验。
- **文档与脚本**：补充一键生成三类标准场景包（`scripts/build_lab_scene_pack.py`）、外部资产入库（`scripts/ingest_asset.py`）与精简版使用手册（`docs/TUTORIAL.md`）。

# 工具一览与未竟目标

2026-12-06 · dsh-sw-forge 四包 24 个工具 · 真机 SW2024 全量验收结论

---

## 工具清单

### core — `dsh-sw-forge`（9 个，全过）

| 工具 | 能干什么 |
| --- | --- |
| `sw_forge_status` | 查桥、查 SW、查当前文档 |
| `sw_forge_new` | 新建零件/装配/工程图（带文档预算守卫） |
| `sw_forge_open` | 打开已有文件，默认只读；打开后显式激活文档（`activated` 字段） |
| `sw_forge_build` | 草图 + 拉伸 + 切除，一次调用多步；失败自动回滚 |
| `sw_forge_inspect` | 体积、面积、重心、包围盒、特征树 |
| `sw_forge_save` | 原地保存或另存（`overwrite` 显式控制） |
| `sw_forge_export` | STL / STEP / PDF 导出 |
| `sw_forge_view` | 截图（SaveBMP，无需可见窗口） |
| `sw_gate_census` | 只读清点：文档总数、空壳清单、最近 op 耗时 |

### surface — `dsh-sw-forge-surface`（6 个，全过）

| 工具 | 能干什么 |
| --- | --- |
| `sw_surf_revolve` | 草图绕中心线转出曲面 |
| `sw_surf_sweep` | 轮廓沿路径扫出曲面（支持圆形轮廓） |
| `sw_surf_loft` | 多轮廓放样（圆轮廓最稳） |
| `sw_surf_fill` | 闭合边界补面 |
| `sw_surf_stitch` | 缝合曲面，可缝成实体 |
| `sw_surf_thicken` | 曲面加厚成实体 |

### mesh — `dsh-sw-forge-mesh`（3 过 + 1 部分 + 1 封存）

| 工具 | 能干什么 |
| --- | --- |
| `sw_mesh_import` | 打开 STL（SW2024 导入 0 体属正常行为） |
| `sw_mesh_info` | 纯 Python 解 STL：三角面数、包围盒 |
| `sw_mesh_compare` | 网格包围盒 vs 实体包围盒对比 |
| `sw_mesh_to_surface` | **封存**：SW2024 的 SurfaceFromMesh 恒 errcode=-1，限定 SW2022 及以下 |

### param — `dsh-sw-forge-param`（5 个，语法待对齐一项）

| 工具 | 能干什么 |
| --- | --- |
| `sw_param_list` | 列出全部尺寸名 |
| `sw_param_check` | 校验尺寸 |
| `sw_param_set` | 改尺寸值 |
| `sw_param_config` | 配置管理 |
| `sw_param_equation` | 方程式（Add2 语法待对齐） |

---

## 验收状态

- **22 个可用**，`mesh_to_surface` 封存（版本边界明确，非待修）
- L0→L5 五级全过：新建闭环 60×40×8 板体积 19200 mm³ 回读自洽，STEP/BMP/PDF 生成，装配层级与 94 特征可读
- 无超时无弹窗

## 未竟目标

1. **守卫真机拦截验收**——"连续 new 十次总数不超过 2"、"连续 open 三十个第 26 个被拒"两条完整验收需要干净会话
2. **草图步骤偶发阻塞**（未复现）——需要复现才能定位；`build` 的 stderr step 日志已就位
3. **`param_equation` 语法对齐**——Add2 拒绝带引号/不带引号的方程式
4. **截图路径写死** `D:\DSH-MODELING\shots\`——改成配置项
5. **0.3.0 规划**：圆角/倒角/抽壳/阵列（搬 `dsh-sw-drawing` 选择层）、特征树编辑与参数回读
6. **放样垂直面矩形交互**——投影坐标与 loft 选择语义的交互未摸清，圆轮廓是绕开不是解决
7. **边缘场景补测**——多配置文档、复杂选择集、大装配上下文
8. **版本号纪律**——surface/mesh/param 三个包为对齐 Release 抬到 0.2.0，属虚涨，待用户定夺是否降回 0.1.2

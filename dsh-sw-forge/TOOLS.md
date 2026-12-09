# 工具一览与未竟目标

2026-12-09 · dsh-sw-forge 五包 39 个工具（**五包统一 0.1.4**（GitHub 发版统一口径）；装配/干涉/BOM/参数扫描为 2026-12-09 新增） · 真机 SW2024 验收结论

> **版本口径（2026-12-10 发版统一）**：五包统一抬到 `0.1.4`——core 新增 `assembly`/`interference`/`bom`/`study` 四个 op（py 层 SW2024 实机验过，DSH 会话待验），feature/surface/mesh/param 对齐同号；根 `package.json` 补上 `packages/feature` 工作区、四个子包声明 `peerDependencies: dsh-sw-forge ^0.1.4`、`engines` 加 `os: win32`。
>
> **计数口径（2026-12-09 核）**：对外注册工具 **39 个**（core 18 / feature 7 / surface 6 / mesh 3 / param 5，`mesh_to_surface` 封存未注册）；桥合并的 op 是 **40 个**（core 18 含 `journal`/`journal_mark`、feature 7、surface 6、mesh 4、param 5）。两者不是一回事，验收判据看 40。



---

## 工具清单

### core — `dsh-sw-forge`（18 个）

| 工具 | 能干什么 |
| --- | --- |
| `sw_forge_status` | 查桥、查 SW、查当前文档；带已开文档清单与 SW 占用内存 |
| `sw_forge_new` | 新建零件/装配/工程图（带文档预算守卫） |
| `sw_forge_open` | 打开已有文件，默认只读；打开后显式激活文档（`activated` 字段） |
| `sw_forge_build` | 草图 + 拉伸 + 切除，一次调用多步；失败自动回滚 |
| `sw_forge_inspect` | 体积、面积、重心、包围盒、特征树 |
| `sw_forge_save` | 原地保存或另存（`overwrite` 显式控制） |
| `sw_forge_close` | 先保存再关文档、回收内存；只关本桥动过的，`all`/`untitled`/`save`/`force` 控范围 |
| `sw_forge_export` | STL / STEP / PDF 导出 |
| `sw_forge_view` | 四视角看板 PNG：藏实体拍纯背景做轮廓取景，2×2 拼板带体积/包围盒标注；要文字结论再交 `vision_describe` |
| `sw_forge_log` | 读流水账：`view=timeline` 逐步时间线（build 的草图/拉伸逐条展开）、`view=summary` 分段汇总（几步/体积/存哪/关了没/内存） |
| `sw_forge_log_mark` | 往流水账里插一条人工标记（"开始做杯子"），不动模型 |
| `sw_gate_census` | 只读清点：文档总数、空壳清单、本桥建的、内存、最近 op 耗时 |
| `sw_forge_dimension` | 草图尺寸：AutoDimension2 基准线法自动标基准尺寸（`created` 返回新尺寸名/值），再回读已有尺寸 + 算段长/X·Y 净间隙，可选 `expect_mm` 判定；`annotate=false` 纯只读。**实测 120×80 矩形两个方向都出（`D1@草图1=120`、`D2@草图1=80`）**，旧结论"一次只出 1 个"在窄长比接近的矩形上不成立，但别默认次次两个方向都有（见 docs §5 #12） |
| `sw_forge_assembly` | 装配组件账：`list` 列组件（名称/路径/配置/固定/压缩）、`insert` 插零件或子装配（x/y/z 是期望 mm，**SW 会自己对齐，实际位置看返回的 `atMm`**）、`fix`/`float` 固定/浮动。**本版无 mate**：精确摆位要先在 SolidWorks 里配合好 |
| `sw_forge_interference` | 装配干涉检查：重叠组件对 + 重叠体积 mm³，`verdict` 直接给"无干涉/有 N 处"。体积随摆位变，不能反推零件尺寸 |
| `sw_forge_bom` | 物料明细：按"文件+配置"聚合数量，压缩件不计；`itemCount` 是条目数、`instanceCount` 是件数 |
| `sw_forge_study` | 参数扫描：≤50 个尺寸变体逐个设值、重建、读体积/包围盒，结束恢复原值；**真机实测**板 100×100×20，t=10→100000、t=40→400000、恢复 200000 全对 |


### surface — `dsh-sw-forge-surface`（6 个，全过）

| 工具 | 能干什么 |
| --- | --- |
| `sw_surf_revolve` | 草图绕中心线转出曲面 |
| `sw_surf_sweep` | 轮廓沿路径扫出曲面（支持圆形轮廓） |
| `sw_surf_loft` | 多轮廓放样（圆轮廓最稳） |
| `sw_surf_fill` | 闭合边界补面 |
| `sw_surf_stitch` | 缝合曲面，可缝成实体 |
| `sw_surf_thicken` | 曲面加厚成实体 |

### mesh — `dsh-sw-forge-mesh`（4 个：3 过 + 1 封存，另有 1 项导入行为受限）

| 工具 | 能干什么 |
| --- | --- |
| `sw_mesh_import` | 打开 STL（SW2024 导入 0 体属正常行为） |
| `sw_mesh_info` | 纯 Python 解 STL：三角面数、包围盒 |
| `sw_mesh_compare` | 网格包围盒 vs 实体包围盒对比 |
| `sw_mesh_to_surface` | **封存**：SW2024 的 SurfaceFromMesh 恒 errcode=-1，限定 SW2022 及以下 |

### feature — `dsh-sw-forge-feature`（7 个：6 可用 + 1 受限，2026-12-08 真机验收）

| 工具 | 能干什么 |
| --- | --- |
| `sw_feat_pick` | 选面（法向/最近点）或选边（射线 SelectByRay）。**选边不可靠**：射线会命中全模型的平行边，`radius` 压不住；圆角/倒角请改走 `sw_forge_build` 的 `edges_at` 给精确边中点 |
| `sw_feat_fillet` | 圆角，Options=2（SW2024 实测必填） |
| `sw_feat_chamfer` | 倒角，ChamferType=1（SW2024 实测必填） |
| `sw_feat_shell` | 抽壳，IModelDoc2.InsertFeatureShell |
| `sw_feat_pattern` | 线性阵列 FeatureLinearPattern4 / 圆周阵列 FeatureCircularPattern4；方向/轴自动推导，`feature` 指定母特征 |
| `sw_feat_hole` | **只支持 front 平面**的圆孔（草图圆 + 切除）。实体面上开孔走 `sw_forge_sketch_face` 建面草图 + `sw_forge_build` 的 `cut`，已在侧壁 Ø8 上实测成立 |
| `sw_feat_edit` | **受限**：本桥后期绑定 COM 下写入不持久，圆角半径/倒角宽度都改不了；需改参数请用 `sw_param_set` 或重建 |

### param — `dsh-sw-forge-param`（5 个，语法待对齐一项）

| 工具 | 能干什么 |
| --- | --- |
| `sw_param_list` | 列出全部尺寸名：特征级走 `GetFirstDisplayDimension` 链，草图特征再补 `D1..Dn@{草图名}` 探测（`source: feature/sketch`）。改外形长宽前先看这里有没有草图尺寸 |
| `sw_param_check` | 校验尺寸 |
| `sw_param_set` | 改尺寸值（只认 `sw_param_list` 里出现的名字） |
| `sw_param_config` | 配置管理 |
| `sw_param_equation` | 方程式（Add2 语法待对齐） |

> **改外形尺寸的固定两步**：草图是坐标直画的，默认**没有驱动尺寸**，所以 `sw_param_set` 改不动 120/130 这类轮廓尺寸。正确顺序是
> `sw_forge_dimension`（AutoDimension2 基准线法，生成 `D1@草图1`）→ 从 `created` 拿真名 → `sw_param_set` 改值 → 重建。
> 实测常能一次标出两个方向（D1 长、D2 宽），但没有保证，缺的方向仍需界面手工补（docs §5 #12）。
> 另一条同样要紧：草图若有对称/中点约束，改尺寸才会两边一起长；坐标直画的矩形只会朝一边推。

---

## 验收状态

- **29 个可用**（core 12 + surface 6 + mesh 3 + feature 6 + param 2 待对齐），`mesh_to_surface` 封存（版本边界明确，非待修），`feat_edit` 受限（写入不持久，不算可用）
- feature 0.4.0 真机（2026-12-08）：6 个工具逐个过；测试板 100×80×10，圆角 R5→79082.41736886602 mm³、倒角 W2→79650.66666666669 mm³、2 mm 抽壳→21616.10543605146 mm³、圆周 4 份/线性 3 份阵列成功、4×Ø8 贯通孔成功
- L0→L5 五级全过：新建闭环 60×40×8 板体积 19200 mm³ 回读自洽，STEP/BMP/PDF 生成，装配层级与 94 特征可读
- 生命周期闭环（0.3.0 新增）：40×30×10 板体积 12000 mm³ → save 67846 bytes → close
  → 内存 3102 → 2867 MB（回收 235 MB），归属键随 SaveAs 迁移成功
- 先保存再关闭（0.3.0）：已命名 dirty 原地存（dirty True→False、mtime 变）；
  未命名 dirty 自动落盘 68353 B；`save:false` 时确实不写盘（out 目录文件数 1→1）；
  守卫回收前先落盘，日志 `先存了 2 个`，两文件 67951 B / 67305 B
- 无超时无弹窗
- 录制闭环（0.3.0 追加，Python + Node 渲染层）：一份 17 行的账覆盖
  `new → build → mark → inspect → 失败一步 → view → save → 被拦的 new → close`；
  build 体积/bbox/特征名与手算一致；原子回滚时"整体成功、单步没落地"能分开看见；
  `close` 记 `closed:["零件40"]` + `{open:2}`；录制默认常开，`SW_FORGE_LOG=0` 才关

## 未竟目标

1. **守卫真机拦截验收**——"连续 new 十次总数不超过 2"、"连续 open 三十个第 26 个被拒"两条完整验收需要干净会话；`_reclaim` 自动回收在触线时的实际行为也待真机确认
2. **草图步骤偶发阻塞**（未复现）——需要复现才能定位；`build` 的 stderr step 日志已就位
3. **`param_equation` 语法对齐**——Add2 拒绝带引号/不带引号的方程式
4. **截图路径写死** `D:\DSH-MODELING\work\shots\`——改成配置项
5. **feature 0.4.1**：`sw_feat_hole` 支持实体面草图；`sw_feat_edit` 需另找可写回的圆角/倒角参数 API（当前后期绑定 COM 下写入不持久）；`direction_name`/`axis` 参数实际被忽略，需明确是否移除或实现
6. **放样垂直面矩形交互**——投影坐标与 loft 选择语义的交互未摸清，圆轮廓是绕开不是解决
7. **边缘场景补测**——多配置文档、复杂选择集、大装配上下文
8. **版本号纪律**——surface/mesh/param 三个包为对齐 Release 抬到 0.2.0，已于 0.1.3 统一收口，不再单列过程号
9. **`close` 的落盘口径**——默认先存再关（0.3.0 已定）；未命名件的自动落盘位置走
   `saveAs` / `outDir` / `SW_FORGE_OUT_DIR` / 默认 `D:\DSH-MODELING\work\out`，回收走
   `SW_FORGE_RECLAIM_DIR`。要不要改成可配置进 profile 设置，待定
10. **JS 侧改动待生效**——`sw_forge_close`（含先存后关）、`sw_forge_view`（四视角看板）、
    `sw_forge_log` / `sw_forge_log_mark`（录制回放）都已进源码，但需重启 DSH 才进工具目录；
    Python 侧已实测可用。`sw_forge_view` 与两个 log 工具只差"真实会话里跑一遍"
11. **录制文件不会自己清**——`D:\DSH-MODELING\work\logs` 只增不删（一个 run 一个文件，超 6 MB 才换新）；
    要不要按天数/总量清理，等实际攒出几十个 run 再定


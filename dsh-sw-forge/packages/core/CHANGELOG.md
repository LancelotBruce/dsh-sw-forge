# 版本记录

格式大致照 Keep a Changelog，版本号用语义化：补丁号修 bug，次版本号加工具，主版本号改协议。

---

## [0.2.0] - 2026-12-06

文档预算守卫（"数零件"）+ 只读清点工具。起因是实机上 agent 循环里反复调 `new`，
SolidWorks 里堆出一排"零件 1、零件 2……"空壳（实测 9 → 41），而 `open` 装配又连带
载入全部子件（OpenDoc6 的正常语义）。守卫拦在 op 派发之前，人用 `sw_gate_census` 看现状。

### 新增

**工具（9 个）**

| 工具 | 干什么 |
| --- | --- |
| `sw_gate_census` | 只读清点：文档总数、未保存空壳清单、有实体未保存、按类型分布、最近一次 op 耗时。不出判定、不阻断 |

**守卫（`new` / `open` 派发前无条件执行）**

- 三个口径：`total`（全部文档数）、`blanks`（未保存且零实体的空壳）、`unsaved`（有实体未保存）
- 判定两档，不做"警告放行"：`blanks ≥ 3` → `DOC_BUDGET_BLANK`；`total ≥ 25` → `DOC_BUDGET_TOTAL`。
  拒绝时返回结构化错误：当前实际数、上限、怎么办（先 build/save 或关文档；`force=true` 单次豁免）
- 阈值走环境变量：`SW_FORGE_DOC_BUDGET`（默认 25）、`SW_FORGE_BLANK_BUDGET`（默认 3）
- 只拦截 `new` / `open`：其余 op 都不增加文档数

**参数**

- `sw_forge_new` / `sw_forge_open` 增加 `force`（跳过守卫，单次豁免）
- `sw_forge_open` 增加 `lightweight`（`swOpenDocOptions_LoadLightweight`=32，装配子件轻化载入，不占独立窗口；默认关）

### 修复

- 守卫的 `SwError` 曾在主循环 try 块之外：拒绝时直接把进程炸穿（真机首测逮到，
  违反"拒绝时不抛裸异常"）。已挪进 try，转成结构化错误回包
- `sw_com.py` 矩形草图改四条 `CreateLine` 画：原 `CreateCornerRectangle` 在 top/right
  面静默失败（草图退出后特征树里没新草图），且投影坐标退化会让对边重合、拉不出体
- `ops_doc.py` 的 `open`：OpenDoc6 对已打开的文档只返回不激活，活动文档留在原地时，
  后续 `build`/`export` 会静默打到别的文档上且无报错。现打开后显式 `ActivateDoc3`，
  返回加 `activated: true`（标题+路径比对同文档，wrapper 身份不可靠）
- `sw_com.py` 的 `build`：每步进 SW 前往 stderr 打 `step i: op sketch`——草图步骤
  偶发阻塞（未复现），真卡住时从日志最后一格就知道是哪一步

### 验证

- 离线单测 21 项全过（假 SW 对象）：三口径计数、空壳/总数两档拒绝、`force` 豁免、
  环境变量阈值（含非法值退回默认）、`census` op 带 lastOp
- 真机（SW 2024 实跑，39 个打开文档/31 个空壳）：`census` 只读清点返回真实数据；
  `new` 被拒 `DOC_BUDGET_BLANK`、`open` 被拒 `DOC_BUDGET_TOTAL`，均结构化回包、
  不出弹窗、被拒后进程仍响应下一条请求
- "连续 `new` 十次总数不超过 2" / "连续 `open` 三十个第 26 个被拒"两条完整验收
  需要干净会话——真机当时正开着 39 个文档（守卫按设计拒绝一切 new/open），
  留到用户清完会话再跑
- 全量验收（Python 层直连，L0→L5 五级）：22 个 op 通过——core 8/8（新建闭环
  60×40×8 板体积 19200 mm³ 回读自洽、STEP/BMP 生成）、surface 6/6（回转需
  中心线、放样轮廓用圆）、param 5/5（`param_equation` 语法待对齐）；mesh 2 过
  + 1 部分（`mesh_import` 导入 0 体属 SW2024 正常行为）+ 1 封存（`mesh_to_surface`
  限定 SW2022 及以下）。无超时无弹窗

### 已知限制

- 草图步骤偶发阻塞（真机验收 L3 单次 30s 超时，同序列前几轮正常，未复现）。
  不加重试——重试只会把问题埋得更深；`build` 的 stderr step 日志是定位手段
- `param_equation` 的 `Add2` 拒绝方程式语法（带引号/不带引号均被拒），待对齐
  SW 方程式语法后重测
- 截图路径仍写死 `D:\DSH-MODELING\shots\`，后续改成配置项

### 决策记录

**2026-12-06 为什么守卫放在派发之前、无条件执行。**
gate 原本定位是"出判定"（干涉/几何/属性），但循环中的 agent 不会主动调检查工具——
它正卡在某个环节重试，眼里只有"下一步该调什么"。做成待调用的 `sw_gate_census` 等于没有防护，
所以守卫必须放在 op 派发之前。

**2026-12-06 为什么只拒绝、不自动回收空壳。**
空壳的 `GetSaveFlag` 是 True，`NewDocument` 之后 SW 就标记成已修改；这种状态下调
`CloseDoc` 会弹"是否保存"，Python 进程直接挂住，比不回收更糟。安全回收需要先关
`swUserPreferenceToggle_e.swDoNotPromptSaveDoc` 再恢复——本机能否用、关掉后会不会
静默丢弃用户手工开的未保存文档，都还没验。验证通过之前，宁可返回明确错误。

**2026-12-06 为什么 `open` 的守卫按"打开前总数 + 1"估算。**
不按装配子件数估算——那不可控，一个装配就能吃掉十几个配额。轻量化由调用方显式
传 `lightweight` 决定，不替它做主。

## [0.1.1] - 2026-12-06

SW2024 实机联调：本包 8 个工具各跑一轮，修了四类问题。

### 修复

- `sw_com.py`：模型空间下算出的草图点没投影到草图局部 2D，实体与 Cut 会落在错位置
- `ops_doc.py`：`OpenDoc6` 漏传 `Configuration`，打开多配置文档时取到错误配置
- `forge_server.py`：保存到当前文档时先移除文档，触发 `WinError 32`（文件被占用）
- `document.js`：`sw_forge_save` 增加 `overwrite` 参数

## [0.1.0] - 2026-12-06

> **修订（同日）：拆包。**
> 这个包从"一个包干所有事"退成系列里的核心包，独占 Python 通道；
> 另外三个功能包（`dsh-sw-forge-surface` / `-mesh` / `-param`）各带 4~6 个工具，
> 通过本包发 op，不自起进程。**八个工具没变，变的是包的边界和通道归属。**

第一个可用版本。**功能做减法**：只做社区里三个主力 SolidWorks 插件
（`@dshworks/dsh-solidworks` 0.2.1、`dsh-solidworks` 0.2.0、`@pan-318/dsh-solidworks` 0.5.1）
共同具备、而且缺了就干不了活的那八样。曲面、放样、扫描、加厚全部推后。

### 新增

**工具（8 个）**

| 工具 | 干什么 | 对应社区实现 |
| --- | --- | --- |
| `sw_forge_status` | 查桥、查 SW、查当前文档 | `sw_status` / `solidworks_status` |
| `sw_forge_new` | 新建零件/装配/工程图 | `sw_new` / `sw_create_part` |
| `sw_forge_open` | 打开已有文件（默认只读） | `sw_open` / `solidworks_open` |
| `sw_forge_build` | 草图 + 拉伸 + 切除，一次多步 | `sw_build` / `solidworks_model` |
| `sw_forge_inspect` | 体积、面积、重心、包围盒、特征树 | `sw_mass_properties` / `solidworks_inspect` |
| `sw_forge_save` | 原地保存或另存 | `sw_save` / `solidworks_save` |
| `sw_forge_export` | STL / STEP / PDF 导出 | `sw_export` / `solidworks_export` |
| `sw_forge_view` | 截图（SaveBMP，无需可见窗口） | `sw_view` / `sw_screenshot` / `solidworks_capture` |

**架构**

- `lib/registry.js`：工具注册表。取代 `dsh-sw-drawing` 里 755→1210 行的 `call_tool` if/elif 链，每个工具自己 `defineTool()` 声明，`index.js` 只遍历。重名在启动时就炸。
- `lib/bridge-singleton.js`：桥的单例，挂在 `globalThis[Symbol.for('dsh-sw-forge.bridge')]` 上。功能包不 import 本包代码，认这三个 Symbol 就行——即使两个包被装成两份 node_modules，拿到的仍是同一个桥。同时负责收集各包登记的 `py/` 目录。
- `lib/bridge.js`：Node ↔ Python 一行 JSON 通道。带超时、取消、进程退出清理，Python 的 stdout 被污染时记警告而不是崩。启动时现取一次 `opPathProvider()` 的结果塞进 `SW_FORGE_OP_PATH`——做成回调是因为功能包可能在核心包之后才 apply。
- `py/forge_server.py`：主循环 + op 自动发现。扫自己目录和 `SW_FORGE_OP_PATH` 里的每个 `ops_*.py`，合并 `OPS` 字典。一个包加载失败只记 stderr，不拖垮整个桥。
- `py/ops_doc.py`：八个 op 的实现，统一错误口径（`CODE：一句话`）。
- `py/sw_com.py`：从 `dsh-sw-drawing` 原样取来的 COM 层，943 行，含连线、模板、草图、拉伸、质量属性、特征树等已验证函数。不重写，因为那些坑已经踩平了。

**API 地基（不是工具，是目录）**

SW 2024 的 COM 面是 **1012 个接口、16,319 个方法**（只算接口上声明的方法，不含继承）。
这个量级不可能、也不该全包成工具——绝大多数是查询和设置，包成工具只会把上下文撑爆。
0.1.0 先把这层摸清登记，工具按需从里面挑：

| 产物 | 体量 | 用途 |
| --- | --- | --- |
| `scripts/dump-sw-api.ps1` | — | 反射 `api\redist` 下的 interop DLL，重跑即刷新，只读不连 SW |
| `docs/api-index.json` | 1.4 MB | 1012 个接口的每个方法：名字、返回值、完整参数签名。机读，写工具前查参数不用猜 |
| `docs/SW2024-API-MAP.md` | 142 KB | 人读版：命名规律、能力分域索引、曲面专节、11 个核心接口的几何方法全签名 |

`SW2024-API-MAP.md` 里几个能直接用的事实：

- 有 **27 组**接口是多世代的（`IBody`/`IBody2`、`IModelDoc`/`IModelDoc2`……），新代码一律取最高号。
- `FeatureData` 类接口 **342 个**，是"参数口袋"不是特征——曲面工具将来全靠 `GetDefinition`/`ModifyDefinition` 两步式。
- 曲面相关方法 **473 个**，散在 **65 个**接口，主体在 `IFeatureManager`（47）、`IModeler`（45）、`IBody2`（41）、`IModelDoc2`（38）。0.2.0 就从这 473 个里挑。

**默认值上的取舍**

- 打开文件默认只读。要改模型必须显式 `readOnly: false`。
- 导出目标已存在时默认拒绝覆盖。
- 建模中途失败默认回滚（`atomic: true`），零件回到调用前的状态。
- 新建的文档没有路径时，保存会明确报错，而不是静默失败。

### 验证

- 6 个 JS 文件 `node --check` 全过。
- Python 单进程往返：`status` 返回 `{"bridge":"ok","python":"3.12.10","notes":"pywin32 可用"}`。
- Node 起 Python 端到端：通过。
- 八个 op 中 `build` / `inspect` / `save` / `export` / `view` **未在真机 SolidWorks 上跑过**——本轮 SW 未启动。下一步就是逐项实机验。
- API 全量导出在 pwsh 7.6.4 上跑通：1012 接口 / 16,319 方法 / 1.4 MB JSON，`ConvertFrom-Json` 回读校验一致。
- 拆包后重跑冒烟：核心包单独起 → 8 个 op；带上三个功能包的 `py/` 目录 → **23 个 op 全被自动发现**（8 + 6 + 4 + 5），Python 3.12.10。
- 全部 24 个 JS 文件 `node --check` 通过，6 个 Python 文件 `py_compile` 通过。

### 已知问题

- `dump-sw-api.ps1` 带中文，仅在 pwsh 7 上能直接跑。用 `powershell.exe`（5.1）跑会因 UTF-8 无 BOM 被按 GBK 解码，报一堆 `Unexpected token`。要么用 pwsh，要么给文件加 BOM。

- 只实现 `sketch / extrude / cut` 三种步骤。圆角、倒角、抽壳、阵列仍在 `dsh-sw-drawing` 里，不重复造。
- 曲面能力为零。`surface.js` 的接口草稿在 `trash/surface-0.2.0-待续.js`。
- `sw_forge_view` 依赖 `ctx.attachments` 才能把图送进对话；没有该服务时只返回本地路径。
- 截图默认落 `D:\DSH-MODELING\shots\`，这个路径写死在 `lib/tools/inspect.js`，后续应改成配置项。

---

## [0.3.0] - 计划中

> 原 0.2.0 规划中；守卫与清点工具占了 0.2.0，本节顺延。

主题：实机验证 + 补齐实体特征。

- 八项 op 逐个在真机 SW 2024 上跑通，把下面"待验"逐条划掉
- 圆角 / 倒角 / 抽壳 / 阵列并入（把 `dsh-sw-drawing` 那套选择层搬过来）
- 特征树编辑与参数回读（和 param 包划清：结构性编辑归本包，数值读写归 param）
- 截图路径从写死改成配置项

曲面、网格、参数各自在独立包里走版本号，不占本包的版本。

---

## 决策记录

**2026-12-06 为什么 0.1.0 不做曲面。**
起因是「先有个能跑的东西」。曲面 API 多、参数杂、失败模式难判，一上手就做曲面，等于在没验证过链路的情况下堆复杂度。先把八样基础功能做实，链路稳了再往上加。

**2026-12-06 为什么复用 `sw_com.py` 而不是重写。**
那份代码里有 34 条实机校准记录（`Save2` 而非 `Save3`、`HoleWizard5` 要选草图点、圆周阵列 `Spacing` 是弧度、审批超时压到 45 秒对齐 DSH 的 60 秒上限……）。重写等于把这些坑再踩一遍，没有任何收益。

**2026-12-06 为什么用注册表而不是继续 if/elif。**
`dsh-sw-drawing` 21 个工具已经铺了 455 行 if/elif。按 0.2.0、0.3.0 的规划还会加十来个，不改结构必然打架。

**2026-12-06 为什么工具名前缀是 `sw_forge_` 而不是 `sw_`。**
`@dshworks/dsh-solidworks` 用裸 `sw_*`（bundle 直接注册，不带前缀）。如果这边也用 `sw_`，两套同时装着会撞名。`sw_forge_` 一眼能看出归属。

**2026-12-06 为什么拆成四个包。**
三条约束：单个包的工具在 4~8 个时模型调用最稳，超过 12 个开始选错；工具该按"接口簇 + 失败模式"分组，曲面那 473 个方法走 `FeatureData` 两步式，和拉伸切除完全不同；装配已经由 `@dshworks` 做得很完整，不做。所以四包：core（文档与 IO）、surface、mesh、param，预留第五个 assembly 位。

**2026-12-06 为什么通道只由核心包起，而不是每个包自带进程。**
SolidWorks 单实例，而"当前选中了什么面、什么边"是**全局状态**。各包各起一个 Python 进程，一个包刚选好的面会被另一个包的选择覆盖——圆角加到错的边上，而且返回值看不出来。所以核心包独占进程，功能包只发 op 名。桥的单例用 `Symbol.for` 挂 `globalThis`，功能包不需要 import 核心包代码，复制两份也能共享。
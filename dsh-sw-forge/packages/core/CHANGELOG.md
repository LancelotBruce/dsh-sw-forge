# 版本记录

格式大致照 Keep a Changelog，版本号用语义化：补丁号修 bug，次版本号加工具，主版本号改协议。

---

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

## [0.2.0] - 计划中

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
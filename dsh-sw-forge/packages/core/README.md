# dsh-sw-forge

SolidWorks 插件，给 DeepSeek Harness 用。**系列里的核心包**。

四个包共用一条 Python 通道、一个 SolidWorks 实例：

```
dsh-sw-forge            文档与 IO      9 个工具   ← 本包，通道归它管
dsh-sw-forge-surface    曲面           6 个工具
dsh-sw-forge-mesh       网格与逆向     4 个工具
dsh-sw-forge-param      参数与配置     5 个工具
```

**本包必须先装。** 它起 Python 进程、持有唯一的桥；另外三个包只发 op 名进来，不自起进程——
因为"当前选中了什么面、什么边"在 SolidWorks 里是全局状态，多进程互踩会让圆角加到错的边上。

0.1.0 做的是**基础闭环**：从新建一个零件，到画出几何、核对尺寸、落盘、导出、截图。

![status](https://img.shields.io/badge/version-0.2.0-blue) ![status](https://img.shields.io/badge/实机验证-SW2024首轮联调-brightgreen)

---

## 九个工具

| 工具 | 用途 |
| --- | --- |
| `sw_forge_status` | 桥、SolidWorks、当前文档，开工前必查 |
| `sw_forge_new` | 新建零件（用 SW 默认模板，不覆盖任何文件） |
| `sw_forge_open` | 打开已有文件，默认只读；`lightweight: true` 装配子件轻化载入 |
| `sw_forge_build` | 草图 + 拉伸 + 切除，一次调用最多 60 步 |
| `sw_forge_inspect` | 体积、面积、重心、包围盒、特征树 |
| `sw_forge_save` | 原地保存，或给路径另存 |
| `sw_forge_export` | STL / STEP / PDF，只写目标文件 |
| `sw_forge_view` | 截图，SaveBMP，不需要窗口可见 |
| `sw_gate_census` | 只读清点：文档总数、空壳、未保存、按类型分布、最近 op 耗时 |

---

## 文档预算守卫（"数零件"）

agent 循环里反复调 `new`，SolidWorks 里会堆出一排"零件 1、零件 2……"空壳（实测 9 → 41）；
`open` 装配又连带载入全部子件。守卫拦在 `new` / `open` 派发之前，无条件执行：

- 三个口径：`total`（全部文档数）、`blanks`（未保存且零实体的空壳）、`unsaved`（有实体未保存）
- `blanks ≥ 3` → `DOC_BUDGET_BLANK`；`total ≥ 25` → `DOC_BUDGET_TOTAL`。拒绝时消息里直接给
  当前实际数、上限和怎么办；`force: true` 单次豁免
- 阈值走环境变量：`SW_FORGE_DOC_BUDGET`（默认 25）、`SW_FORGE_BLANK_BUDGET`（默认 3）
- 只拒绝、不自动回收：空壳的 `GetSaveFlag` 是 True，`CloseDoc` 会弹保存框把进程挂住，
  在 `swDoNotPromptSaveDoc` 的安全回收验证通过之前，不引入会卡死的清理动作
- 想看清现状用 `sw_gate_census`（只读，不阻断）

---

## 一次完整建模长什么样

```jsonc
// 1. 先看链路通不通
sw_forge_status()

// 2. 新建零件
sw_forge_new({ "type": "part" })

// 3. 画一块 60×40、厚 8 的板，中间打个 d10 的孔
sw_forge_build({
  "steps": [
    {
      "op": "sketch",
      "on": "top",
      "entities": [
        { "type": "rectangle", "corner": [0, 0, 0], "opposite": [60, 0, 40] }
      ]
    },
    { "op": "extrude", "sketch": "Sketch1", "depth": 8 },

    {
      "op": "sketch",
      "on": "front",
      "entities": [
        { "type": "circle", "center": [30, 20, 0], "diameter": 10 }
      ]
    },
    { "op": "cut", "sketch": "Sketch2", "end": "through_all" }
  ]
})

// 4. 核对：体积该是 60×40×8 − π×5²×8 ≈ 18,571 mm³
sw_forge_inspect()

// 5. 落盘、导出、看一眼
sw_forge_save({ "path": "D:\\DSH-MODELING\\assets\\示例板.sldprt" })
sw_forge_export({ "path": "D:\\DSH-MODELING\\assets\\示例板.stl" })
sw_forge_view({})
```

每一步都会回读体积和包围盒。**体积对不上就是画错了**，别接着往下做——这是这套工具的主动设计，不是副作用。

---

## 坐标约定

模型空间 `[x, y, z]`，单位 mm，**Y 向上**。

| 基准面 | 方程 | 在它上面画的东西 |
| --- | --- | --- |
| front | z = 0 | 长出来的方向是 ±Z |
| top | y = 0 | 长出来的方向是 ±Y |
| right | x = 0 | 长出来的方向是 ±X |

一块落在 top 面上的板，厚 8，顶面在 y = 8，不是 z = 8。这个约定和 `@dshworks/dsh-solidworks` 一致，两个插件同时装着也不会搞混。

---

## 结构

```
packages/core/
├─ package.json           dsh.bundle.patch → cordis.patch.yml
├─ cordis.patch.yml       注册插件
├─ index.js               Config + GUIDE + apply
├─ CHANGELOG.md           版本记录与决策记录
├─ lib/
│  ├─ bridge-singleton.js 桥的单例（挂 globalThis）+ 收集各包 py 目录
│  ├─ bridge.js           Node ↔ Python 一行 JSON 通道
│  ├─ registry.js         工具注册表（defineTool）
│  └─ tools/
│     ├─ common.js        返回格式、错误口径、三验
│     ├─ status.js        sw_forge_status
│     ├─ document.js      new / open / save
│     ├─ build.js         build
│     ├─ inspect.js       inspect / export / view
│     └─ gate.js          sw_gate_census
└─ py/
   ├─ forge_server.py     主循环 + op 自动发现（扫 ops_*.py）+ 文档预算守卫
   ├─ ops_doc.py          九个 op
   └─ sw_com.py           COM 层（取自 dsh-sw-drawing，已验证）
```

仓库根还有 `docs/`（API 地基）和 `scripts/`（导出脚本），那是全系列共用的，不在本包内。

---

## API 地基

SW 2024 的 COM 面是 **1012 个接口、16,319 个方法**。这个量级不打包成工具，先登记成可查的目录：

```powershell
# 在仓库根跑（重跑即刷新，只读反射，不需要 SW 在运行）
pwsh -File .\scripts\dump-sw-api.ps1
```

| 文件 | 怎么用 |
| --- | --- |
| `docs/api-index.json` | 机器查。写新工具前，先在这里确认方法名和参数顺序 |
| `docs/SW2024-API-MAP.md` | 人查。命名规律、能力分域索引、曲面专节、11 个核心接口的几何方法全签名 |

这份目录替掉的是"猜 API"：`FeatureBossThicken` 要 7 个参数、`InsertSweepSurface` 现在到第 3 代、`IBody` 和 `IBody2` 该用哪个——都在文件里，不用去翻 SW 文档。

顺带一个例子：`swSetValueInConfiguration_e` 里"当前配置"是 **1** 不是 0，这个数是靠这份地基查出来的，不是推出来的。猜错会把整个系列的配置一起改掉。

注意脚本里带中文，得用 **pwsh 7** 跑；`powershell.exe` 5.1 会按 GBK 解码 UTF-8 无 BOM 文件，直接语法报错。

---

## 两个设计决定

**工具注册表，不是 if/elif。**
`dsh-sw-drawing` 的 `call_tool` 从 755 行铺到 1210 行，21 个工具已经难找。这里每个工具自己 `defineTool()`，重名在启动时就炸，不拖到运行时。

**复用 `sw_com.py`，不重写 COM。**
那份代码里有 34 条实机校准：`Save2` 而非 `Save3`、`HoleWizard5` 要选草图点、圆周阵列的 `Spacing` 其实是弧度、`_byref_int` 不传 `VARIANT` 就 `DISP_E_TYPEMISMATCH`。重写等于把这些坑再踩一遍。

---

## 四套插件的分工

| 能力 | dsh-sw-drawing | @dshworks | core | surface | mesh | param |
| --- | --- | --- | --- | --- | --- | --- |
| 草图 / 拉伸 / 切除 | ✅ | ✅ | ✅ | | | |
| 圆角 / 倒角 / 抽壳 / 阵列 | ✅ | ✅ | ❌ | | | |
| 曲面 | ❌ | ❌ | | ✅ | | |
| 网格 / STL 逆向 | ❌ | ❌ | | | ✅ | |
| 参数 / 配置 / 方程式 | ❌ | ❌ | | | | ✅ |
| 装配 / 干涉 / BOM | ❌ | ✅ | 暂不做 | | | |
| GB 图框、三视图 | ✅ | ❌ | ❌ | | | |

工具名前缀各不相同（`sw_` / `sw_forge_` / `sw_surf_` / `sw_mesh_` / `sw_param_`），四套可以同时装。

---

## 安装

**本包必须先装**，另外三个功能包依赖它起通道。

```powershell
cd E:\DevTools\dsh\profiles\desktop
npm install D:\DSH-MODELING\dsh-sw-forge\packages\core
```

要曲面/网格/参数时再依次加装 `packages\surface`、`packages\mesh`、`packages\param`。

装完重启 DSH。改 `lib/` 或 `index.js` 要重启 DSH；改 `py/` 只需重启 Python 端。

---

## 状态

0.1.0 的 JS 侧和 Python 侧都过了一轮冒烟：24 个 JS 文件 `node --check`、6 个 Python 文件 `py_compile`、一行 JSON 往返、
带上三个功能包的 `py/` 目录时 **23 个 op 全被自动发现**（8 + 6 + 4 + 5）。

0.2.0 的守卫与清点：离线单测 21 项全过（假 SW 对象），真机拒绝路径也验证过——
`new` / `open` 在文档超标时返回结构化错误（`DOC_BUDGET_BLANK` / `DOC_BUDGET_TOTAL`），
不出弹窗、被拒后进程仍响应下一条请求。"连续 `new` 十次总数不超过 2"这类完整验收需要
干净会话，真机当时正开着几十个文档（守卫按设计拒绝一切 new/open），留到清完会话再跑。

**还没在真机 SolidWorks 2024 上跑过**——因为本轮改代码时 SW 没启动。八个工具里只有 `status` / `new` / `open` 在真机上通过（导出过一个真实的 `手机支架-底座.sldprt`）。`build` / `inspect` / `save` / `export` / `view` 的实机验证是下一步，验证顺序和判断标准见 `CHANGELOG.md`。

在那之前，别把它装进生产 profile。
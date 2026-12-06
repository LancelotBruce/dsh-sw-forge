# dsh-sw-forge

四个 SolidWorks 插件包，给 DeepSeek Harness 用。共用一条 Python 通道、一个 SolidWorks 实例。

```
dsh-sw-forge            文档与 IO      8 个工具   sw_forge_*
dsh-sw-forge-surface    曲面           6 个工具   sw_surf_*
dsh-sw-forge-mesh       网格与逆向     4 个工具   sw_mesh_*
dsh-sw-forge-param      参数与配置     5 个工具   sw_param_*
                                       —— 合计 23 个
```

第五个 `dsh-sw-forge-assembly`（装配）留了位置，暂不做——`@dshworks/dsh-solidworks` 在装配/干涉/BOM 上已经很完整，重复造没有收益。

---

## 为什么拆成四个包

**工具数量的上限。** 单个包 4~8 个工具时模型调用最稳，超过 12 个开始选错工具。你现有的 `dsh-sw-drawing` 有 21 个，`call_tool` 铺了 1,210 行，已经到顶。

**接口簇不同。** 曲面那 473 个方法几乎全走 `I*FeatureData` 两步式（`GetDefinition` → 改 → `ModifyDefinition`）；网格靠 `IMeshBody`；参数靠 `IDimension` / `IEquationMgr`。三套接口簇、三套失败模式，混在一个包里，包内共享的代码反而更少。

**装什么由需求决定。** 只做实体建模就只装 core；要画曲面加 surface；要逆向加 mesh。

---

## 通道只由核心包起，这是硬约束

SolidWorks 是单实例，而**"当前选中了什么面、什么边"是全局状态**。

如果每个包各起一个 Python 进程，一个包刚选好的面会被另一个包的选择覆盖——圆角加到错的边上，而且返回值看不出来。所以：

- `dsh-sw-forge` 独占 Python 进程，持有唯一的桥
- 功能包只发 op 名进来，**不 import 核心包代码**，只认三个 `Symbol.for` 键
- 桥的单例挂在 `globalThis` 上，两个包被装成两份 `node_modules` 也共享同一个对象
- Python 侧自动发现：核心包扫自己目录 + `SW_FORGE_OP_PATH` 里各目录的 `ops_*.py`

加一个新包只需要：写 `py/ops_<域>.py` 导出 `OPS` 字典 → 在自己 `index.js` 里 `addOpsDir(join(HERE,'py'))`。主循环一行不用改。

---

## 安装

按顺序，核心包先：

```powershell
cd E:\DevTools\dsh\profiles\desktop

npm install D:\DSH-MODELING\dsh-sw-forge\packages\core
npm install D:\DSH-MODELING\dsh-sw-forge\packages\surface
npm install D:\DSH-MODELING\dsh-sw-forge\packages\mesh
npm install D:\DSH-MODELING\dsh-sw-forge\packages\param
```

只装 core 也能跑，另外三个按需加。功能包没装时，对应前缀的工具根本不会出现在工具列表里，不占上下文。

装完重启 DSH。改 `lib/` 或 `index.js` 要重启；改 `py/` 只需重启 Python 端（调一次 `sw_forge_status` 会重起进程）。

前置条件：SolidWorks 已手动打开，Python 是 `py -3`（实测 3.12.10）且装了 `pywin32`。

---

## 一次完整的活长什么样

```jsonc
// 0. 先看链路
sw_forge_status()

// 1. 建实体
sw_forge_new({ "type": "part" })
sw_forge_build({
  "steps": [
    { "op": "sketch", "on": "top", "entities": [
        { "type": "rectangle", "corner": [0,0,0], "opposite": [60,0,40] } ] },
    { "op": "extrude", "sketch": "Sketch1", "depth": 8 }
  ]
})

// 2. 做一个曲面并加厚
sw_surf_revolve({ "sketch": "Sketch2", "angle": 180 })
sw_surf_stitch({ "formSolid": false })
sw_surf_thicken({ "thickness": 2 })

// 3. 出系列件
sw_param_list({})
sw_param_set({ "values": [{ "name": "D1@Sketch1", "value": 80 }], "scope": "all" })

// 4. 核对、落盘、出图
sw_forge_inspect({})
sw_forge_save({ "path": "D:\\DSH-MODELING\\assets\\件.sldprt" })
sw_forge_export({ "path": "D:\\DSH-MODELING\\assets\\件.step" })
sw_forge_view({})
```

**体积对不上就是画错了，别接着往下做**——这是这套工具的主动设计，不是副作用。

---

## 仓库结构

```
dsh-sw-forge/
├─ package.json              workspace 根，不发布
├─ docs/                     API 地基（全仓库共用）
│  ├─ api-index.json         1012 接口 / 16,319 方法签名
│  └─ SW2024-API-MAP.md      命名规律 + 能力分域 + 曲面专节
├─ scripts/
│  ├─ dump-sw-api.ps1        反射导出 API 清单
│  └─ check-syntax.mjs       全包语法自检
└─ packages/
   ├─ core/                  dsh-sw-forge            8 工具
   │  ├─ lib/bridge-singleton.js   桥的单例 + op 目录收集
   │  ├─ lib/bridge.js             Node ↔ Python 一行 JSON
   │  ├─ py/forge_server.py        主循环 + op 自动发现
   │  ├─ py/ops_doc.py             八个 op
   │  └─ py/sw_com.py              943 行 COM 层（含 34 条实机校准）
   ├─ surface/               dsh-sw-forge-surface    6 工具
   ├─ mesh/                  dsh-sw-forge-mesh       4 工具
   └─ param/                 dsh-sw-forge-param      5 工具
```

每个包都是自包含的 npm 包：`package.json` + `cordis.patch.yml` + `index.js` + `lib/` + `py/`。
功能包的 `lib/` 里那三个文件（`link.js` / `registry.js` / `tools/common.js`）是刻意复制的，
不走跨包 import——几十行的壳，复制成本低于依赖解析失败时的排查成本。

---

## 状态

| 包 | 版本 | 语法/链路 | 实机 |
| --- | --- | --- | --- |
| core | 0.1.0 | ✅ 23 op 全发现 | `build`/`inspect`/`save`/`export`/`view` 待验 |
| surface | 0.1.0 | ✅ | 六个全待验 |
| mesh | 0.1.0 | ✅ | 四个全待验 |
| param | 0.1.0 | ✅ | 五个全待验 |

**只有 `status` / `new` / `open` 在真机上跑通过**（导出了一个真实的 `手机支架-底座.sldprt`）。其余 nineteen 个工具都需要在开着 SolidWorks 的机器上逐个验。

在那之前别装进生产 profile。

---

## 和别的插件怎么分工

| 能力 | `dsh-sw-drawing` | `@dshworks/dsh-solidworks` | 这套 |
| --- | --- | --- | --- |
| 草图 / 拉伸 / 切除 | ✅ | ✅ | ✅ core |
| 圆角 / 倒角 / 抽壳 / 阵列 | ✅ | ✅（8 种 op） | ❌ 不重复造 |
| 曲面 | ❌ | ❌ | ✅ surface |
| 网格 / STL 逆向 | ❌ | ❌ | ✅ mesh |
| 参数 / 配置 / 方程式 | ❌ | ❌ | ✅ param |
| 装配 / 干涉 / BOM | ❌ | ✅ | 暂不做 |
| GB 图框 / 三视图 | ✅ | ❌ | ❌ |

工具名前缀各不相同（`sw_` / `sw_forge_` / `sw_surf_` / `sw_mesh_` / `sw_param_`），四套可以同时装。
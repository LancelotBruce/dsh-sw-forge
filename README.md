# dsh-sw-forge

![version](https://img.shields.io/badge/version-0.3.0-blue) ![platform](https://img.shields.io/badge/SolidWorks-2024-orange) ![license](https://img.shields.io/badge/license-MIT-green)

给 [DeepSeek Harness](https://github.com/deepseek-ai/DeepSeek-Harness) 用的 SolidWorks 自动化插件套件。四个包、25 个工具，共用一条 Python COM 通道和同一个 SolidWorks 实例。

## 包一览

| 包 | 工具 | 前缀 | 能力 | 依赖 |
| --- | --- | --- | --- | --- |
| `dsh-sw-forge` | 10 | `sw_forge_*` / `sw_gate_*` | 文档、草图、拉伸/切除、检查、保存、**关文档**、导出、截图、清点 | 必装，通道归它 |
| `dsh-sw-forge-surface` | 6 | `sw_surf_*` | 曲面：旋转、放样、缝合、加厚 | core |
| `dsh-sw-forge-mesh` | 4 | `sw_mesh_*` | 网格与 STL 逆向 | core |
| `dsh-sw-forge-param` | 5 | `sw_param_*` | 尺寸、配置、方程式 | core |

合计 25 个工具。功能包不装就不出现对应工具，不占上下文。

## 为什么拆成四个包

- **工具数量有上限**：单包 4~8 个时模型选择最稳，超过 12 个开始选错工具。
- **接口簇不同**：曲面几乎全走 `I*FeatureData` 两步式（`GetDefinition` → 改 → `ModifyDefinition`），网格走 `IMeshBody`，参数走 `IDimension` / `IEquationMgr`。三套失败模式，混在一个包里共享代码反而更少。

## 通道只由核心包起

SolidWorks 是单实例，而"当前选中了什么面、什么边"是全局状态。如果每个包各起一个 Python 进程，一个包刚选好的面会被另一个包覆盖——圆角加到错的边上，返回值还看不出来。所以：

- `dsh-sw-forge` 独占 Python 进程，持有唯一的桥
- 功能包只发 op 名进来，不 import 核心包代码，只认三个 `Symbol.for` 键
- 桥的单例挂在 `globalThis` 上，两个包被装成两份 `node_modules` 也共享同一个对象
- Python 侧自动发现：核心包扫自己目录 + `SW_FORGE_OP_PATH` 里各目录的 `ops_*.py`

加一个新包只需要：写 `py/ops_<域>.py` 导出 `OPS` 字典 → 在自己 `index.js` 里 `addOpsDir()`。主循环一行不用改。

## 安装

核心包先装，功能包按需：

```powershell
cd <DSH profile 目录>

npm install <本仓库路径>\dsh-sw-forge\packages\core
npm install <本仓库路径>\dsh-sw-forge\packages\surface
npm install <本仓库路径>\dsh-sw-forge\packages\mesh
npm install <本仓库路径>\dsh-sw-forge\packages\param
```

装完重启 DSH。改 `lib/` 或 `index.js` 要重启；改 `py/` 只需重启 Python 端（调一次 `sw_forge_status` 会重起进程）。

前置条件：SolidWorks 已手动打开；Python 用 `py -3`（实测 3.12.10）并装好 `pywin32`。

## 一次完整的活

```jsonc
sw_forge_status()                          // 先看链路通不通
sw_forge_new({ "type": "part" })
sw_forge_build({ "steps": [
  { "op": "sketch", "on": "top", "entities": [
      { "type": "rectangle", "corner": [0,0,0], "opposite": [60,0,40] } ] },
  { "op": "extrude", "sketch": "Sketch1", "depth": 8 }
]})
sw_forge_inspect({})                       // 体积对不上就是画错了，别往下做
sw_forge_save({ "path": "out.sldprt" })
sw_forge_export({ "path": "out.step" })
sw_forge_close({})                         // 不关就一直占内存，一个零件约 1.6 GB
```

## 状态

0.1.1 在 SolidWorks 2024 上完成首轮实机联调：当时的 23 个工具跑过一遍，修复 7 类真机问题——COM 调用参数（`VARIANT` / 零参属性取 `_value`）、模型空间草图点投影到草图局部 2D、`OpenDoc6` 缺 `Configuration`、保存到当前文档时 `WinError 32`、选择上下文（`Select2` 显式文档、body 经 feature 选）、放样 `mark`、`Callout` 参数。

0.3.0 补**文档生命周期闭环**：`sw_forge_close` + 归属簿 `OWNED` + 守卫触线时 `_reclaim()` 自动回收 + status/census 文档面板与 SW 内存读数。起因是工具链里根本没有"关文档"这个动作，`save` 只起名不释放，文档只增不减。三条实测约束：只能用 `ISldWorks.CloseDoc(title)`（`IModelDoc2.Close()` 会打死 SW）、标题必须现读（`SaveAs` 后旧标题是静默空操作）、`swDoNotPromptSaveDoc` 在本机 SW2024 不存在。实测一次回收 235 MB。

close 同时改成**先保存再关闭**：存完确认脏标记清了才关，存不上就不关；守卫的自动回收同样先落盘。顺带修掉 `Save2` 返回值被当布尔（`0` 才是成功，原来每次原地保存都误报失败）。

真机验收走完 60×40×8 板（体积 19,200 mm³ 回读自洽）与 40×30×10 板（12,000 mm³ → save 67846 bytes → close）。这是真机跑通，不等于全场景验收；逐包的已知限制见各包 `CHANGELOG.md`。

## 仓库结构

```
dsh-sw-forge/                 工程根
├─ docs/                      SW2024 API 地基
│  ├─ api-index.json          1012 接口 / 16,319 方法签名
│  └─ SW2024-API-MAP.md       命名规律、能力分域、曲面专节
├─ scripts/                   dump-sw-api.ps1 / check-syntax.mjs
└─ packages/
   ├─ core/                   dsh-sw-forge           10 工具
   ├─ surface/                dsh-sw-forge-surface   6 工具
   ├─ mesh/                   dsh-sw-forge-mesh      4 工具
   └─ param/                  dsh-sw-forge-param     5 工具
lessons/                      API 地基构建与链路冒烟复盘
```

每个包自包含：`package.json` + `cordis.patch.yml` + `index.js` + `lib/` + `py/`。功能包 `lib/` 里那几个壳文件是刻意复制的，不走跨包 import——几十行，复制成本低于依赖解析失败时的排查成本。

## 与其它插件分工

| 能力 | `dsh-sw-drawing` | `@dshworks/dsh-solidworks` | 本套 |
| --- | --- | --- | --- |
| 草图 / 拉伸 / 切除 | ✅ | ✅ | ✅ core |
| 圆角 / 倒角 / 抽壳 / 阵列 | ✅ | ✅ | ❌ 不重复造 |
| 曲面 | ❌ | ❌ | ✅ surface |
| 网格 / STL 逆向 | ❌ | ❌ | ✅ mesh |
| 参数 / 配置 / 方程式 | ❌ | ❌ | ✅ param |
| 装配 / 干涉 / BOM | ❌ | ✅ | 暂不做 |
| GB 图框 / 三视图 | ✅ | ❌ | ❌ |
| 关文档回收内存 | ❌ | ✅ | ✅ core |

工具名前缀各不相同（`sw_forge_` / `sw_surf_` / `sw_mesh_` / `sw_param_`），四套可以同时装。

## 许可

MIT，见 [LICENSE](LICENSE)。
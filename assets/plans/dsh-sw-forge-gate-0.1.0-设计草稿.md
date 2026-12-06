# dsh-sw-forge-gate 0.1.0 设计草稿

> **状态：设计阶段。没有写代码，没有实机验证。**
> 按约定，未实践的东西一律留在资源库，不进 `dsh-sw-forge` 仓库。
> 起草时间：2026-12-06

---

## 1. 为什么单独成一个包

现有 23 个工具里，和"检查"沾边的只有 4 个，但都够不上交付质检：

| 工具 | 实际在做什么 | 缺口 |
|---|---|---|
| `sw_param_check` | 重建、报重建错误数、欠定义草图清单 | 只查"模型自身一致性"，不查规范 |
| `sw_forge_inspect` | 读体积、面积、质量、重心、包围盒、特征树 | 只出数，不出结论，靠人判断 |
| `sw_mesh_compare` | 网格包围盒对实体包围盒，三向偏差 + 容差判定 | 只比包围盒，形状变了它看不出来 |
| `sw_forge_export` | 导 PDF / DWG | 不算检查 |

**核心分野：`inspect` 出数，`gate` 出判定。**

gate 的每个工具都必须返回 `pass / fail` 加一句为什么，不能只丢一堆数字让人自己看。这是它值得单独成包的唯一理由。

---

## 2. 命名

包名：**`dsh-sw-forge-gate`**
工具前缀：`sw_gate_*`

不叫 `audit`：audit 是列清单给人看，gate 是拍板放不放行。
不叫 `qc`：容易被理解成工厂那套。
不叫 `inspect`：和 core 包已有的 `sw_forge_inspect` 撞名。

---

## 3. 工具清单（5 个）

### 3.1 `sw_gate_interference` —— 干涉检查

装配体专用。是 gate 里唯一能自动给出确定结论的，优先级最高。

**API 已查实：**

- 入口：`IAssemblyDoc.get_InterferenceDetectionManager() -> InterferenceDetectionMgr`
- `IInterferenceDetectionMgr`（31 方法）关键几个：
  - `GetInterferenceCount()` / `GetInterferences()` / `IGetInterferences()`
  - `GetInterferenceComponents()`
  - `set_IgnoreHiddenBodies` / `set_TreatCoincidenceAsInterference` / `set_IncludeMultibodyPartInterferences` / `set_TreatSubAssembliesAsComponents` / `set_UseTransform`
  - `Done()` —— 用完必须调，否则管理器状态残留
  - `ExportResults()` —— 可以顺手导一份报告
- `IInterference`（9 方法）每条结果能读：
  - `get_Volume` —— 干涉体积，这是判严重程度的关键
  - `get_IsPossibleInterference` —— 可能是"配合处巧合重叠"，可以降级
  - `get_IsFastener` —— 紧固件干涉，通常单独分类
  - `GetComponentCount()` / `IGetComponents()` —— 涉及哪几个零件
  - `set_Ignore` —— 被忽略的条目会被跳过

**判定草案：**

```
有效干涉 = 总数 - 已忽略 - IsPossibleInterference
有效干涉 == 0        -> pass
有效干涉 >  0        -> fail，按体积降序列前 N 条（零件名 + 体积）
```

**参数需要一个开关：** `coincidence`（是否把面贴合算作干涉），默认 false。装配体里大量零件是贴面配合，真按干涉算会满屏报警，这个开关不设工具没法用。

**坑：** `Done()` 不调会让下一次检查拿旧结果，而且 SW 不报错。

---

### 3.2 `sw_gate_geometry` —— 几何体检

零件和装配体都能用，逐个实体查。

**API 已查实（`IBody2`，227 方法）中直接相关的：**

| 方法 | 返回 | 用途 |
|---|---|---|
| `Check()` | Int32 | 实体拓扑检查 |
| `Check2()` | Int32 | 同上，参数不同 |
| `get_Check3()` | FaultEntity | **能定位到出错的那个面/边**，最有价值 |
| `Diagnose()` | DiagnoseResult | 诊断结果对象 |

**判定草案：**

```
任一实体 Check 失败            -> fail，报实体名 + 故障图元
实体数为 0                     -> fail（空零件）
曲面体存在且用户要求实体       -> fail（未缝合）
全部通过                       -> pass
```

`get_Check3()` 返回 `FaultEntity` 是关键——能直接告诉模型"第 3 个实体的某个面有问题"，而不是笼统地说检查失败。

---

### 3.3 `sw_gate_property` —— 属性完整性

最轻的一个，纯读，不会失败，适合先做。

**检查项草案：**

- 材料是否指派（`IPartDoc.GetMaterialPropertyName2`）
- 自定义属性是否齐全（`IModelDocExtension.GetCustomPropertyNames` / `GetCustomProperty`），必填项由调用方传入
- 单位制是否与预期一致
- 质量是否可算（`IMassProperty2`）

**判定草案：**

```
必填属性缺失 > 0  -> fail，列出缺哪几个
材料未指派        -> fail
其余              -> pass
```

必填项用参数传（`required: ["PartNo","Material","Revision"]`），不写死在代码里。

---

### 3.4 `sw_gate_drawing` —— 工程图质检

依赖 `.slddrw`，难度最高，建议放最后做。

**检查项草案（都需要先验证 API 可行性，见第 7 节）：**

- 视图数量是否达到预期（`IDrawingDoc` / `IView` 遍历）
- 是否有视图为空或引用丢失（断链）
- 尺寸是否漏标（图纸里有几何但没有尺寸）
- BOM 表是否与装配体零件数一致（`IBomTable` / `IBomFeature`）
- 图纸比例、图幅是否符合模板

**判定草案：**

```
断链视图 > 0        -> fail
BOM 行数 != 装配零件数 -> fail
其余                -> warn（不拦，只提示）
```

**注意：** 这一类只能做"结构性检查"，做不了"标注合不合规范"——那需要读每个标注的字体、箭头、标准，成本极高，v0.1 不碰。

---

### 3.5 `sw_gate_run` —— 汇总判定

串行跑前四个能跑的，返回总判定。

**判定草案：**

```
1. 判断文档类型（sldprt / sldasm / slddrw）
2. 按类型选可跑的子检查
3. 串行执行，任何一个 fail 继续跑完（要完整清单，不能第一个就停）
4. 总判定 = 全部 pass 才 pass
5. 返回：总判定 + 每项的 pass/fail + 拦截原因列表
```

**为什么串行不停：** 交付前要知道全部问题，一次改完。跑到第一个错就返回，用户得来回跑五趟。

---

## 4. 判定规则的来源（资源库里的参考实现）

路径：`D:\DSH-MODELING\assets\community-plugins\solidworks-automation-skill\`

这个仓库有一整套独立于建模的审查层，规则怎么定可以直接借鉴：

| 文件 | 体量 | 借鉴什么 |
|---|---|---|
| `scripts\sw_review.py` | 1137 行 | 总审查入口的组织方式、检查项怎么汇总 |
| `scripts\dfm_review.py` | 1066 行 | 可制造性检查的规则怎么落地、阈值怎么表达 |
| `scripts\design_rule_check.py` | 829 行 | 设计规则库的检查循环 |
| `scripts\design_rule_profiles.py` | — | 规则怎么配置化（不写死在代码里） |
| `scripts\sw_tolerance_extract.py` | — | 从工程图提取公差 |
| `apps\desktop\cad_workbench\reviewer_gate.py` | 23.5 KB | 交付门禁：格式校验 + 规格符合性比对 |
| `scripts\sw_sketch_quality.py` | 90 行 | 草图质量的判定口径（短，可直接读） |

**只借思路，不搬代码。** 那个仓库是 Tauri 桌面 + 队列 + 编排器的重型框架，依赖重，和轻量工具集不是一路。

---

## 5. API 可行性（本轮已查证）

| 能力 | 接口 | 结论 |
|---|---|---|
| 干涉检查 | `IInterferenceDetectionMgr`(31) + `IInterference`(9) | ✅ 完整可做 |
| 实体几何体检 | `IBody2.Check/Check2/get_Check3/Diagnose` | ✅ 可做，还能定位故障图元 |
| 质量属性 | `IMassProperty`(37) / `IMassProperty2`(23) | ✅ 已用过 |
| 属性读取 | `IModelDocExtension` / `IPartDoc` | ✅ 常规读 |
| 拔模分析 | `IDraftFeatureData2`(34) | ⚠️ 那是**拔模特征**的数据，不是拔模分析结果，别混 |
| 壁厚分析 | —— | ❌ 索引里没有任何 Thickness 接口 |
| Design Checker | —— | ❌ 独立 add-in，不暴露 COM |

---

## 6. 明确不做（v0.1）

- **壁厚分析** —— 没有接口，只能自己打射线算，结果还不稳。性价比太低。
- **拔模 / 底切分析** —— 同上，SW 里是独立插件。
- **Design Checker** —— 独立 add-in，调不到。
- **图纸标注规范性** —— 要逐条读标注的字体箭头标准，成本极高，可以永远不做。

---

## 7. 待验证清单（写代码前必须实机确认）

1. `get_InterferenceDetectionManager()` 在**非装配体**文档上调用返什么——返回 None 还是抛异常？决定错误码怎么给。
2. 干涉检查在大装配上的耗时：拿 `assets\samples\advdrawings\98food processor.sldasm`（58 个文件、10 个装配体）实测一次。
3. `get_TreatCoincidenceAsInterference` 的默认值是什么——这直接决定要不要每次显式设置。
4. `IBody2.Check()` 对**曲面体**返回什么：是正常返回还是报错。曲面包里缝合出来的面片要过这一关。
5. `FaultEntity` 对象能读到什么（面？边？索引？）——决定 fail 信息能详细到什么程度。
6. `IDrawingDoc` 遍历视图的正确方法名，以及断链视图怎么识别。
7. 阈值怎么定：干涉体积多大算"真干涉"？1 mm³ 的干涉是精度误差还是真撞上了。这个大概率要由调用方传，不给默认值。

---

## 8. 落地顺序

```
第 1 步  sw_gate_interference    API 最完整，价值最高，先做
第 2 步  sw_gate_geometry        纯体检，不会误判，好验证
第 3 步  sw_gate_property        最简单，半小时的量
第 4 步  sw_gate_run             前三个稳了再串
第 5 步  sw_gate_drawing         最难，等上面的实机经验积累够了再说
```

前四个跑通就是可用的交付质检，第五个可以单独再排一个版本。
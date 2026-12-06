# dsh-sw-forge-gate 0.1.0 代码草稿 —— 第一个工具 sw_gate_interference

> **状态：草稿。没进仓库，没跑过，SW 没启动。**
> 放在资源库，等实机验证通过再搬进 `D:\DSH-MODELING\dsh-sw-forge\packages\gate\`。
> 写法完全照现有四包：JS 侧 `defineTool` + `call('op', args, exec)`，Python 侧 `OPS = {...}` 字典。

---

## 一、为什么先写这一个

`IInterferenceDetectionMgr` 是审核能力里 API 最完整的一档（31 个方法，`IInterference` 还有 9 个），
而且是唯一能给出"确定结论"的——干涉体积是实数，不是主观判断。
geometry 虽然也能过，但 `IBody2.Check()` 的返回值语义还没实测，先啃硬骨头不如先啃最稳的。

---

## 二、JS 侧：`lib/tools/gate.js`

```js
/**
 * 交付质检：干涉检查。
 *
 * 和 core 的 sw_forge_inspect 的分野——
 *   inspect 出数（体积多少、包围盒多大），
 *   gate 出判定（过 / 不过，为什么不过）。
 *
 * 前提：SolidWorks 已启动，活动文档是一个**装配体**。零件调这个会明确报错，不是静默返回 0。
 */

import { defineTool } from '../registry.js'
import { textOnly, failure, round } from './common.js'

function verdictLine(v) {
  return v === 'pass' ? '判定：放行' : '判定：不放行'
}

function describe(d) {
  const lines = [verdictLine(d.verdict)]
  lines.push(`装配体：${d.assembly}（${d.total} 处干涉）`)

  const filtered = []
  if (d.possible) filtered.push(`${d.possible} 处可能是配合处巧合重叠`)
  if (d.ignored) filtered.push(`${d.ignored} 处已标记忽略`)
  if (d.belowMin) filtered.push(`${d.belowMin} 处小于最小体积`)
  if (filtered.length) lines.push(`已排除：${filtered.join('，')}`)

  if (d.counted === 0) {
    lines.push('计入的有效干涉 0 处。')
    return lines.join('\n')
  }

  lines.push(`计入的有效干涉 ${d.counted} 处，按体积降序：`)
  d.items.forEach((it, i) => {
    const parts = it.components.length ? it.components.join(' × ') : '（读不到零件名）'
    const tags = []
    if (it.fastener) tags.push('紧固件')
    if (it.possible) tags.push('可能巧合')
    const tail = tags.length ? `  [${tags.join(', ')}]` : ''
    lines.push(`  ${i + 1}. ${round(it.volumeMm3)} mm³ — ${parts}${tail}`)
  })

  if (d.truncated) lines.push(`（共 ${d.counted} 处，只列了前 ${d.items.length} 处）`)
  if (d.notes) lines.push(d.notes)
  return lines.join('\n')
}

export function makeGateTools({ call }) {
  const tools = []

  tools.push(defineTool({
    name: 'sw_gate_interference',
    description:
      '交付质检：跑一遍装配体干涉检查，给出放行 / 不放行的判定。' +
      '前提是活动文档为装配体；零件调用会返回 NOT_ASSEMBLY，不会假装 0 干涉。' +
      '默认不把"面贴合"当干涉——装配体里大量零件本来就是贴面的，真按干涉算会满屏报警。' +
      '要查贴合重叠就把 coincidence 设成 true。',
    parameters: {
      type: 'object',
      properties: {
        coincidence: {
          type: 'boolean',
          description: '是否把面重合（零厚度贴合）算作干涉，默认 false',
        },
        minVolumeMm3: {
          type: 'number',
          description: '小于这个体积（mm³）的干涉不算数，默认 0 表示不过滤。用来滤掉建模精度造成的微小重叠',
        },
        ignoreHidden: {
          type: 'boolean',
          description: '是否忽略隐藏零件，默认 true',
        },
        limit: {
          type: 'number',
          description: '最多列几处，按体积降序，默认 10',
        },
        doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 300_000,   // 大装配跑干涉慢，给足
    async execute(args, exec) {
      try {
        return { text: describe(await call('gate_interference', args, exec)) }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  return tools
}
```

---

## 三、Python 侧：`py/ops_gate.py`

```python
# -*- coding: utf-8 -*-
"""
交付质检：干涉检查。

由核心包的 forge_server.py 通过 SW_FORGE_OP_PATH 发现并合并进操作表。

────────────────────────────────────────────────────────────
三个必须说清楚的地方
────────────────────────────────────────────────────────────

1) Done() 必须调。
   IInterferenceDetectionMgr 跑完不清场，下一次检查会拿旧结果，而且 SW 不报错。
   所以下面用 try/finally 包住，异常路径也要 Done()。

2) 属性名两种写法都试。
   pywin32 访问 interop 的 get_Xxx 属性时，有的版本认 .Xxx，有的只认 .get_Xxx()。
   这不是猜，是之前调 swconst 枚举时踩过的同一类问题。
   三个取值点（管理器、干涉结果、零件名）各写了一个 _getter 双路兜底。

3) 零件调用要明确报错。
   干涉检查只对装配体有意义。零件上返回 0 处干涉是"假通过"，
   比报错更危险——所以这里先判文档类型，不合格直接抛。

状态：0.1.0 **未实机验证**。跑过之后把下面的 TODO 逐条改成定论。
"""

import sw_com
from sw_forge_runtime import _target_doc, _need, log


# ------------------------------------------------------------ 双路取值

def _getter(obj, name):
    """先试属性写法，再试 get_ 方法写法。两路都失败返回 None，不抛。"""
    if obj is None:
        return None
    for candidate in (name, "get_" + name):
        try:
            value = getattr(obj, candidate)
        except Exception:  # noqa: BLE001
            continue
        try:
            return value() if callable(value) else value
        except Exception:  # noqa: BLE001
            continue
    return None


def _setter(obj, name, value):
    """set_Xxx 同理，双路兜底。设不进去不算致命，记一条 note 就行。"""
    if obj is None:
        return False
    for candidate in (name, "set_" + name):
        try:
            attr = getattr(obj, candidate)
        except Exception:  # noqa: BLE001
            continue
        try:
            if callable(attr):
                attr(value)
            else:
                setattr(obj, candidate, value)
            return True
        except Exception:  # noqa: BLE001
            continue
    return False


# ------------------------------------------------------------ 读一条干涉

def _component_names(interference):
    """读出这条干涉涉及哪些零件，返回名字列表。读不到就返回空列表，不拖垮整体。"""
    raw = _getter(interference, "Components")
    if raw is None:
        # IGetComponents 可能要求逐条取，签名未验证，失败就放弃
        return []
    try:
        comps = list(raw)
    except Exception:  # noqa: BLE001
        return []

    names = []
    for comp in comps:
        name = _getter(comp, "Name2") or _getter(comp, "Name")
        names.append(str(name) if name else "（未命名零件）")
    return names


def _read_items(mgr, limit):
    """把管理器里的干涉逐条读出来。结构缺损的条目跳过，不让一条坏数据废掉整份报告。"""
    count = _getter(mgr, "InterferenceCount")
    try:
        count = int(count or 0)
    except Exception:  # noqa: BLE001
        count = 0

    raw = _getter(mgr, "Interferences")
    items = []
    if raw is not None:
        try:
            for itf in list(raw):
                items.append(_one_item(itf))
        except Exception as exc:  # noqa: BLE001
            log("干涉结果读取中断: %s" % exc)

    # 拿不到结果数组时退回按条取
    if not items and count > 0:
        for i in range(count):
            itf = _getter(mgr, "Interferences")  # TODO 实机确认是否需要索引参数
            if itf is None:
                break
            items.append(_one_item(itf))

    return count, items


def _one_item(itf):
    try:
        volume = float(_getter(itf, "Volume") or 0.0)
    except Exception:  # noqa: BLE001
        volume = 0.0
    return {
        "volumeMm3": round(volume, 3),
        "possible": bool(_getter(itf, "IsPossibleInterference")),
        "fastener": bool(_getter(itf, "IsFastener")),
        "ignored": bool(_getter(itf, "Ignore")),
        "components": _component_names(itf),
    }


# ------------------------------------------------------------ op

def gate_interference(args):
    doc = _target_doc(args)

    # 文档类型：只有装配体才有干涉检查。零件给了也白给，必须明确拒绝。
    try:
        doc_type = int(doc.GetType())
    except Exception:  # noqa: BLE001
        doc_type = -1
    # swDocASSEMBLY = 2 / swDocPART = 1 / swDocDRAWING = 3
    if doc_type != 2:
        raise sw_com.SwError(
            "NOT_ASSEMBLY：干涉检查只对装配体有效，当前文档类型是 %s。"
            "零件请改用 sw_gate_geometry。" % doc_type
        )

    mgr = _getter(doc, "InterferenceDetectionManager")
    if mgr is None:
        raise sw_com.SwError("NO_INTERFERENCE_MGR：拿不到干涉检查管理器，SW 版本或文档状态异常")

    notes = []

    # 开关：设不进去只记 note，不中断。默认值是否合适要实机确认（见待验证清单第 3 条）
    if not _setter(mgr, "TreatCoincidenceAsInterference", bool(args.get("coincidence", False))):
        notes.append("未能设置【重合是否算干涉】，用的是 SW 当前默认值")
    if not _setter(mgr, "IgnoreHiddenBodies", bool(args.get("ignoreHidden", True))):
        notes.append("未能设置【忽略隐藏零件】")

    total = 0
    items = []
    try:
        total, items = _read_items(mgr, args.get("limit") or 10)
    finally:
        # 不清场，下一次检查会拿旧结果，而且 SW 不报错
        try:
            _getter(mgr, "Done")
        except Exception as exc:  # noqa: BLE001
            log("Done() 失败: %s" % exc)

    min_volume = float(args.get("minVolumeMm3") or 0.0)
    possible = sum(1 for x in items if x["possible"])
    ignored = sum(1 for x in items if x["ignored"])
    below = sum(1 for x in items if x["volumeMm3"] < min_volume)

    counted = [
        x for x in items
        if not x["possible"] and not x["ignored"] and x["volumeMm3"] >= min_volume
    ]
    counted.sort(key=lambda x: x["volumeMm3"], reverse=True)

    limit = int(args.get("limit") or 10)
    shown = counted[:limit]

    return {
        "verdict": "pass" if not counted else "fail",
        "assembly": str(_getter(doc, "GetTitle") or ""),
        "total": total,
        "counted": len(counted),
        "possible": possible,
        "ignored": ignored,
        "belowMin": below,
        "truncated": len(counted) > limit,
        "maxVolumeMm3": counted[0]["volumeMm3"] if counted else 0.0,
        "items": shown,
        "notes": "；".join(notes) if notes else "",
    }


OPS = {
    "gate_interference": gate_interference,
}
```

---

## 四、落地时要做的事

搬进仓库不是直接复制，还要动四处：

1. 建 `packages\gate\`，从 `packages\mesh\` 整份复制骨架：
   `package.json`、`cordis.patch.yml`、`index.js`、`lib\link.js`、`lib\registry.js`、`lib\tools\common.js`
2. 改包名：`package.json` 的 `name` → `dsh-sw-forge-gate`，`cordis.patch.yml` 的 id → `sw-forge-gate`
3. 把上面的 JS 放 `lib\tools\gate.js`，Python 放 `py\ops_gate.py`，`index.js` 里 `makeGateTools` 替换 `makeSurfaceTools`
4. 根 `package.json` 的 `workspaces` 加一项 `"packages/gate"`

搬完跑 `node scripts/check-syntax.mjs`，工具数应该从 23 变 24。

---

## 五、写的时候就存疑的地方（实机要逐条钉死）

| # | 存疑点 | 影响 |
|---|---|---|
| 1 | `doc.InterferenceDetectionManager` 到底认属性还是 `get_` 方法 | 已双路兜底，但哪条路真通要记下来 |
| 2 | `GetInterferences()` 是返回整个数组，还是要传索引 | 现在按"先取整个数组，失败再逐条"写的，逐条那条路是猜的 |
| 3 | `TreatCoincidenceAsInterference` 默认值 | 默认 true 的话，不设就会满屏报干涉 |
| 4 | `IInterference.Volume` 单位是 mm³ 还是 m³ | 判阈值全靠它，错了整份报告失真 |
| 5 | `IsPossibleInterference` 在什么情况下为 true | 现在直接排除，如果它太激进会漏报真干涉 |
| 6 | 大装配耗时 | 拿 `assets\samples\advdrawings\98food processor.sldasm`（58 文件 / 10 装配）实测 |
| 7 | `Done()` 不调的实际后果 | 确认一下是不是真的会串结果 |

第 4 条最要紧：**体积单位错了，所有判定都是假的**，而且不会报错。第一次实机必须先打印一个已知零件的干涉体积，和 UI 上看到的对一下。

---

## 六、这条链路跑通之后再加的事

- `ExportResults()` 顺手导一份干涉报告（管理器上有这个方法，能省一次自己拼报表）
- `GetInterferenceComponents()` 单独取零件集，用来在报告里给"是哪个子装配里的"
- 阈值从"体积"升级成"体积 + 相对体积占比"，避免小零件误判
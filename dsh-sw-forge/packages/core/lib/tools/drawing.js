/**
 * sw_dwg_view：出工程图（补齐清单 #10，P0）。
 *
 * 一条硬坎、两个坑：
 *   1. `CreateDrawViewFromModelView3` **只认本地化视图名**。中文版 SW 上
 *      `*前视`/`*上视`/`*右视`/`*等轴测` 全部成功（每个 0.2 s），
 *      英文 `*Front`/`*Top`/`*Right`/`*Isometric` 一律返回 None 且耗时 0.00 s。
 *      Python 侧按"本地化名在前、英文名兜底"做候选链，每次尝试都记在 attempts 里。
 *   2. 模板自带图纸比例 2:1，新视图又默认"使用图纸比例"，直接写 ScaleDecimal 会被覆盖。
 *      必须先 `UseSheetScale=false` 再写，且要重新遍历拿真实视图对象。
 *
 * 模型必须先落盘：CreateDrawViewFromModelView3 吃的是文件路径。
 */

import { defineTool } from '../registry.js'
import { textOnly, failure } from './common.js'

export function makeDrawingTool({ call }) {
  return defineTool({
    name: 'sw_dwg_view',
    description:
      '出工程图：把已存盘的零件/装配投影成标准视图（前/上/右/等轴测等），放进一张 A4/A3 新图纸。'
      + '模型没存盘会报 MODEL_NOT_SAVED，先 save 再出图。'
      + '出完是脏文档：要留就传 save 给路径，不要就 close({"doc":"...","save":false})。'
      + '视图名只认中文 `*前视` 这类本地化名，英文名静默失败——这条已在 py 侧做成候选链。',
    parameters: {
      type: 'object',
      properties: {
        model: {
          type: 'string',
          description: '模型文件全路径（.sldprt/.sldasm）；留空则取目标文档自己的磁盘路径',
        },
        views: {
          type: 'array',
          items: {
            type: 'string',
            enum: ['front', 'back', 'left', 'right', 'top', 'bottom', 'iso', 'dimetric', 'trimetric', 'current'],
          },
          description: '要哪些视图，默认 ["front","top","right","iso"]',
        },
        paper: {
          type: 'string',
          description: '图纸幅面：a4（默认）/a4p/a3/a2/a1/a0，或 .drwdot 模板全路径',
        },
        scale: {
          type: 'number',
          description: '视图比例，默认 1（1:1）。模板默认 2:1，件大时会顶到图框边',
        },
        layout: {
          type: 'object',
          description: '覆盖落位，{"front":[x_mm,y_mm], ...}；不给就用内置 A4/A3 布局',
        },
        save: { type: 'string', description: '图纸另存路径（.SLDDRW），不给就只留在内存里' },
        doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
      },
      required: [],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 120_000,
    async execute(args, exec) {
      try {
        const d = await call('drawing', args, exec)
        const lines = []
        lines.push(`工程图 ${d.drawing}（${d.template}，${d.paperMm?.[0]}×${d.paperMm?.[1]} mm）`)
        for (const v of d.views || []) {
          const s = v.scale ?? '?'
          lines.push(`  ${v.kind}：${v.view}（${v.usedName}，比例 ${s}:1，落位 ${v.xMm},${v.yMm} mm，${v.ms} ms）`)
        }
        lines.push(`模型 ${d.model}`)
        if (d.saved) lines.push(`已存 ${d.saved}`)
        else lines.push('未存盘：要保留请再调 save，或 close({"doc":"' + d.drawing + '","save":false}) 丢掉')
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  })
}

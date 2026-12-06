/**
 * sw_forge_status —— 其它所有 forge 工具的前置检查。
 *
 * 先问它，再动手。它回答三件事：Python 桥活没活、SolidWorks 连没连上、
 * 当前文档是谁。这三件事任一不成立，后面调任何建模工具都是白跑。
 */

import { defineTool } from '../registry.js'
import { textOnly, failure } from './common.js'

export function makeStatusTool({ call }) {
  return defineTool({
    name: 'sw_forge_status',
    description:
      '检查 sw-forge 链路：Python 桥是否存活、SolidWorks 是否在运行、当前打开的是哪个文档。' +
      '任何建模任务开始前先调这个；它报未连接时不要继续调其它 sw_forge_* 工具。',
    parameters: {
      type: 'object',
      properties: {},
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 30_000,
    async execute(_args, exec) {
      try {
        const d = await call('status', {}, exec)
        const lines = [
          `桥: ${d.bridge ?? 'ok'}（Python ${d.python ?? '?'}）`,
          `SolidWorks: ${d.sw ?? '未知'}`,
        ]
        if (d.document) {
          const doc = d.document
          if (typeof doc === 'string') lines.push(`当前文档: ${doc}`)
          else lines.push(`当前文档: ${doc.title ?? '?'}（${doc.type ?? '?'}）${doc.path ? ` ${doc.path}` : ''}`)
        }
        if (d.notes) lines.push(`备注: ${d.notes}`)
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  })
}
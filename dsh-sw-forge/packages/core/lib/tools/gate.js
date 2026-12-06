/**
 * sw_gate_census —— 文档预算守卫的现状面板（只读）。
 *
 * 守卫负责拦（new / open 派发前无条件检查），人需要一个能看清现状的东西：
 * 当前打开多少文档、几个未保存空壳、几个有实体没落盘、按类型怎么分布、
 * 最近一次 op 跑了多久。看 agent 是在空转还是在正常批量生产，比看错误码直观。
 *
 * 不出判定、不阻断、不改任何状态。
 */

import { defineTool } from '../registry.js'
import { textOnly, failure } from './common.js'

export function makeGateTools({ call }) {
  return [
    defineTool({
      name: 'sw_gate_census',
      description:
        '只读清点当前 SolidWorks 里打开的全部文档：总数、未保存空壳（标题加创建序号）、' +
        '有实体但未保存的文档、按类型分布、最近一次 op 的耗时。' +
        '判断 agent 是在空转还是在正常批量生产时看它；不阻断任何操作。',
      parameters: {
        type: 'object',
        properties: {},
        additionalProperties: false,
      },
      output: textOnly,
      timeoutMs: 30_000,
      async execute(_args, exec) {
        try {
          const d = await call('census', {}, exec)
          const typeParts = Object.entries(d.byType ?? {})
            .map(([name, n]) => `${name} ${n}`)
            .join(' / ')
          const lines = [
            `文档总数: ${d.total}` + (typeParts ? `（${typeParts}）` : ''),
            `未保存空壳: ${d.blanks}` +
              (d.blankDocs?.length
                ? ' → ' + d.blankDocs.map((b) => b.title).join('、')
                : ''),
            `有实体未保存: ${d.unsaved}` +
              (d.unsavedDocs?.length
                ? ' → ' + d.unsavedDocs.map((b) => b.title).join('、')
                : ''),
          ]
          if (d.lastOp?.op) {
            lines.push(`最近一次 op: ${d.lastOp.op}（${d.lastOp.durationMs} ms）`)
          }
          return { text: lines.join('\n') }
        } catch (error) {
          return failure(error)
        }
      },
    }),
  ]
}

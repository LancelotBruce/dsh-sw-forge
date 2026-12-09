/**
 * 装配、干涉、BOM、参数扫描 —— 核心包补齐的四格。
 *
 * 与 dsh-solidworks 的差别：那边 sw_assemble 带 mate（配合），这边只做
 * 插入/固定/浮动；精确摆位要靠配合，配合排在下一批（见 assets/plans）。
 */

import { defineTool } from '../registry.js'
import { textOnly, failure } from './common.js'

function round(n, digits = 2) {
  const v = Number(n)
  if (!Number.isFinite(v)) return n
  return Number(v.toFixed(digits))
}

export function makeAssemblyTools({ call }) {
  const assembly = defineTool({
    name: 'sw_forge_assembly',
    description: '列装配体组件，或插入已有零件与子装配。',
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties: {
        action: { type: 'string', enum: ['list', 'insert', 'fix', 'float'], description: '要做什么，默认 list' },
        path: { type: 'string', description: 'insert 时必填：零件/子装配的绝对路径' },
        x: { type: 'number', description: 'insert 的期望 X（mm）' },
        y: { type: 'number', description: 'insert 的期望 Y（mm）' },
        z: { type: 'number', description: 'insert 的期望 Z（mm）' },
        config: { type: 'string', description: 'insert 时使用的配置名，留空用默认' },
        components: {
          type: 'array',
          items: { type: 'string' },
          description: 'fix/float 的目标组件名（Name2 全名或零件名前缀），空=全部',
        },
        top: { type: 'boolean', description: '只看顶层组件，默认 true' },
        doc: { type: 'string', description: '目标装配文档；留空用当前活动文档' },
      },
    },
    output: textOnly,
    timeoutMs: 180_000,
    async execute(args, exec) {
      try {
        const d = await call('assembly', args, exec)
        if (d.action === 'list') {
          const lines = [`装配体 ${d.assembly}: ${d.count} 个组件（固定 ${d.fixed}，压缩 ${d.suppressed}）`]
          for (const c of d.components ?? []) {
            const flags = [
              c.fixed ? '固定' : '浮动',
              c.suppressed ? '压缩' : '',
              c.path ? '' : '未落盘',
              c.note ? c.note : '',
            ].filter(Boolean)
            lines.push(`  - ${c.name}（${c.config || '?'}）${flags.join('/')}${c.path ? ` ${c.path}` : ''}`)
          }
          if (!d.count) lines.push('  空装配：先用 action=insert 插零件')
          return { text: lines.join('\n') }
        }
        if (d.action === 'insert') {
          const at = d.component?.atMm
          const want = d.component?.requestedMm ?? []
          const lines = [
            `已插入 ${d.component?.name}（${d.component?.config || '?'}）`,
            `文件 ${d.component?.path || '(未落盘)'}`,
            at ? `实际位置 ${at.map((v) => round(v)).join(', ')} mm` : d.component?.positionNote || '位置读不到',
            `（请求位置 ${want.map((v) => round(v)).join(', ')} mm，SW 会自动对齐，以实际位置为准）`,
            `现在共 ${d.count} 个组件`,
          ]
          return { text: lines.join('\n') }
        }
        const skipped = (d.skipped ?? []).map((s) => `${s.name}(${s.why})`)
        return {
          text: `${d.action === 'fix' ? '固定' : '浮动'}了 ${d.changed?.length ?? 0} 个组件：${(d.changed ?? []).join(', ') || '无'}` +
            (skipped.length ? `\n跳过：${skipped.join(', ')}` : ''),
        }
      } catch (error) {
        return failure(error)
      }
    },
  })

  const interference = defineTool({
    name: 'sw_forge_interference_detection',
    description: '检查装配体干涉并给出重叠体积。',
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties: {
        coincident: { type: 'boolean', description: '把面贴合也算干涉（默认 false，贴合不算）' },
        limit: { type: 'integer', description: '最多返回多少对，默认 200' },
        doc: { type: 'string', description: '目标装配文档；留空用当前活动文档' },
      },
    },
    output: textOnly,
    timeoutMs: 180_000,
    async execute(args, exec) {
      try {
        const d = await call('interference', args, exec)
        const lines = [`${d.assembly}：${d.verdict}（${d.seconds} s）`]
        if (d.count) {
          lines.push(`重叠总体积 ${round(d.totalVolumeMm3, 3)} mm³`)
          for (const pair of d.pairs ?? []) {
            const who = (pair.components ?? []).join(' × ') || '(组件名取不到)'
            lines.push(`  - ${who}：${round(pair.volumeMm3, 3)} mm³`)
          }
        }
        if ((d.optionsIgnored ?? []).length) lines.push(`（本版不支持的选项：${d.optionsIgnored.join(', ')}）`)
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  })

  const bom = defineTool({
    name: 'sw_forge_bill_of_materials',
    description: '统计装配体物料明细。',
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties: {
        group_by: { type: 'string', enum: ['file', 'config'], description: 'file=按文件聚合，config=文件+配置分别算，默认 file' },
        top: { type: 'boolean', description: '只看顶层组件，默认 true' },
        doc: { type: 'string', description: '目标装配文档；留空用当前活动文档' },
      },
    },
    output: textOnly,
    timeoutMs: 120_000,
    async execute(args, exec) {
      try {
        const d = await call('bom', args, exec)
        const lines = [`${d.assembly}：${d.itemCount} 项 / ${d.instanceCount} 件`]
        for (const item of d.items ?? []) {
          lines.push(`  ${item.qty} × ${item.file}（${item.config || '?'}）${item.fixed ? ` 固定 ${item.fixed}` : ''}`)
        }
        if (!d.itemCount) lines.push('  空装配，没有可统计的组件')
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  })

  const study = defineTool({
    name: 'sw_forge_design_study',
    description: '批量试算尺寸变体，输出体积、质量和包围盒。',
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties: {
        variants: {
          type: 'array',
          description: '变体列表，最多 50 个',
          items: {
            type: 'object',
            additionalProperties: false,
            properties: {
              label: { type: 'string', description: '这个变体的名字，如 "t=10"' },
              dims: {
                type: 'object',
                additionalProperties: { type: 'number' },
                description: '尺寸全名 → mm 值',
              },
            },
            required: ['dims'],
          },
        },
        restore: { type: 'boolean', description: '结束后恢复原值，默认 true；只在明确要保留最后一次结果时才传 false' },
        doc: { type: 'string', description: '目标文档；留空用当前活动文档' },
      },
      required: ['variants'],
    },
    output: textOnly,
    timeoutMs: 600_000,
    async execute(args, exec) {
      try {
        const d = await call('study', args, exec)
        const lines = [`${d.document}：${d.count} 个变体，共 ${d.seconds} s`]
        for (const row of d.variants ?? []) {
          const dims = Object.entries(row.dims ?? {}).map(([k, v]) => `${k}=${v}`).join(' ')
          lines.push(
            `  ${row.label}: ${dims} → 体积 ${round(row.volumeMm3, 1)} mm³` +
              (row.bboxMm ? `，包围盒 ${row.bboxMm.map((v) => round(v)).join('×')}` : '') +
              `，重建 ${row.rebuild ? 'OK' : '有错'}，${row.seconds} s`,
          )
        }
        if (d.restored) lines.push(`恢复后体积 ${round(d.restored.volumeMm3, 1)} mm³（应等于扫描前）`)
        else lines.push('未恢复：尺寸停在最后一个变体（restore=false）')
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  })

  return [assembly, interference, bom, study]
}

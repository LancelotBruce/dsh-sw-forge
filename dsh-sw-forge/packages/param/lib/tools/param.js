/**
 * 参数与配置的五个工具。
 *
 * 为什么单独成包：这套东西不造几何，改的是"已经存在的模型"。
 * 用它的典型场合是同一张图改尺寸出系列件、切配置对比方案、或者交付前自查。
 * 和建模、曲面、网格的接口簇完全不重叠，混在一起只会让模型选错工具。
 *
 * 单位：Node 侧一律是 mm，Python 侧转米再交给 SW（SystemValue 是米）。
 */

import { defineTool } from '../registry.js'
import { textOnly, failure, round } from './common.js'

export function makeParamTools({ call }) {
  const tools = []

  tools.push(defineTool({
    name: 'sw_param_list',
    description:
      '列出模型里能改的尺寸：名字、当前值（mm）、所属特征；顺带给出配置名和方程式清单。' +
      '改尺寸之前先调这个拿准确名字——尺寸名形如 D1@Sketch1、D2@Extrude1，猜不出来。',
    parameters: {
      type: 'object',
      properties: {
        limit: { type: 'integer', description: '最多列多少个尺寸，默认 200' },
        doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('param_list', args, exec)
        const lines = [
          `文档: ${d.doc ?? '?'}`,
          `配置: ${(d.configurations ?? []).join(', ') || '(无)'}　当前: ${d.activeConfiguration ?? '?'}`,
        ]
        if (d.equations?.length) {
          lines.push(`方程式 ${d.equations.length} 条:`)
          for (const eq of d.equations) lines.push(`  [${eq.index}] ${eq.text}`)
        }
        if (d.dimensions?.length) {
          lines.push(`尺寸 ${d.dimensions.length} 个:`)
          for (const dim of d.dimensions) {
            lines.push(`  ${dim.name} = ${round(dim.valueMm)} mm${dim.feature ? `　(${dim.feature})` : ''}`)
          }
        } else {
          lines.push('没读到尺寸。模型可能是空零件，或者尺寸都在草图里没显示。')
        }
        if (d.error) lines.push(`注意: ${d.error}`)
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_param_set',
    description:
      '按名字批量改尺寸，一次改多个。名字从 sw_param_list 里拿，值单位 mm。' +
      'scope 决定改哪个配置：current=当前配置（默认），all=所有配置，指定配置名也可以。' +
      '改完会自动重建，并回读实际值——写进去多少和读回来多少对不上会明确报出来。',
    parameters: {
      type: 'object',
      properties: {
        values: {
          type: 'array',
          description: '要改的尺寸列表',
          items: {
            type: 'object',
            properties: {
              name: { type: 'string', description: '尺寸名，例如 D1@Sketch1' },
              value: { type: 'number', description: '新值，mm' },
            },
            required: ['name', 'value'],
            additionalProperties: false,
          },
        },
        scope: { type: 'string', description: 'current / all / 具体配置名，默认 current' },
        doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
      },
      required: ['values'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 120_000,
    async execute(args, exec) {
      try {
        const d = await call('param_set', args, exec)
        const lines = [`改了 ${d.changed ?? 0} 个尺寸（范围 ${d.scope ?? 'current'}）:`]
        for (const item of d.results ?? []) {
          if (item.ok) {
            lines.push(`  ${item.name}: ${round(item.beforeMm)} → ${round(item.afterMm)} mm`)
          } else {
            lines.push(`  ${item.name}: 失败 ${item.error ?? ''}`)
          }
        }
        if (d.rebuildErrors !== undefined) {
          lines.push(d.rebuildErrors === 0 ? '重建无错误' : `重建错误 ${d.rebuildErrors} 处，检查刚才的值`)
        }
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_param_config',
    description:
      '配置管理：list 列出全部配置，activate 切到某个配置，add 新建一个配置。' +
      '切配置会改变模型的实际形状，切完要重新 sw_forge_inspect 核对。',
    parameters: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['list', 'activate', 'add'], description: '要做什么' },
        name: { type: 'string', description: 'activate / add 时的配置名' },
        comment: { type: 'string', description: 'add 时的备注' },
        doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
      },
      required: ['action'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('param_config', args, exec)
        if (d.action === 'list') {
          return {
            text: `配置 ${d.configurations.length} 个: ${d.configurations.join(', ')}\n当前: ${d.active ?? '?'}`,
          }
        }
        return { text: `${d.action === 'add' ? '已新建' : '已切换'}配置: ${d.active}` }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_param_equation',
    description:
      '方程式：list 看全部，add 追加一条，delete 按序号删。' +
      '方程式的值是全局变量，别的尺寸可以直接引用名字，改一处全模型联动。',
    parameters: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['list', 'add', 'delete'], description: '要做什么' },
        equation: { type: 'string', description: 'add 时的方程，形如 "厚度 = 8" 或 "D2@Sketch1 = 厚度*2"' },
        index: { type: 'integer', description: 'delete 时的序号，从 0 开始' },
        doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
      },
      required: ['action'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('param_equation', args, exec)
        if (d.action === 'list') {
          if (!d.equations.length) return { text: '这个模型里没有方程式。' }
          return { text: d.equations.map((e) => `[${e.index}] ${e.text}`).join('\n') }
        }
        return { text: d.message ?? '完成' }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_param_check',
    description:
      '设计自查：重建一遍，报出重建错误数、欠定义草图清单、特征统计。' +
      '交付前跑一次——欠定义的草图意味着模型会因为一次误拖动就变形。',
    parameters: {
      type: 'object',
      properties: {
        doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 120_000,
    async execute(args, exec) {
      try {
        const d = await call('param_check', args, exec)
        const lines = [
          `特征 ${d.featureCount ?? 0} 个，重建${d.rebuildErrors ? `错误 ${d.rebuildErrors} 处` : '无错误'}`,
        ]
        if (d.underDefined?.length) {
          lines.push(`欠定义草图 ${d.underDefined.length} 个: ${d.underDefined.join(', ')}`)
        } else {
          lines.push('没有欠定义的草图。')
        }
        if (d.notes) lines.push(d.notes)
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  return tools
}
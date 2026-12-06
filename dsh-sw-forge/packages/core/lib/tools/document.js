/**
 * 文档三件套：新建、打开、保存。
 *
 * 三个社区主力插件都有这三样，而且都踩过同样的坑：
 *   - 打开默认只读，改东西要显式说
 *   - 保存默认不覆盖源文件，要覆盖得自己开口
 *   - 新建出来的文档没有名字，不给路径就存不了
 * 这里把这三条写进默认值里，不留给模型去猜。
 */

import { defineTool } from '../registry.js'
import { textOnly, failure } from './common.js'

const DOC = {
  type: 'string',
  description: '目标文档的标题或路径。省略时用当前活动文档。',
}

export function makeDocumentTools({ call }) {
  return [
    defineTool({
      name: 'sw_forge_new',
      description:
        '用 SolidWorks 默认模板新建一个空文档（不保存、不覆盖任何文件）。' +
        '新建出来的零件没有名字，要落盘得接着调 sw_forge_save 并给 path。',
      parameters: {
        type: 'object',
        properties: {
          type: {
            type: 'string',
            enum: ['part', 'assembly', 'drawing'],
            description: '文档类型，默认 part。0.1.0 只有 part 能继续建模。',
          },
          template: {
            type: 'string',
            description: '模板全路径（.prtdot / .asmdot / .drwdot）。省略时用 SW 里设置的默认模板。',
          },
          launch: {
            type: 'boolean',
            description: 'SolidWorks 没开着时是否由本工具启动它。默认 false——先自己开好再调。',
          },
          force: {
            type: 'boolean',
            description: '跳过文档预算守卫，强制新建。默认 false——循环里反复 new 会被守卫拒绝。',
          },
        },
        additionalProperties: false,
      },
      output: textOnly,
      timeoutMs: 150_000,
      async execute(args, exec) {
        try {
          const d = await call('new', { ...args, force: args.force ?? false }, exec)
          return { text: `已新建${d.type}：${d.title}${d.untitled ? '（未命名，还没落盘）' : ''}` }
        } catch (error) {
          return guardFailure(error)
        }
      },
    }),

    defineTool({
      name: 'sw_forge_open',
      description:
        '打开一个已存在的 SolidWorks 文件。默认只读打开——要改模型请传 readOnly=false。' +
        '已经打开的同一个文件不会重复打开。',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: '文件绝对路径，支持 .sldprt / .sldasm / .slddrw。' },
          readOnly: {
            type: 'boolean',
            description: '只读打开，默认 true。要建模改尺寸必须传 false。',
          },
          launch: {
            type: 'boolean',
            description: 'SolidWorks 没开着时是否启动它。默认 false。',
          },
          lightweight: {
            type: 'boolean',
            description:
              '装配体以轻化形式载入子件，不占独立文档窗口。默认 false——需要改子件尺寸时先还原轻化文档。',
          },
          force: {
            type: 'boolean',
            description: '跳过文档预算守卫（总数上限）。默认 false。',
          },
        },
        required: ['path'],
        additionalProperties: false,
      },
      output: textOnly,
      timeoutMs: 150_000,
      async execute(args, exec) {
        try {
          const d = await call('open', { ...args, force: args.force ?? false }, exec)
          return {
            text: `已打开${d.type}：${d.title}${d.readOnly ? '（只读）' : '（可编辑）'}${d.lightweight ? '（轻化）' : ''}\n${d.path}`,
          }
        } catch (error) {
          return guardFailure(error)
        }
      },
    }),

    defineTool({
      name: 'sw_forge_save',
      description:
        '保存文档。不给 path = 原地保存（文件必须已经命名过）；给 path = 另存为新文件。' +
        '另存不会动源文件。',
      parameters: {
        type: 'object',
        properties: {
          path: {
            type: 'string',
            description: '另存的目标路径。省略则原地保存。目录不存在会自动建。',
          },
          overwrite: {
            type: 'boolean',
            description: '另存目标已存在时是否覆盖，默认 false（拒绝覆盖，保护原文件）。',
          },
          doc: DOC,
        },
        additionalProperties: false,
      },
      output: textOnly,
      timeoutMs: 120_000,
      async execute(args, exec) {
        try {
          const d = await call('save', args, exec)
          return { text: `已保存：${d.path}（${fmtBytes(d.bytes)}）` }
        } catch (error) {
          return failure(error)
        }
      },
    }),
  ]
}

/**
 * 文档预算守卫的拒绝消息：错误码能直接看出是"空壳超限"还是"总数超限"。
 * 其余错误原样透传。
 */
function guardFailure(error) {
  const code = error?.code
  if (code === 'DOC_BUDGET_BLANK' || code === 'DOC_BUDGET_TOTAL') {
    return { text: `文档预算守卫：${error.message ?? String(error)}` }
  }
  return failure(error)
}

function fmtBytes(n) {
  const v = Number(n) || 0
  if (v < 1024) return `${v} B`
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`
  return `${(v / 1024 / 1024).toFixed(1)} MB`
}
/**
 * 看：质量属性、包围盒、特征树、截图。
 *
 * 三验里的两验在这里落地——体积面积算不算得对（inspect），形状是不是你要的（view）。
 * 少任何一个都可能出现「体积一样但形状不一样」的假成功。
 */

import { readFile } from 'node:fs/promises'
import { basename } from 'node:path'
import { defineTool } from '../registry.js'
import { textOnly, withImage, failure, verifyBlock } from './common.js'

export function makeInspectTool({ call }) {
  return defineTool({
    name: 'sw_forge_inspect',
    description:
      '读当前零件的物理信息：体积、表面积、质量、重心、包围盒，以及特征树。' +
      '建模后必调——体积和你要的对不上，就是画错了，别接着往下做。',
    parameters: {
      type: 'object',
      properties: {
        features: { type: 'boolean', description: '是否列特征树，默认 true。' },
        doc: { type: 'string', description: '目标文档。省略时用当前活动文档。' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('inspect', args, exec)
        const lines = [`${d.type}：${d.doc}`]
        if (d.path) lines.push(`路径 ${d.path}`)
        const tail = verifyBlock(d)
        if (tail) lines.push(tail)
        if (d.geometryError) lines.push(`几何读取失败：${d.geometryError}`)
        if (Array.isArray(d.features) && d.features.length) {
          lines.push(`特征（${d.features.length}）：${d.features.map((f) => f.name ?? f).join(', ')}`)
        }
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  })
}

export function makeDeliverTools({ call, ctx }) {
  return [
    defineTool({
      name: 'sw_forge_export',
      description:
        '导出当前文档：.stl / .step / .pdf / .dwg 等，看扩展名。只写目标文件，源文件不动。' +
        '目标已存在时默认拒绝覆盖。',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: '目标文件全路径。扩展名决定格式。' },
          overwrite: { type: 'boolean', description: '目标已存在时是否覆盖，默认 false。' },
          doc: { type: 'string', description: '目标文档。省略时用当前活动文档。' },
        },
        required: ['path'],
        additionalProperties: false,
      },
      output: textOnly,
      timeoutMs: 300_000,
      async execute(args, exec) {
        try {
          const d = await call('export', args, exec)
          return { text: `已导出 ${d.format.toUpperCase()}：${d.path}（${fmtBytes(d.bytes)}）` }
        } catch (error) {
          return failure(error)
        }
      },
    }),

    defineTool({
      name: 'sw_forge_view',
      description:
        '把当前模型截一张图。用 SaveBMP，不需要 SolidWorks 窗口可见，也不会把别的窗口截进来。' +
        '建模之后想确认形状对不对就靠它——体积对得上不代表形状对。',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: '图片保存路径（.bmp / .png）。省略时落到临时目录。' },
          width: { type: 'number', description: '像素宽，默认 1400。' },
          height: { type: 'number', description: '像素高，默认 900。' },
          doc: { type: 'string', description: '目标文档。省略时用当前活动文档。' },
        },
        additionalProperties: false,
      },
      output: withImage,
      timeoutMs: 120_000,
      async execute(args, exec) {
        try {
          const target = args.path || defaultShotPath()
          const d = await call('view', { ...args, path: target }, exec)
          const text = `截图：${d.path}（${d.width}×${d.height}，${fmtBytes(d.bytes)}）`

          // 有 attachments 服务就把图直接送给模型看；没有就只给路径，不编造图片。
          if (!ctx.attachments?.saveImage) return { text }

          try {
            const bytes = await readFile(d.path)
            const mediaType = d.path.toLowerCase().endsWith('.bmp') ? 'image/bmp' : 'image/png'
            const ref = await ctx.attachments.saveImage({
              data: bytes,
              mediaType,
              name: basename(d.path),
            })
            return {
              text,
              images: [
                {
                  attachmentId: String(ref.attachmentId),
                  mediaType: ref.mediaType,
                  bytes: Number(ref.bytes) || bytes.length,
                  width: Number(ref.width) || d.width,
                  height: Number(ref.height) || d.height,
                  name: ref.name ?? basename(d.path),
                },
              ],
            }
          } catch (error) {
            return { text: `${text}\n（图已落盘，但没能送进对话：${error.message}）` }
          }
        } catch (error) {
          return failure(error)
        }
      },
    }),
  ]
}

function defaultShotPath() {
  const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)
  return `D:\\DSH-MODELING\\shots\\view-${stamp}.bmp`
}

function fmtBytes(n) {
  const v = Number(n) || 0
  if (v < 1024) return `${v} B`
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`
  return `${(v / 1024 / 1024).toFixed(1)} MB`
}
/**
 * 网格与逆向的四个工具。
 *
 * 这块的核心事实（写在 description 里，因为模型必须先知道才不会乱试）：
 *   STL 导入 SW 之后是 **MeshBody**（swMeshBody=6），是 SW 认可的一等 Body 类型，
 *   不是"认不出来的垃圾"。但它**没有 Face/Edge 拓扑**——GetFaces()/GetEdges() 返回空。
 *   所以面/边选择、圆角、打孔、抽壳这些对它全都无效，导出 STEP 也不行。
 *
 *   能做的事只有两件：
 *     1. 量它（面数、包围盒），用来当逆向的比对基准
 *     2. 用 SurfaceFromMesh 把网格拟合成真曲面，再拿曲面去走曲面包的老路
 */

import { defineTool } from '../registry.js'
import { textOnly, failure, round } from './common.js'

function fmtBox(box) {
  if (!box) return ''
  return `X ${round(box[0])}~${round(box[3])} / Y ${round(box[1])}~${round(box[4])} / Z ${round(box[2])}~${round(box[5])}`
}

export function makeMeshTools({ call }) {
  const tools = []

  tools.push(defineTool({
    name: 'sw_mesh_import',
    description:
      '把 STL 文件导入成 SolidWorks 零件。modelType 决定导入身份：solid=可当实体的网格体（推荐），' +
      'surface=曲面体，graphics=纯显示用图形体（不可计算，一般不选）。' +
      '导入后是网格体，没有面边拓扑，别指望能对它加圆角。',
    parameters: {
      type: 'object',
      properties: {
        path: { type: 'string', description: 'STL 文件绝对路径' },
        modelType: {
          type: 'string',
          enum: ['solid', 'surface', 'graphics'],
          description: '导入为哪种体，默认 solid',
        },
        unit: {
          type: 'string',
          enum: ['mm', 'cm', 'm', 'inch'],
          description: 'STL 里数字的单位，默认 mm。单位选错会导致模型放大或缩小 1000 倍',
        },
      },
      required: ['path'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 180_000,
    async execute(args, exec) {
      try {
        const d = await call('mesh_import', args, exec)
        const lines = [
          `已导入: ${d.path}`,
          `文档: ${d.title ?? '?'}`,
          `网格体: ${d.meshBodies ?? 0} 个，三角面合计 ${d.facets ?? 0}`,
        ]
        if (d.box) lines.push(`包围盒: ${fmtBox(d.box)}`)
        if (d.note) lines.push(d.note)
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_mesh_info',
    description:
      '统计当前零件里的网格体：有几个、三角面总数、各自包围盒。' +
      '逆向时先用它量出 STL 的尺寸，再拿实体模型去对——这是唯一能用来验收的基准。',
    parameters: {
      type: 'object',
      properties: {
        doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('mesh_info', args, exec)
        if (!d.meshes?.length) return { text: '这个零件里没有网格体（可能还没导入 STL，或者已拟合成曲面）。' }
        const lines = [`网格体 ${d.meshes.length} 个:`]
        for (const m of d.meshes) {
          lines.push(`  ${m.name || '(匿名)'}: ${m.facets} 面${m.box ? `　包围盒 ${fmtBox(m.box)}` : ''}`)
        }
        if (d.solidBodies !== undefined) lines.push(`同零件里的实体: ${d.solidBodies} 个`)
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_mesh_to_surface',
    description:
      '把网格体拟合成真正的曲面（SurfaceFromMesh）。这是逆向唯一能走通的路：' +
      '网格 → 曲面 → 缝合 → 加厚 → 得到有拓扑的实体。' +
      '曲面类型选 plane/cylinder/cone/sphere/torus/bsurf；自动（auto）会让 SW 逐块判断。' +
      '拟合容差越小越贴合、面数越多，0.1~0.5 mm 一般够用。',
    parameters: {
      type: 'object',
      properties: {
        mesh: { type: 'string', description: '网格体名；留空表示零件里全部网格体' },
        surfaceType: {
          type: 'string',
          enum: ['auto', 'plane', 'cylinder', 'cone', 'sphere', 'torus', 'bsurf'],
          description: '期望的曲面类型，默认 auto',
        },
        tolerance: { type: 'number', description: '拟合容差 mm，默认 0.2' },
        extend: { type: 'number', description: '曲面外延尺寸 mm，默认 0' },
        doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 300_000,
    async execute(args, exec) {
      try {
        const d = await call('mesh_to_surface', args, exec)
        const lines = [
          `拟合完成: 处理 ${d.processed ?? 0} 个网格体`,
          `生成曲面体: ${d.surfaceBodies ?? 0} 个`,
        ]
        if (d.errorCode !== undefined && d.errorCode !== 0) lines.push(`SW 返回错误码: ${d.errorCode}`)
        if (d.note) lines.push(d.note)
        lines.push('下一步用 sw_surf_stitch 缝起来，再 sw_surf_thicken 加厚成实体。')
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_mesh_compare',
    description:
      '逆向验收：把同一零件里的网格体包围盒和实体包围盒摆在一起比，给出三个方向的偏差。' +
      '适合"导入了 STL、又照着建了一个实体"的场景。差得多就是建歪了，别急着往下做。',
    parameters: {
      type: 'object',
      properties: {
        tolerance: { type: 'number', description: '允许偏差 mm，默认 0.5' },
        doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('mesh_compare', args, exec)
        const lines = []
        if (d.meshBox) lines.push(`网格包围盒: ${fmtBox(d.meshBox)}`)
        if (d.solidBox) lines.push(`实体包围盒: ${fmtBox(d.solidBox)}`)
        if (d.delta) {
          lines.push(`尺寸差: ΔX ${round(d.delta[0])} / ΔY ${round(d.delta[1])} / ΔZ ${round(d.delta[2])} mm`)
        }
        lines.push(d.withinTolerance ? '偏差在容差内。' : `偏差超过容差 ${d.tolerance} mm，模型尺寸对不上。`)
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  return tools
}
/**
 * 曲面的六个工具。
 *
 * 共同前提（都写进 description，模型不用猜）：
 *   1. SolidWorks 已经开着，并且活动文档是一个零件。
 *   2. 草图已经存在，名字要精确（Sketch1、Sketch2……）。
 *   3. 只传名字，不传坐标——这些特征都是"先选中再调用"，
 *      按名字选比按射线找面稳得多，因为草图有确定名字，面没有。
 *
 * 角度单位一律 mm / 度；但传给 SW 的角度参数在 Python 侧转成弧度，
 * 模型只需要给度数（圆周阵列 Spacing 那个"其实是弧度"的坑在这里已经包住了）。
 */

import { defineTool } from '../registry.js'
import { textOnly, failure, round } from './common.js'

function describe(d) {
  const lines = []
  if (d.feature) lines.push(`特征: ${d.feature}`)
  if (d.bodyType) lines.push(`实体类型: ${d.bodyType}`)
  if (d.bodies !== undefined) lines.push(`曲面体: ${d.bodies} 个`)
  if (d.volumeMm3 !== undefined) lines.push(`体积: ${round(d.volumeMm3)} mm³`)
  if (d.areaMm2 !== undefined) lines.push(`面积: ${round(d.areaMm2)} mm²`)
  if (d.faces !== undefined) lines.push(`面数: ${d.faces}`)
  if (d.note) lines.push(d.note)
  return lines.join('\n') || '完成'
}

const docProp = {
  doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
}

export function makeSurfaceTools({ call }) {
  const tools = []

  tools.push(defineTool({
    name: 'sw_surf_revolve',
    description:
      '旋转曲面：一条草图轮廓绕一根轴转出曲面。前提：草图画在零件里，且已经有一根轴或一条直边当回转轴。' +
      '给草图名和角度；轴可以用 axis 指定，不指定时 SW 会尝试用草图里的中心线。',
    parameters: {
      type: 'object',
      properties: {
        sketch: { type: 'string', description: '轮廓草图名，例如 Sketch2' },
        angle: { type: 'number', description: '旋转角度，度。默认 360' },
        axis: { type: 'string', description: '回转轴的名字（轴或直边）。留空则用草图中心线' },
        reverse: { type: 'boolean', description: '反向旋转' },
        revType: {
          type: 'string',
          enum: ['one', 'mid', 'two'],
          description: 'one=单向（默认），mid=两侧对称（角度按单边算），two=双向',
        },
        ...docProp,
      },
      required: ['sketch'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 120_000,
    async execute(args, exec) {
      try {
        return { text: describe(await call('surf_revolve', args, exec)) }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_surf_sweep',
    description:
      '扫描曲面：一条闭合或开放的轮廓草图沿一条路径草图扫出曲面。' +
      '只支持同一零件里已有的两张草图；路径不能和轮廓自相交。',
    parameters: {
      type: 'object',
      properties: {
        profile: { type: 'string', description: '轮廓草图名' },
        path: { type: 'string', description: '路径草图名' },
        twist: { type: 'number', description: '扭转角度，度。默认 0' },
        circularProfile: { type: 'boolean', description: '用圆形轮廓（不需要轮廓草图），默认 false' },
        diameter: { type: 'number', description: 'circularProfile=true 时的直径，mm' },
        ...docProp,
      },
      required: ['path'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 120_000,
    async execute(args, exec) {
      try {
        return { text: describe(await call('surf_sweep', args, exec)) }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_surf_loft',
    description:
      '放样曲面：多张轮廓草图依次放样成曲面，至少两张。' +
      '轮廓顺序按数组顺序，SW 按选择顺序匹配对应点；形状扭曲时通常是轮廓起点没对齐。',
    parameters: {
      type: 'object',
      properties: {
        profiles: {
          type: 'array',
          items: { type: 'string' },
          minItems: 2,
          description: '轮廓草图名，按放样顺序',
        },
        guides: {
          type: 'array',
          items: { type: 'string' },
          description: '引导线草图名，可选',
        },
        closed: { type: 'boolean', description: '首尾相接成闭环放样' },
        ...docProp,
      },
      required: ['profiles'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 180_000,
    async execute(args, exec) {
      try {
        return { text: describe(await call('surf_loft', args, exec)) }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_surf_fill',
    description:
      '填充曲面：把一块闭合边界（若干边或是一圈曲面边）补成一张面。' +
      '边界用 boundaries 给名字；不给时用当前选择集。分辨率越高面越细腻也越慢。',
    parameters: {
      type: 'object',
      properties: {
        boundaries: {
          type: 'array',
          items: { type: 'string' },
          description: '构成闭合边界的边或曲线名，可选',
        },
        resolution: { type: 'integer', description: '曲面分辨率，默认 32' },
        ...docProp,
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 180_000,
    async execute(args, exec) {
      try {
        return { text: describe(await call('surf_fill', args, exec)) }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_surf_stitch',
    description:
      '缝合曲面：把零件里的多张曲面缝成一张，formSolid=true 时尝试缝成实体。' +
      '不给 bodies 就缝当前零件里所有可见的曲面体。缝不上多半是间隙大于 tolerance。',
    parameters: {
      type: 'object',
      properties: {
        bodies: {
          type: 'array',
          items: { type: 'string' },
          description: '要缝的曲面体名，可选；留空表示全部曲面体',
        },
        formSolid: { type: 'boolean', description: '是否尝试形成实体，默认 true' },
        tolerance: { type: 'number', description: '缝合公差 mm，默认 0.01' },
        ...docProp,
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 180_000,
    async execute(args, exec) {
      try {
        return { text: describe(await call('surf_stitch', args, exec)) }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  tools.push(defineTool({
    name: 'sw_surf_thicken',
    description:
      '曲面加厚：把选中的曲面变成有厚度的实体。这是曲面走向实体的最后一步，' +
      '加厚后体积应该约等于 面积×厚度，可以用 sw_forge_inspect 复核。',
    parameters: {
      type: 'object',
      properties: {
        thickness: { type: 'number', description: '厚度 mm，必须为正' },
        direction: {
          type: 'string',
          enum: ['side1', 'side2', 'both'],
          description: 'side1=沿法向一侧（默认），side2=反向，both=两侧各一半',
        },
        bodies: {
          type: 'array',
          items: { type: 'string' },
          description: '要加厚的曲面体名；留空用当前选择集',
        },
        merge: { type: 'boolean', description: '与已有实体合并，默认 false' },
        ...docProp,
      },
      required: ['thickness'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 180_000,
    async execute(args, exec) {
      try {
        return { text: describe(await call('surf_thicken', args, exec)) }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  return tools
}
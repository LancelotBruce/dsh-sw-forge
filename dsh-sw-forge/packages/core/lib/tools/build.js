/**
 * 建模：草图 + 拉伸 / 切除 / 旋转 / 放样 / 扫掠，一次调用跑多步。
 *
 * 拉伸切除是地基，社区里三个主力插件都能做；但没有一个会把「体积对不对」
 * 当结果的一部分返回——所以「体积一样形状不同」这种假成功才会反复出现。
 * 这里每步建完都把体积、包围盒、新特征名一起带回，模型自己就能对上账。
 *
 * 旋转/放样/扫掠是 2026-12-10 补的：之前只有曲面包有这三种（只出曲面），
 * 实体版按 pan-318 的 FeatureRevolve2 / InsertProtrusionBlend2 /
 * InsertProtrusionSwept4 参数形状实现，旋转已用圆柱体积验收（误差 0.0000%）。
 *
 * 坐标约定：模型空间，mm，Y 向上。front 面是 z=0，top 面是 y=0，right 面是 x=0。
 * 也就是说「在 top 面上画的一切，长出来的高度是 Y 方向」。
 */

import { defineTool } from '../registry.js'
import { textOnly, failure, verifyBlock } from './common.js'

const POINT = {
  type: 'array',
  items: { type: 'number' },
  minItems: 3,
  maxItems: 3,
  description: '模型空间坐标 [x, y, z]，单位 mm。',
}

const ENTITY = {
  type: 'object',
  description:
    '草图图元。type 取 line / centerline / rectangle / circle / arc / polyline / point。',
  properties: {
    type: {
      type: 'string',
      enum: ['line', 'centerline', 'rectangle', 'circle', 'arc', 'polyline', 'point'],
      description:
        'line 用 from/to；centerline 用 from/to；rectangle 用 corner/opposite；' +
        'circle 用 center + diameter（或 radius）；arc 用 from/to/through；' +
        'polyline 用 points；point 用 point（异型孔的定位点靠它）。',
    },
    from: POINT,
    to: POINT,
    through: POINT,
    corner: POINT,
    opposite: POINT,
    center: POINT,
    point: POINT,
    points: { type: 'array', items: POINT, description: 'polyline 的折点，按顺序。' },
    closed: { type: 'boolean', description: 'polyline 是否自动闭合，默认 true。' },
    diameter: { type: 'number', description: '圆直径，mm。' },
    radius: { type: 'number', description: '圆半径，mm（与 diameter 二选一）。' },
  },
  required: ['type'],
  additionalProperties: false,
}

const STEP = {
  type: 'object',
  properties: {
    op: {
      type: 'string',
      enum: ['sketch', 'extrude', 'cut', 'revolve', 'loft', 'sweep'],
      description:
        'sketch 画草图并退出；extrude 拉伸成实体；cut 切除已有实体；' +
        'revolve 绕中心线转成实体（草图里必须有 centerline，闭合轮廓在轴的一侧）；' +
        'loft 多轮廓放样（轮廓要在不同平面上）；sweep 轮廓沿路径扫掠（路径要连续且从轮廓平面出发）。',
    },
    on: {
      type: 'string',
      description:
        'sketch 专用：画在哪个面。front / top / right，或某个平面特征的名字。默认 front。',
    },
    entities: {
      type: 'array',
      items: ENTITY,
      description: 'sketch 专用：草图图元列表，至少一个。',
    },
    sketch: {
      type: 'string',
      description:
        'extrude / cut / revolve 专用：用哪个草图，省略时用刚画的那张（推荐省略）。' +
        '非要写名字的话注意中文模板下草图叫「草图1」不是「Sketch1」——名字猜错会报 NO_ACTIVE_DOC。',
    },
    depth: { type: 'number', description: 'extrude / cut 的深度，mm。默认 10。' },
    end: {
      type: 'string',
      enum: ['blind', 'through_all', 'mid_plane', 'through_all_both'],
      description: '终止条件，默认 blind（给定深度）。through_all 会忽略 depth。',
    },
    reverse: { type: 'boolean', description: '反向拉伸/切除。' },
    merge: { type: 'boolean', description: '是否与已有实体合并，默认 true。切除时忽略。' },
    draft: { type: 'number', description: '拔模角，度。默认 0。' },
    angle: { type: 'number', description: 'revolve 专用：旋转角度，度，(0, 360]，默认 360。' },
    flip: { type: 'boolean', description: 'revolve 专用：反向起转。工具会自动正反各试一次。' },
    profiles: {
      type: 'array',
      items: { type: 'string' },
      description: 'loft 专用：参与放样的草图名，至少两个；省略时取最后两张草图。',
    },
    profile: { type: 'string', description: 'sweep 专用：轮廓草图名；省略时取最后一张草图。' },
    path: { type: 'string', description: 'sweep 专用：路径草图名；省略时取倒数第二张草图。' },
  },
  required: ['op'],
  additionalProperties: false,
}

export function makeBuildTool({ call }) {
  return defineTool({
    name: 'sw_forge_build',
    description: '按图元列表画草图，再拉伸、切除、旋转、放样或扫掠成实体。',
    parameters: {
      type: 'object',
      properties: {
        steps: { type: 'array', items: STEP, minItems: 1, description: '按顺序执行的步骤。' },
        atomic: {
          type: 'boolean',
          description: '失败时是否回滚本次已建特征。默认 true。设 false 可以保留失败前的半成品排查。',
        },
        doc: { type: 'string', description: '目标文档。省略时用当前活动文档。' },
      },
      required: ['steps'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 240_000,
    async execute(args, exec) {
      try {
        const d = await call('build', args, exec)
        if (!d.ok) {
          const rolled = d.rolled_back?.length ? `\n已回滚：${d.rolled_back.join(', ')}` : ''
          return { text: `建模失败：${d.error}${rolled}` }
        }
        const lines = [`${d.doc}：建了 ${d.created.length} 个特征（${d.duration_ms} ms）`]
        const created = d.created.map((c) => `${c.step}. ${c.name ?? c.type ?? '?'}`)
        lines.push(...created)
        const tail = verifyBlock(d)
        if (tail) lines.push(tail)
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  })
}
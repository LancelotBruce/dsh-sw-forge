/**
 * 特征工具的七个 op。
 *
 * 共同前提（都写进 description，模型不用猜）：
 *   1. SolidWorks 已经开着，并且活动文档是一个零件。
 *   2. 圆角 / 倒角 / 抽壳 / 阵列 / 孔 全依赖 "先选中再调用"：
 *      必须先用 sw_feat_pick 把面或边选上，再调对应特征。
 *   3. 孔目前在 front 平面（z=0）上建草图 + 切除，实体面草图留到 0.4.1。
 *
 * 单位一律 mm / 度；Python 侧把毫米换成米、角度换成弧度后再传 SW。
 */

import { defineTool } from '../registry.js'
import { textOnly, failure, round } from './common.js'

const docProp = {
  doc: { type: 'string', description: '目标文档名或路径，留空用当前活动文档' },
}

function fmtPt(p) {
  return `(${p.map((v) => Math.round(v * 100) / 100).join(', ')})`
}

export function makeFeatureTools({ call }) {
  const tools = []

  // ------------------------------------------------------------- pick
  tools.push(defineTool({
    name: 'sw_feat_pick',
    description:
      '选择层：选中一张面或一条边，作为后续圆角/倒角/抽壳/阵列/孔的对象。' +
      '选面：给 point_mm（模型空间 [x,y,z] mm，距面最近的点胜出）或 normal（法向量，点积 > 0.98 过滤）。' +
      '选边：给 origin_mm + direction_mm 射线，半径 radius_mm（默认 0.5 mm），TypeWanted=EDGE。' +
      '返回被选中的对象及其几何信息；选中状态在 SW 里保持，供 sw_feat_fillet / chamfer / shell / pattern / hole 复用。',
    parameters: {
      type: 'object',
      properties: {
        point_mm: {
          type: 'array',
          items: { type: 'number' },
          minItems: 3,
          maxItems: 3,
          description: '模型空间 [x,y,z] mm，选面时用（距面最近的点胜出）',
        },
        normal: {
          type: 'array',
          items: { type: 'number' },
          minItems: 3,
          maxItems: 3,
          description: '法向量，选面时用（与面法向点积 > 0.98 的面胜出）',
        },
        origin_mm: {
          type: 'array',
          items: { type: 'number' },
          minItems: 3,
          maxItems: 3,
          description: '射线起点，模型空间 [x,y,z] mm，选边时用',
        },
        direction_mm: {
          type: 'array',
          items: { type: 'number' },
          minItems: 3,
          maxItems: 3,
          description: '射线方向，选边时用',
        },
        radius_mm: { type: 'number', description: '选边射线半径，毫米，默认 0.5' },
        ...docProp,
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('feat_pick', args, exec)
        const lines = [`pick: ${d.op}，${d.message}`]
        if (d.face) {
          lines.push(`中心: ${fmtPt(d.face.center_mm)}`)
          lines.push(`法向: ${fmtPt(d.face.normal)}`)
          lines.push(`面积: ${Math.round(d.face.area_mm2)} mm²`)
        }
        if (d.selected !== undefined) lines.push(`选中边: ${d.selected} 条`)
        return { text: lines.join('\n') }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  // ------------------------------------------------------------- fillet
  tools.push(defineTool({
    name: 'sw_feat_fillet',
    description:
      '圆角：作用于当前已选中的边（先用 sw_feat_pick 选边）。给半径 radius_mm（毫米）。' +
      '本机 SW2024 实测：FeatureFillet3 的 Options 必须传 2，传 0/1 返回空——这里已写死 2。',
    parameters: {
      type: 'object',
      properties: {
        radius_mm: { type: 'number', description: '圆角半径，毫米' },
        ...docProp,
      },
      required: ['radius_mm'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('feat_fillet', args, exec)
        return { text: `圆角已做：半径 ${d.radius_mm} mm；${d.message}` }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  // ------------------------------------------------------------- chamfer
  tools.push(defineTool({
    name: 'sw_feat_chamfer',
    description:
      '倒角：作用于当前已选中的边（先用 sw_feat_pick 选边）。给宽度 width_mm（毫米）和角度 angle_deg（度，默认 45）。' +
      '本机 SW2024 实测：InsertFeatureChamfer 的 ChamferType 必须传 1，传 0 长特征但不切材料——这里已写死 1。',
    parameters: {
      type: 'object',
      properties: {
        width_mm: { type: 'number', description: '倒角宽度，毫米' },
        angle_deg: { type: 'number', description: '倒角角度，度，默认 45' },
        ...docProp,
      },
      required: ['width_mm'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('feat_chamfer', args, exec)
        return { text: `倒角已做：宽度 ${d.width_mm} mm × ${d.angle_deg}°；${d.message}` }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  // ------------------------------------------------------------- shell
  tools.push(defineTool({
    name: 'sw_feat_shell',
    description:
      '抽壳：作用于当前已选中的面（先用 sw_feat_pick 选面，多面可累加选中）。' +
      '给 wall_thickness_mm（毫米）和 outward（布尔，默认 False，向里挖壳）。' +
      '用 IModelDoc2.InsertFeatureShell(Thickness, Outward)，不是 FeatureManager 方法。',
    parameters: {
      type: 'object',
      properties: {
        thickness_mm: { type: 'number', description: '壁厚，毫米' },
        outward: { type: 'boolean', description: '向外加厚 true / 向里挖壳 false，默认 false' },
        ...docProp,
      },
      required: ['thickness_mm'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('feat_shell', args, exec)
        return { text: `抽壳已做：${d.thickness_mm} mm（${d.outward ? '向外' : '向里'}）；${d.message}` }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  // ------------------------------------------------------------- pattern
  tools.push(defineTool({
    name: 'sw_feat_pattern',
    description:
      '阵列：线性或圆周。线性方向自动取实体 +x 向直边，圆周轴自动取圆柱面建的基准轴；' +
      '可选 feature 指定种子特征（否则用当前选中项）。' +
      'direction_name / axis 参数当前被忽略，保留仅为兼容；angle_deg/spacing_mm 为角度或间距。' +
      '本机 SW2024 实测：母特征 mark=4 + 方向/轴 mark=1 且 append=True，缺一不可。',
    parameters: {
      type: 'object',
      properties: {
        kind: {
          type: 'string',
          enum: ['linear', 'circular'],
          description: 'linear=线性阵列，circular=圆周阵列，默认 linear',
        },
        count: { type: 'number', description: '份数（整数）' },
        spacing_mm: {
          type: 'number',
          description: '线性：间距（毫米）；圆周：每份角度（度）。齿轮这类"40 份 9°"直接传 9。',
        },
        total_angle_deg: {
          type: 'number',
          description: '圆周：总角度（度）。给了它就不看 spacing_mm（齿轮整圈传 360）。',
        },
        equal_spacing: {
          type: 'boolean',
          description: '圆周：true=把 total angle 平分，false=每份间隔，默认 true',
        },
        flip: { type: 'boolean', description: '翻转方向，默认 false' },
        flip2: { type: 'boolean', description: '第二方向翻转，默认 false' },
        geometry_pattern: { type: 'boolean', description: '几何图案阵列，默认 false' },
        feature: { type: 'string', description: '种子特征名（特征树里的准确名字，例如 切除-拉伸1）' },
        axis: { type: 'string', description: '（0.4.0 忽略）圆周轴名，留空用 Z 轴' },
        direction_name: { type: 'string', description: '（0.4.0 忽略）线性方向辅助草图名' },
        ...docProp,
      },
      required: ['count'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('feat_pattern', args, exec)
        if (d.op === 'pattern_linear') {
          return { text: `线性阵列已做：${d.count} 份，间距 ${d.spacing_mm} mm；${d.message}` }
        }
        const total = d.totalAngleDeg
        const per = d.angle_deg
        return {
          text:
            `圆周阵列已做：${d.count} 份，每份 ${per}°，总角度 ${total}°（轴 ${d.axis || 'Z'}）；` +
            `份数未实测（GetInstancesCount 本机不可用），必须用体积增量或包围盒复核；${d.message}`,
        }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  // ------------------------------------------------------------- hole
  tools.push(defineTool({
    name: 'sw_feat_hole',
    description:
      '孔：在 front 平面（z=0）上按给定点打圆孔（草图圆 + 切除几何等价，非标准件特征）。' +
      '给 points（模型空间 [x,y,z] mm 数组）、diameter_mm（直径、毫米）、end（through_all | blind，默认 through_all），' +
      'blind 时还要给 depth_mm（毫米）。0.4.0 先只在 front 平面，实体面草图留到 0.4.1。',
    parameters: {
      type: 'object',
      properties: {
        points: {
          type: 'array',
          items: {
            type: 'array',
            items: { type: 'number' },
            minItems: 3,
            maxItems: 3,
          },
          description: '孔位点，模型空间 [x,y,z] mm，至少 1 个',
        },
        diameter_mm: { type: 'number', description: '孔直径，毫米' },
        end: {
          type: 'string',
          enum: ['through_all', 'blind'],
          description: 'through_all=贯通，blind=盲孔，默认 through_all',
        },
        depth_mm: { type: 'number', description: '盲孔深度，毫米（blind 时必填）' },
        ...docProp,
      },
      required: ['points', 'diameter_mm'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('feat_hole', args, exec)
        return { text: `孔已做：${d.holes} 个，直径 ${d.diameter_mm} mm，${d.end === 'through_all' ? '贯通' : '盲孔' + (d.depth_mm ? ' 深度 ' + d.depth_mm + ' mm' : '')}；${d.message}` }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  // ------------------------------------------------------------- edit
  tools.push(defineTool({
    name: 'sw_feat_edit',
    description:
      '编辑已有特征参数。给 feature（特征名）和要改的键值对：radius（圆角半径，毫米）或 width（倒角宽度，毫米）。' +
      '⚠️ 已知限制：本机 SW2024 后期绑定 COM 下写入不持久——圆角 DefaultRadius 读得到但写回不变（ModifyDefinition 即便返回 true 模型也不变），倒角定义对象仅 Type 可读。' +
      '不要把本工具当作可用的编辑手段；改尺寸请用 sw_param_set，或删除旧特征后重建。',
    parameters: {
      type: 'object',
      properties: {
        feature: { type: 'string', description: '特征名（特征树里的准确名字）' },
        radius: { type: 'number', description: '圆角半径，毫米' },
        width: { type: 'number', description: '倒角宽度，毫米' },
        ...docProp,
      },
      required: ['feature'],
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 60_000,
    async execute(args, exec) {
      try {
        const d = await call('feat_edit', args, exec)
        return { text: `特征 "${d.feature}" 已改：${d.changed.join('，')}；${d.message}` }
      } catch (error) {
        return failure(error)
      }
    },
  }))

  return tools
}

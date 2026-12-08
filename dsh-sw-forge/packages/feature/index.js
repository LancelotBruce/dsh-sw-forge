/**
 * dsh-sw-forge-feature —— 特征（选择层 + 圆角 / 倒角 / 抽壳 / 阵列 / 孔 / 特征编辑）。
 *
 * 七个工具：sw_feat_pick / sw_feat_fillet / sw_feat_chamfer / sw_feat_shell /
 * sw_feat_pattern / sw_feat_hole / sw_feat_edit。
 * Python 那半边在 py/ops_feature.py，由核心包的 forge_server 加载。
 *
 * 依赖：dsh-sw-forge 核心包必须先装并启用——它起 Python 进程、按住那条通道。
 * 只装本包的话，工具会出现但一调用就返回 BRIDGE_MISSING。
 */

import z from '@deepseek-ai/schemastery'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { allTools } from './lib/registry.js'
import { addOpsDir, makeCall } from './lib/link.js'
import { makeFeatureTools } from './lib/tools/feature.js'

export const name = 'dsh-sw-forge-feature'

const HERE = dirname(fileURLToPath(import.meta.url))

export const Config = z.object({
  /** 单次调用最久等多久（秒）。特征计算一般较快，给 3 分钟。 */
  timeoutSec: z.natural().min(10).max(900).default(180),
})

const GUIDE = [
  'SOLIDWORKS 特征（sw_feat_* 工具）：选择层、圆角、倒角、抽壳、阵列、孔、特征编辑。',
  '圆角 / 倒角 / 抽壳 / 阵列 / 孔 全依赖 "先选中再调用"：必须先用 sw_feat_pick 把面或边选上，再调对应特征。',
  'sw_feat_pick 选面：给 point_mm（距面最近的点）或 normal（法向量，点积 > 0.98）。选边：给 origin_mm + direction_mm 射线。',
  '圆角半径和倒角宽度单位是毫米；角度单位是度，Python 侧自动换成 SW 内部的米和弧度。',
  'sw_feat_hole 0.4.0 先只在 front 平面（z=0）上建草图 + 切除，实体面草图留到 0.4.1。',
  '选不中面/边时，先用 sw_forge_inspect 查特征树里的准确名字和位置，不要凭记忆写坐标。',
].join('\n')

/**
 * @param {import('@deepseek-ai/cordis').Context} ctx
 * @param {ReturnType<typeof Config>} config
 */
export async function apply(ctx, config) {
  const logger = ctx.logger

  // 先登记 py 目录：核心包可能是先起的，也可能是后起的，
  // 两边都用 sys.modules 的同一个数组，谁先谁后都不会丢。
  const opDir = join(HERE, 'py')
  addOpsDir(opDir)

  const call = makeCall(config.timeoutSec)
  const tools = makeFeatureTools({ call })

  ctx.inject(['tools'], (toolCtx) => {
    for (const tool of tools) {
      toolCtx.effect(() => toolCtx.tools.register(tool), `sw-forge-feature: ${tool.name}`)
    }
    logger.info(`sw-forge-feature 已注册 ${allTools().length} 个工具: ${allTools().map((t) => t.name).join(', ')}`)
  })

  ctx.inject(['systemPrompt'], (promptCtx) => {
    promptCtx.systemPrompt.section({
      name: 'dsh-sw-forge-feature',
      order: promptCtx.systemPrompt.getSectionOrder('MCP_SERVERS'),
      interpolate: false,
      text: GUIDE,
    })
  })
}

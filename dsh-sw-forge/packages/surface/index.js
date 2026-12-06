/**
 * dsh-sw-forge-surface —— 曲面。
 *
 * 六个工具：旋转面、扫描面、放样面、填充面、缝合、加厚。
 * Python 那半边不在这里，在 py/ops_surface.py，由核心包的 forge_server 加载。
 *
 * 依赖：dsh-sw-forge 核心包必须先装并启用——它起 Python 进程、按住那条通道。
 * 只装本包的话，工具会出现但一调用就返回 BRIDGE_MISSING。
 */

import z from '@deepseek-ai/schemastery'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { allTools } from './lib/registry.js'
import { addOpsDir, makeCall } from './lib/link.js'
import { makeSurfaceTools } from './lib/tools/surface.js'

export const name = 'dsh-sw-forge-surface'

const HERE = dirname(fileURLToPath(import.meta.url))

export const Config = z.object({
  /** 单次调用最久等多久（秒）。曲面计算比拉伸慢，给宽一点。 */
  timeoutSec: z.natural().min(10).max(900).default(180),
})

const GUIDE = [
  'SOLIDWORKS 曲面（sw_surf_* 工具）：旋转面、扫描面、放样面、填充面、缝合、加厚。',
  '这些工具都要先有草图，且只认草图名，不认坐标。草图用 sw_forge_build 的 sketch 步画，或者用 sw_forge_open 打开已有件。',
  '顺序一般是这样：画轮廓草图 → sw_surf_revolve / sweep / loft / fill 出曲面 → sw_surf_stitch 缝成一体 → sw_surf_thicken 加厚成实体 → sw_forge_inspect 核对。',
  '加厚之后体积约等于 面积×厚度，差太多就是法向选错了或曲面没缝好。',
  '选不中草图时先确认名字——sw_forge_inspect 的特征树里能查到确切名字，不要凭记忆写。',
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
  const tools = makeSurfaceTools({ call })

  ctx.inject(['tools'], (toolCtx) => {
    for (const tool of tools) {
      toolCtx.effect(() => toolCtx.tools.register(tool), `sw-forge-surface: ${tool.name}`)
    }
    logger.info(`sw-forge-surface 已注册 ${allTools().length} 个工具: ${allTools().map((t) => t.name).join(', ')}`)
  })

  ctx.inject(['systemPrompt'], (promptCtx) => {
    promptCtx.systemPrompt.section({
      name: 'dsh-sw-forge-surface',
      order: promptCtx.systemPrompt.getSectionOrder('MCP_SERVERS'),
      interpolate: false,
      text: GUIDE,
    })
  })
}
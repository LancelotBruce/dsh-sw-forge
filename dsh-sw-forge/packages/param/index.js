/**
 * dsh-sw-forge-param —— 参数与配置。
 *
 * 五个工具：列尺寸、批量改尺寸、配置管理、方程式、设计自查。
 * Python 那半边在 py/ops_param.py，由核心包的 forge_server 加载。
 *
 * 依赖：dsh-sw-forge 核心包必须先装并启用。
 */

import z from '@deepseek-ai/schemastery'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { allTools } from './lib/registry.js'
import { addOpsDir, makeCall } from './lib/link.js'
import { makeParamTools } from './lib/tools/param.js'

export const name = 'dsh-sw-forge-param'

const HERE = dirname(fileURLToPath(import.meta.url))

export const Config = z.object({
  /** 重建可能慢，默认 2 分钟。 */
  timeoutSec: z.natural().min(10).max(900).default(120),
})

const GUIDE = [
  'SOLIDWORKS 参数与配置（sw_param_* 工具）：改已有模型的尺寸、切配置、管方程式、交付前自查。',
  '这些工具不造几何，只动已经存在的东西。空零件上什么都没得改——先有模型。',
  '改尺寸前必须先 sw_param_list 拿准确名字（形如 D1@Sketch1、D2@Extrude1），不要自己拼。',
  '值一律 mm。改完会自动重建并回读，写进去和读回来对不上会直接报出来。',
  'sw_param_check 是交付前的最后一道：它会把欠定义草图列出来，这类模型被误拖一下就变形。',
].join('\n')

/**
 * @param {import('@deepseek-ai/cordis').Context} ctx
 * @param {ReturnType<typeof Config>} config
 */
export async function apply(ctx, config) {
  const logger = ctx.logger
  addOpsDir(join(HERE, 'py'))

  const call = makeCall(config.timeoutSec)
  const tools = makeParamTools({ call })

  ctx.inject(['tools'], (toolCtx) => {
    for (const tool of tools) {
      toolCtx.effect(() => toolCtx.tools.register(tool), `sw-forge-param: ${tool.name}`)
    }
    logger.info(`sw-forge-param 已注册 ${allTools().length} 个工具: ${allTools().map((t) => t.name).join(', ')}`)
  })

  ctx.inject(['systemPrompt'], (promptCtx) => {
    promptCtx.systemPrompt.section({
      name: 'dsh-sw-forge-param',
      order: promptCtx.systemPrompt.getSectionOrder('MCP_SERVERS'),
      interpolate: false,
      text: GUIDE,
    })
  })
}
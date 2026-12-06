/**
 * dsh-sw-forge-mesh —— 网格与逆向。
 *
 * 四个工具：STL 导入、网格统计、网格拟合曲面、偏差核对。
 * Python 那半边在 py/ops_mesh.py，由核心包的 forge_server 加载。
 *
 * 依赖：dsh-sw-forge 核心包必须先装并启用。
 */

import z from '@deepseek-ai/schemastery'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { allTools } from './lib/registry.js'
import { addOpsDir, makeCall } from './lib/link.js'
import { makeMeshTools } from './lib/tools/mesh.js'

export const name = 'dsh-sw-forge-mesh'

const HERE = dirname(fileURLToPath(import.meta.url))

export const Config = z.object({
  /** 网格拟合慢，默认给到 5 分钟。 */
  timeoutSec: z.natural().min(10).max(900).default(300),
})

const GUIDE = [
  'SOLIDWORKS 网格与逆向（sw_mesh_* 工具）：STL 导入、网格统计、拟合曲面、偏差核对。',
  '重要前提：STL 导入 SW 后是网格体（MeshBody），它没有 Face/Edge 拓扑，GetFaces() 返回空。所以圆角、打孔、抽壳、导出 STEP 对它都不成立，别试。',
  '逆向的可行路线只有一条：sw_mesh_import 导入 → sw_mesh_info 量出包围盒当基准 → sw_mesh_to_surface 拟合成曲面 → sw_surf_stitch 缝合 → sw_surf_thicken 加厚 → sw_mesh_compare 核对偏差。',
  'STL 没有单位信息，导入时 unit 一定要传对，否则整个模型会差 1000 倍。默认按 mm。',
  '拟合曲面很慢（几十万面可能要几分钟），一次只处理一个网格体更稳。',
].join('\n')

/**
 * @param {import('@deepseek-ai/cordis').Context} ctx
 * @param {ReturnType<typeof Config>} config
 */
export async function apply(ctx, config) {
  const logger = ctx.logger
  addOpsDir(join(HERE, 'py'))

  const call = makeCall(config.timeoutSec)
  const tools = makeMeshTools({ call })

  ctx.inject(['tools'], (toolCtx) => {
    for (const tool of tools) {
      toolCtx.effect(() => toolCtx.tools.register(tool), `sw-forge-mesh: ${tool.name}`)
    }
    logger.info(`sw-forge-mesh 已注册 ${allTools().length} 个工具: ${allTools().map((t) => t.name).join(', ')}`)
  })

  ctx.inject(['systemPrompt'], (promptCtx) => {
    promptCtx.systemPrompt.section({
      name: 'dsh-sw-forge-mesh',
      order: promptCtx.systemPrompt.getSectionOrder('MCP_SERVERS'),
      interpolate: false,
      text: GUIDE,
    })
  })
}
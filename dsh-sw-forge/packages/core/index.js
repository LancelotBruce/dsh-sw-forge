/**
 * dsh-sw-forge —— SolidWorks for DeepSeek Harness，核心包。
 *
 * 系列里四个包共用一个 SolidWorks 实例和一条 Python 通道：
 *
 *   dsh-sw-forge            文档与 IO：状态、新建、打开、建模、查质量、保存、导出、截图
 *   dsh-sw-forge-surface    曲面：旋转面、扫描面、放样面、填充面、缝合、加厚
 *   dsh-sw-forge-mesh       网格与逆向：STL 导入、网格体识别、拟合曲面、离散
 *   dsh-sw-forge-param      参数与配置：尺寸读写、配置管理、方程式、设计自查
 *
 * 为什么通道只由这个包起：SolidWorks 单实例，"当前选中的面/边"是全局状态。
 * 多个进程各连一次，一个包刚选好的面会被另一个包的选择覆盖。功能包只发 op 名进来。
 * 桥的单例挂在 globalThis 上（`lib/bridge-singleton.js`），功能包认 Symbol 就行。
 *
 * 两半，一条协议：
 *   py/forge_server.py  跑在 SolidWorks 那台机器上，拿着 pywin32 和 sw_com.py
 *   本插件              把 sw_forge_* 注册进 dsh，请求转成一行 JSON 送过去
 */

import z from '@deepseek-ai/schemastery'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBridge, bridgeConfig } from './lib/bridge-singleton.js'
import { allTools } from './lib/registry.js'
import { makeStatusTool } from './lib/tools/status.js'
import { makeDocumentTools } from './lib/tools/document.js'
import { makeBuildTool } from './lib/tools/build.js'
import { makeInspectTool, makeDeliverTools } from './lib/tools/inspect.js'
import { makeGateTools } from './lib/tools/gate.js'

export const name = 'dsh-sw-forge'

const HERE = dirname(fileURLToPath(import.meta.url))

export const Config = z.object({
  /** Python 解释器。默认 py -3；绝对路径也行。 */
  python: z.string().default('py'),
  /** 解释器前置参数。py 启动器要 -3，裸 python.exe 留空数组。 */
  pythonArgs: z.array(String).default(['-3']),
  /** forge_server.py 的路径，留空用插件自带的那份。 */
  script: z.string().default(''),
  /** 单次调用最久等多久（秒）。建模偶尔慢，给宽一点。 */
  timeoutSec: z.natural().min(10).max(900).default(180),
  /** 目标文档路径。留空跟随 SolidWorks 当前活动文档。 */
  document: z.string().default(''),
})

const GUIDE = [
  'SOLIDWORKS（sw_forge_* / sw_surf_* / sw_mesh_* / sw_param_* 工具）：驱动用户 Windows 桌面上的 SolidWorks 2024。',
  '系列分四个包，共用一条通道：sw_forge_ 管文档与实体建模，sw_surf_ 管曲面，sw_mesh_ 管网格与 STL 逆向，sw_param_ 管尺寸与配置。只装了其中几个包时，其余前缀的工具不会出现。',
  '开工先调 sw_forge_status。它说未连接，就直接告诉用户先手动打开 SolidWorks，不要猜别的原因。',
  '造零件的顺序：sw_forge_new（或 sw_forge_open 打开已有件）→ sw_forge_build 里写 sketch 再 extrude → sw_forge_inspect 核对体积 → sw_forge_save 落盘 → sw_forge_export 出 STL/STEP。',
  '坐标统一：模型空间 [x, y, z]，单位 mm，Y 向上。front 面是 z=0，top 面是 y=0，right 面是 x=0。',
  'sw_forge_build 的每步：sketch 要 on（front/top/right）+ entities；extrude/cut 要用哪个 sketch、多深、怎么终止。一次最多 60 步，默认失败会回滚。',
  '建模完必须看 sw_forge_inspect 的体积和包围盒，和你要的尺寸对一遍。对不上就是画错了，不要接着往下做。',
  '形状存疑就用 sw_forge_view 截图——体积一样但形状不一样是真实存在过的坑。',
  'sw_forge_save 不给 path 是原地保存（文档必须已有名字）；给 path 是另存。sw_forge_export 只写目标文件，不动源文件。',
  '文档预算守卫：sw_forge_new 和 sw_forge_open 会数当前打开的文档——未保存空壳超过 3 个或总数超过 25 个就拒绝（阈值可用环境变量调）。拒绝时错误码区分 DOC_BUDGET_BLANK（空壳超限，先 build 或 save 当前件）和 DOC_BUDGET_TOTAL（总数超限，先关文档）；确实要放行传 force=true。sw_gate_census 只读清点现状，看不清就用它。',
  '曲面和网格都按「先选中再调用」工作：要传草图名或边/面的选择，不要指望工具自己猜你想选哪块。',
  '不要声称一个你没读回来的数值。',
].join('\n')

/**
 * @param {import('@deepseek-ai/cordis').Context} ctx
 * @param {ReturnType<typeof Config>} config
 */
export async function apply(ctx, config) {
  const logger = ctx.logger
  const script = config.script || join(HERE, 'py', 'forge_server.py')

  const bridge = openBridge({
    python: config.python,
    pythonArgs: config.pythonArgs,
    script,
    logger,
    timeoutSec: config.timeoutSec,
    document: config.document,
  })
  ctx.effect(() => () => bridge.close(), 'sw-forge.bridge')

  const { timeoutMs } = bridgeConfig()

  /** 所有工具共用的出口：把 op 送过去，超时和取消由桥负责。 */
  const call = (op, args, exec) => {
    const payload = config.document ? { ...args, doc: args?.doc || config.document } : args
    return bridge.request(op, payload, exec?.signal, timeoutMs)
  }

  const tools = [
    makeStatusTool({ call }),
    ...makeDocumentTools({ call }),
    makeBuildTool({ call }),
    makeInspectTool({ call }),
    ...makeDeliverTools({ call, ctx }),
    ...makeGateTools({ call }),
  ]

  ctx.inject(['tools'], (toolCtx) => {
    for (const tool of tools) {
      toolCtx.effect(() => toolCtx.tools.register(tool), `sw-forge: ${tool.name}`)
    }
    logger.info(`sw-forge 已注册 ${allTools().length} 个工具: ${allTools().map((t) => t.name).join(', ')}`)
  })

  // 静态段落：跟着连接状态变会让 provider 的 prompt 缓存失效，
  // 连接问题一律走工具返回值报给模型。
  ctx.inject(['systemPrompt'], (promptCtx) => {
    promptCtx.systemPrompt.section({
      name: 'dsh-sw-forge',
      order: promptCtx.systemPrompt.getSectionOrder('MCP_SERVERS'),
      interpolate: false,
      text: GUIDE,
    })
  })
}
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
import { makeSketchTool } from './lib/tools/sketch.js'
import { makeDimensionTool } from './lib/tools/dimension.js'
import { makeInspectTool, makeDeliverTools } from './lib/tools/inspect.js'
import { makeGateTools } from './lib/tools/gate.js'
import { makeLogTools } from './lib/tools/log.js'
import { makeAssemblyTools } from './lib/tools/assembly.js'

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
  '建模原则：改已有模型优先。要接着上一步的模型改，就 sw_forge_open 打开那个文件（已打开的不会重复打开），在它上面 sw_forge_build 增量修改；sw_forge_new 只用于确实需要一个全新零件。反复 new 另起炉灶会被守卫拒绝（DOC_BUDGET_REPEAT_NEW）——上一步新建的文档还开着时，new 必然被拦，先 open 或 save 那个文件。',
  '造零件的顺序（全新零件）：sw_forge_new → sw_forge_build 里写 sketch 再 extrude → sw_forge_inspect 核对体积 → sw_forge_save 落盘 → sw_forge_close 收掉，再做下一个。',
  '每个零件建完就 save 再 close。一个零件约占 1.6 GB 内存，攒着不关会把 SolidWorks 吃满（真机事故：10 分钟 12 个文档）。sw_forge_status 会报当前开着几个；sw_forge_close 不给参数就是关掉自己建的、没落盘的那些。',
  'sw_forge_close 默认先保存再关闭：有未保存改动时，已命名的原地存、未命名的自动存到 out 目录（文件名带时间戳），存成功才关；存不上就不关，直接把原因报出来。只有明确要丢弃改动才传 save=false。',
  '坐标统一：模型空间 [x, y, z]，单位 mm，Y 向上。front 面是 z=0，top 面是 y=0，right 面是 x=0。',
  'sw_forge_build 的每步：sketch 要 on（front/top/right）+ entities；extrude/cut 要用哪个 sketch、多深、怎么终止。一次最多 60 步，默认失败会回滚。',
  'extrude / cut 的 sketch 名不要猜：中文模板下草图叫「草图1」而不是「Sketch1」，猜错会报 NO_ACTIVE_DOC。不传 sketch 时工具会用刚画的那张，所以最省事的写法是紧跟在 sketch 步后面、不传 sketch。',
  '建模完必须看 sw_forge_inspect 的体积和包围盒，和你要的尺寸对一遍。对不上就是画错了，不要接着往下做。',
  '形状存疑就用 sw_forge_view 截图——体积一样但形状不一样是真实存在过的坑。',
  'sw_forge_view 现在给的是「四视角看板」：iso/前/俯/右各截一次，拼成一张 PNG 并把体积、表面积、包围盒写在图下方；图会直接进对话。每个特征链做完看一眼就行，不用等整个零件做完——第一步拉伸方向反了，后面全是白做。',
  '看图的判据：看「有没有缺块/多块/孔位不对/圆角变成倒角/左右镜像反了」，这些图上一眼能看出来；尺寸和体积只能信 sw_forge_inspect 的数。图和数对不上时以数为准，并怀疑视角或草图平面选错。',
  '要把图变成文字结论、或者当前模型不看图时，调 vision_describe(paths: ["<sw_forge_view 返回的路径>"], question: "…"）。它只吃 png/jpeg/webp/gif，BMP 会被拒——所以别自己去 SaveBMP。',
  'sw_forge_save 不给 path 是原地保存（文档必须已有名字）；给 path 是另存。sw_forge_export 只写目标文件，不动源文件。',
  '每一步都自动有流水账，不用手动开录：sw_forge_log 读它（view=timeline 看逐步，view=summary 看每轮建了什么/几步/体积/存哪/关了没），sw_forge_log_mark 插标记（"开始做杯子"这种）。复盘、写汇报、或意识到自己在绕路时读它；落盘位置由 env SW_FORGE_LOG_DIR 定，默认 D:\\DSH-MODELING\\work\\logs。',
  '文档预算守卫：sw_forge_new 和 sw_forge_open 会数当前打开的文档——未保存空壳超过 3 个、总数超过 25 个、或本次会话连续新建超过 2 次（maxNewDocs 可调）就拒绝。拒绝时错误码区分 DOC_BUDGET_BLANK（空壳超限，先 build 或 save 当前件）、DOC_BUDGET_TOTAL（总数超限，先关文档）、DOC_BUDGET_REPEAT_NEW（连续新建超限，上一步新建的文档还开着——直接在它上面接着 build，或先 save 再 close）。空壳/连续新建两档触线时守卫会先自动收掉自己建的未落盘文档再判定，所以放行不代表没发生回收。确实要放行传 force=true。sw_gate_census 只读清点现状，看不清就用它。',
  '装配：sw_forge_new type=assembly，然后 sw_forge_assembly action=insert 逐个插零件（x/y/z 是期望位置，SW 会按自己的规则对齐，实际位置信返回的 atMm）。插完用 sw_forge_interference 查重叠（verdict 是判据）、sw_forge_bom 数件。本版没有 mate：要精确摆位，先在 SolidWorks 里配合好，再用工具读。装配文档同样建完就 save 再 close。',
  '参数扫描：sw_forge_study 一次喂一批尺寸变体（最多 50），逐个设值、重建、读体积与包围盒，结束自动恢复原值。尺寸名必须用 sw_param_list 的全名（D1@凸台-拉伸1@零件.Part 这种），值单位 mm。判据：每个变体的体积要等于你算出来的体积；restored 的体积必须等于扫描前，不等就是没恢复干净，别继续在这个文档上干活。',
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

  // 截图要直接送进对话，得有 attachments 服务的 saveImage。
  // 未 inject 时读 ctx.attachments，框架代理会抛
  // 「cannot get property "attachments" without inject」整条工具回包都失败。
  let attachmentsService = null
  try {
    ctx.inject(['attachments'], (attCtx) => {
      attachmentsService = attCtx?.attachments ?? attCtx ?? null
    })
  } catch (error) {
    logger.warn(`sw-forge: attachments 服务不可用（${error.message}），view 只回路径`)
  }

  const tools = [
    makeStatusTool({ call }),
    ...makeDocumentTools({ call }),
    makeBuildTool({ call }),
    makeSketchTool({ call }),
    makeDimensionTool({ call }),
    makeInspectTool({ call }),
    ...makeDeliverTools({ call, ctx, getAttachments: () => attachmentsService }),
    ...makeGateTools({ call }),
    ...makeLogTools({ call }),
    ...makeAssemblyTools({ call }),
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
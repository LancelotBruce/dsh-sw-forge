/**
 * 工具注册表。
 *
 * 存在的理由：dsh-sw-drawing 的 mcp_sw_server.py 里 call_tool 是一个
 * 从 755 行铺到 1210 行的 if/elif 巨兽，21 个工具已经难找，加到 30 个就该打架了。
 * 这里换成「自己声明、自动收集」：每个工具在自己的文件里 defineTool()，
 * index.js 只管遍历，不用记住谁是谁。
 *
 * 名字冲突在启动时就炸，不会拖到运行时才发现。
 */

const registry = new Map()

/**
 * @param {object} tool - dsh 工具定义：name / description / parameters / output / execute
 * @returns {object} 同一个对象，方便链式写
 */
export function defineTool(tool) {
  if (!tool || typeof tool.name !== 'string' || tool.name.length === 0) {
    throw new Error('defineTool: tool.name 必填')
  }
  if (typeof tool.execute !== 'function') {
    throw new Error(`defineTool(${tool.name}): tool.execute 必填`)
  }
  if (registry.has(tool.name)) {
    throw new Error(`defineTool: 工具名重复 ${tool.name}`)
  }
  registry.set(tool.name, tool)
  return tool
}

/** 全部工具，按登记顺序。 */
export function allTools() {
  return [...registry.values()]
}

/** 按名取，测试用。 */
export function getTool(name) {
  return registry.get(name)
}

/** 工具名清单，写日志和自检用。 */
export function toolNames() {
  return [...registry.keys()]
}
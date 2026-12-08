/**
 * 工具注册表（每个包各一份，互不干扰）。
 *
 * 重名在这里就炸，不拖到运行时。跨包重名由前缀区分（sw_feat_ / sw_surf_ / sw_mesh_ / sw_param_）。
 */

const registry = new Map()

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

export function allTools() {
  return [...registry.values()]
}

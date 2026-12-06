/**
 * 工具共用的外壳：返回格式、错误口径。
 *
 * 错误口径统一成 "CODE: 一句话"，和 dsh-solidworks、dsh-sw-drawing 一致，
 * 模型读起来不用猜是哪种失败。
 */

/** 只要文本结果的工具用这个 output。 */
export const textOnly = {
  schema: {
    type: 'object',
    additionalProperties: false,
    properties: { text: { type: 'string' } },
  },
  render: (_args, value) => [{ type: 'text', text: value.text }],
}

/**
 * 带图片的结果。schema 和 render 的形态照 @deepseek-ai/dsh 的约定：
 * render 把 attachment 转成 { type: 'image', attachment }，模型才真能看见。
 */
const IMAGE = {
  type: 'object',
  additionalProperties: false,
  properties: {
    attachmentId: { type: 'string' },
    mediaType: { type: 'string' },
    bytes: { type: 'integer' },
    width: { type: 'integer' },
    height: { type: 'integer' },
    name: { type: 'string' },
  },
}

export const withImage = {
  schema: {
    type: 'object',
    additionalProperties: false,
    properties: {
      text: { type: 'string' },
      images: { type: 'array', items: IMAGE },
    },
  },
  render: (_args, value) => [
    { type: 'text', text: value.text },
    ...(value.images ?? []).map((image) => ({ type: 'image', attachment: image })),
  ],
}

/** 把桥抛回来的错误转成模型能读懂的一句话。 */
export function failure(error) {
  const code = error?.code ?? 'INTERNAL'
  const message = error?.message ?? String(error)
  return { text: `${code}: ${message}` }
}

/**
 * 三验：体积、面积、特征树都得回读。
 * 不写这个，就会出现"体积对得上但形状不一样"那种假成功。
 */
export function verifyBlock(data) {
  const rows = []
  if (data.volumeMm3 !== undefined) rows.push(`体积 ${round(data.volumeMm3)} mm³`)
  if (data.areaMm2 !== undefined) rows.push(`面积 ${round(data.areaMm2)} mm²`)
  if (data.featureName) rows.push(`特征 ${data.featureName}`)
  if (data.bodyType) rows.push(`实体类型 ${data.bodyType}`)
  if (data.rebuildErrors !== undefined) {
    rows.push(data.rebuildErrors === 0 ? '重建无错误' : `重建错误 ${data.rebuildErrors} 处`)
  }
  return rows.join('，')
}

function round(n) {
  return Math.round(Number(n) * 100) / 100
}
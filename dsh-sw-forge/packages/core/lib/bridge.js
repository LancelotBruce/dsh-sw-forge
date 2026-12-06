/**
 * Python 桥：一行 JSON 进，一行 JSON 出。
 *
 * 为什么是 Python 而不是纯 Node：几何那套东西（面/边选择、SW COM 调用）
 * 已经在 dsh-sw-drawing 的 py/ 里跑通并踩平了 34 个坑，直接在 Node 里重写
 * 等于把那些坑再踩一遍。这边只负责"把请求送过去、把结果拿回来"。
 *
 * 协议极简，故意不用完整 JSON-RPC：
 *   写：{"id":1,"op":"status","args":{}}
 *   读：{"id":1,"ok":true,"data":{...}}  或  {"id":1,"ok":false,"code":"...","message":"..."}
 * 一行一条，UTF-8，读端按行切。Python 那边任何异常都必须转成 ok:false，
 * 绝不能让栈回溯混进 stdout——那条通道只许走 JSON。
 */

import { spawn } from 'node:child_process'
import { delimiter } from 'node:path'
import { createInterface } from 'node:readline'

export class PyBridge {
  /**
   * @param {object} options
   * @param {string} options.python - 解释器，默认 py -3
   * @param {string[]} options.args - 解释器前置参数
   * @param {string} options.script - forge_server.py 绝对路径
   * @param {object} [options.logger]
   * @param {(text: string) => void} [options.onStderr] - Python 的 stderr 逐行回调，进日志不进结果
   * @param {() => string[]} [options.opPathProvider] - 每次启动时现取一次扩展 op 目录。
   *   做成回调而不是构造参数，是因为功能包可能在核心包之后才 apply，
   *   甚至是核心包已经跑过一次之后才装上——那时候才该带上它的 py 目录。
   */
  constructor({ python = 'py', args = ['-3'], script, logger, onStderr, opPathProvider }) {
    this.python = python
    this.args = args
    this.script = script
    this.logger = logger
    this.onStderr = onStderr
    this.opPathProvider = opPathProvider
    this.child = null
    this.pending = new Map()
    this.seq = 0
  }

  /** 起进程。已在跑就直接返回。 */
  start() {
    if (this.child && !this.child.killed) return this
    const env = { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' }
    // 功能包的 py/ 目录走这个变量传进去，Python 侧据此加载 ops_*.py。
    const extra = this.opPathProvider ? this.opPathProvider() : []
    if (extra.length > 0) env.SW_FORGE_OP_PATH = extra.join(delimiter)

    const child = spawn(this.python, [...this.args, this.script], {
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
      env,
    })
    this.child = child

    createInterface({ input: child.stdout }).on('line', (line) => this.#onLine(line))
    createInterface({ input: child.stderr }).on('line', (line) => {
      this.logger?.debug?.(`[forge:py] ${line}`)
      this.onStderr?.(line)
    })

    child.on('exit', (code) => {
      for (const { reject, timer } of this.pending.values()) {
        clearTimeout(timer)
        reject(Object.assign(new Error(`forge_server 退出，代码 ${code}`), { code: 'PY_EXIT' }))
      }
      this.pending.clear()
      this.child = null
    })

    return this
  }

  #onLine(line) {
    const text = line.trim()
    if (text.length === 0) return
    let msg
    try {
      msg = JSON.parse(text)
    } catch {
      // Python 那边有人 print() 了调试信息。不当致命错误，记下来继续。
      this.logger?.warn?.(`[forge:py] 非 JSON 输出，已忽略: ${text.slice(0, 200)}`)
      return
    }
    const slot = this.pending.get(msg.id)
    if (!slot) return
    this.pending.delete(msg.id)
    clearTimeout(slot.timer)
    if (msg.ok) slot.resolve(msg.data)
    else slot.reject(Object.assign(new Error(msg.message ?? '未知错误'), { code: msg.code ?? 'PY_ERROR' }))
  }

  /**
   * 发一条请求，等它回来。
   * @param {string} op
   * @param {object} args
   * @param {AbortSignal} [signal]
   * @param {number} [timeoutMs]
   */
  request(op, args = {}, signal, timeoutMs = 180_000) {
    this.start()
    const id = ++this.seq
    return new Promise((resolve, reject) => {
      if (signal?.aborted) {
        reject(Object.assign(new Error('已取消'), { code: 'ABORTED' }))
        return
      }
      const timer = setTimeout(() => {
        this.pending.delete(id)
        reject(Object.assign(new Error(`${op} 超时（${timeoutMs} ms）`), { code: 'TIMEOUT' }))
      }, timeoutMs)

      const onAbort = () => {
        this.pending.delete(id)
        clearTimeout(timer)
        reject(Object.assign(new Error('已取消'), { code: 'ABORTED' }))
      }
      signal?.addEventListener('abort', onAbort, { once: true })

      this.pending.set(id, {
        resolve: (data) => {
          signal?.removeEventListener('abort', onAbort)
          resolve(data)
        },
        reject: (error) => {
          signal?.removeEventListener('abort', onAbort)
          reject(error)
        },
        timer,
      })

      this.child.stdin.write(JSON.stringify({ id, op, args }) + '\n')
    })
  }

  close() {
    this.child?.kill()
    this.child = null
  }
}
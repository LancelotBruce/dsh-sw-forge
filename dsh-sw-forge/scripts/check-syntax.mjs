/**
 * 全包语法自检。node scripts/check-syntax.mjs
 *
 * 只做两件事：每个 .js 过一遍 node --check，每个 .py 过一遍 py_compile。
 * 它证明不了功能对，只保证"装进 dsh 不会因为语法错加载失败"。
 */

import { execFileSync } from 'node:child_process'
import { readdirSync, statSync } from 'node:fs'
import { extname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = fileURLToPath(new URL('..', import.meta.url))
const PACKAGES = join(ROOT, 'packages')

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules' || name === '__pycache__' || name.startsWith('.')) continue
    const full = join(dir, name)
    const st = statSync(full)
    if (st.isDirectory()) walk(full, out)
    else out.push(full)
  }
  return out
}

let fail = 0
let total = 0

for (const file of walk(PACKAGES)) {
  const ext = extname(file)
  const shown = relative(ROOT, file)
  total += 1
  try {
    if (ext === '.js' || ext === '.mjs') {
      execFileSync(process.execPath, ['--check', file], { stdio: 'pipe' })
    } else if (ext === '.py') {
      execFileSync('py', ['-3', '-m', 'py_compile', file], { stdio: 'pipe' })
    } else {
      total -= 1
      continue
    }
    console.log(`  ok   ${shown}`)
  } catch (error) {
    fail += 1
    console.log(`  FAIL ${shown}`)
    console.log(String(error.stderr ?? error.message).trim())
  }
}

console.log(`\n${total - fail}/${total} 通过`)
process.exit(fail === 0 ? 0 : 1)
#!/usr/bin/env node
// 从官方 WASM 产物生成 ABI 清单（src/terminal/core/abi-manifest.json）。
//
// 清单内容 = `ghostty_type_json()` 的原样输出 + 头部元信息。
// **不硬编码任何尺寸 / 偏移 / 枚举值** —— 全部来自二进制自述
// （web-frontend-rewrite.md §4.3）。
//
// 产物入库（提交进版本库），作用是「版本锁」：
//   ① 运行时校验层拿它与**正在跑的二进制**逐项比对，不一致就抛错；
//   ② 引擎升级时重跑本脚本 + 跑契约测试，行为变化立刻暴露（R2）。
//
// 用法：npm run gen:abi-manifest
//   缺 WASM 时会先用 fetch-wasm.mjs 按锁定清单下载并校验 sha256。

import { existsSync, mkdirSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'
import { loadGhosttyWasm, readLibraryVersion } from './lib/ghostty-wasm.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '..')
const LOCK = JSON.parse(
  await import('node:fs').then((fs) => fs.readFileSync(join(HERE, 'ghostty-vt.lock.json'), 'utf8')),
)
const WASM_PATH = join(ROOT, LOCK.wasm.localPath)
const OUT_FILE = join(ROOT, 'src', 'terminal', 'core', 'abi-manifest.json')

// ── 缺产物就按锁定清单下载（sha256 + 体积双校验）────────────────────────
if (!existsSync(WASM_PATH)) {
  console.log(`[gen-abi-manifest] 未找到 ${LOCK.wasm.localPath}，按锁定清单下载…`)
  const result = spawnSync(
    process.execPath,
    [
      join(HERE, 'fetch-wasm.mjs'),
      '--url', LOCK.wasm.url,
      '--sha256', LOCK.wasm.sha256,
      '--out', WASM_PATH,
    ],
    { stdio: 'inherit' },
  )
  if (result.status !== 0) {
    console.error('[gen-abi-manifest] 下载失败，退出')
    process.exit(result.status ?? 1)
  }
}

const { exports, typeJson, bytes } = await loadGhosttyWasm(WASM_PATH)
const libraryVersion = readLibraryVersion(exports)

// 体积双校验（锁文件里的体积也要对得上 —— 防止锁文件被改坏）
if (bytes.length !== LOCK.wasm.bytes) {
  console.error(
    `[gen-abi-manifest] 体积不符：期望 ${LOCK.wasm.bytes}，实际 ${bytes.length}`,
  )
  process.exit(1)
}

// 版本必须与锁文件一致
if (libraryVersion !== LOCK.version) {
  console.error(
    `[gen-abi-manifest] 版本不符：锁文件 ${LOCK.version}，二进制自报 ${libraryVersion}`,
  )
  process.exit(1)
}

const manifest = {
  library: LOCK.library,
  version: libraryVersion,
  source: {
    url: LOCK.wasm.url,
    sha256: LOCK.wasm.sha256,
    bytes: bytes.length,
    headersTag: LOCK.headers.tag,
  },
  abi: typeJson.abi,
  types: typeJson.types,
}

mkdirSync(dirname(OUT_FILE), { recursive: true })
writeFileSync(OUT_FILE, `${JSON.stringify(manifest, null, 2)}\n`, 'utf8')

const kindCount = {}
for (const t of Object.values(manifest.types)) {
  kindCount[t.kind] = (kindCount[t.kind] ?? 0) + 1
}

console.log(
  `[gen-abi-manifest] 已写入 ${OUT_FILE}\n` +
    `  库版本 ${libraryVersion} · ${bytes.length} 字节\n` +
    `  类型 ${Object.keys(manifest.types).length} 个：` +
    Object.entries(kindCount).map(([k, v]) => `${k}=${v}`).join(' '),
)

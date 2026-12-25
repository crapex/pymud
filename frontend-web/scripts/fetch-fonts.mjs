// 字体获取（不入库，用脚本按锁定清单下载）。
//
// 默认字体 = **Noto Sans Mono CJK SC**（web-frontend-rewrite.md §7.2.4(6) 的
// 用户裁定）：它是实测中唯一「框线原生 2 格 + 笔画完全均匀」的字体。
// 许可 OFL，可子集化再分发。
//
// 窄体回落字体（pymud-narrow.woff2）由 scripts/build_font.py 从窄体源生成，
// 不在这里下载 —— 那一支是「往窄回落」的实现细节，M2 才落地。
//
// 用法：npm run fetch:fonts

import { createHash } from 'node:crypto'
import { mkdirSync, renameSync, rmSync, writeFileSync, existsSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '..')
const LOCK = JSON.parse(
  await import('node:fs').then((fs) => fs.readFileSync(join(HERE, 'fonts.lock.json'), 'utf8')),
)

const FONT_DIR = join(ROOT, LOCK.outDir)
mkdirSync(FONT_DIR, { recursive: true })

for (const font of LOCK.fonts) {
  const target = join(FONT_DIR, font.file)
  if (existsSync(target)) {
    const digest = createHash('sha256').update(await import('node:fs').then((fs) => fs.readFileSync(target))).digest('hex')
    if (digest === font.sha256) {
      console.log(`[fetch-fonts] ${font.file} 已就绪（sha256 一致）`)
      continue
    }
    console.warn(`[fetch-fonts] ${font.file} 已存在但 sha256 不符，重新下载`)
  }

  console.log(`[fetch-fonts] 下载 ${font.name} …`)
  let response
  try {
    response = await fetch(font.url, { redirect: 'follow' })
  } catch (error) {
    console.error(`[fetch-fonts] 下载失败：${font.url}\n  原因：${error?.message ?? String(error)}`)
    process.exit(1)
  }
  if (!response.ok) {
    console.error(`[fetch-fonts] 下载失败：${font.url}\n  原因：HTTP ${response.status} ${response.statusText}`)
    process.exit(1)
  }
  const bytes = Buffer.from(await response.arrayBuffer())
  const digest = createHash('sha256').update(bytes).digest('hex')
  if (digest !== font.sha256) {
    console.error(
      `[fetch-fonts] sha256 不匹配：${font.url}\n  期望：${font.sha256}\n  实际：${digest}`,
    )
    process.exit(1)
  }
  if (bytes.length !== font.bytes) {
    console.error(`[fetch-fonts] 体积不符：期望 ${font.bytes}，实际 ${bytes.length}`)
    process.exit(1)
  }

  // 原子落盘
  const temp = `${target}.tmp-${process.pid}`
  try {
    writeFileSync(temp, bytes)
    renameSync(temp, target)
  } catch (error) {
    rmSync(temp, { force: true })
    console.error(`[fetch-fonts] 写入失败：${target}\n  原因：${error?.message ?? String(error)}`)
    process.exit(1)
  }
  console.log(`[fetch-fonts] 已写入 ${target}（${bytes.length} 字节）`)
}

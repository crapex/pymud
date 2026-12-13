#!/usr/bin/env node
// 生成前端依赖清单：`public/dep-info.json`。
//
// 「关于」面板要展示前端 npm 依赖的**包名 / 版本 / LICENSE**。这些信息只能从
// `node_modules` 里读，而 `node_modules` 不进版本库、也不随 dist 发布——
// 所以在**构建期**扫一遍，把结果写成静态 JSON 放进 `public/`，随 dist 一起走。
//
// 为什么是构建期而不是运行时（D20）：
//   - 运行时扫描 node_modules 需要把 node_modules 带到生产环境，不现实；
//   - 这份信息描述的是**前端构建产物**，构建时它就已经定死了——构建期采集最准。
//
// 只列 package.json **声明过的**依赖（dependencies + devDependencies），
// 不列 node_modules 里全部已安装的包（那包含传递依赖，数量多且与本项目无关）。
//
// 用法：npm run gen:dep-info（已挂在 prebuild / predev 钩子上）

import { readFileSync, writeFileSync, mkdirSync, existsSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '..')
const OUT_DIR = join(ROOT, 'public')
const OUT_FILE = join(OUT_DIR, 'dep-info.json')

const pkg = JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8'))

/**
 * 取某个已安装包的 package.json。
 * @param {string} name 包名（含 @scope/ 前缀）
 * @returns {object|null}
 */
function readInstalled(name) {
  const file = join(ROOT, 'node_modules', name, 'package.json')
  if (!existsSync(file)) return null
  try {
    return JSON.parse(readFileSync(file, 'utf8'))
  } catch {
    return null
  }
}

/**
 * LICENSE 字段归一：多数包是字符串（"MIT"），少数是对象（{type, url}）。
 * @param {any} license
 * @returns {string}
 */
function normalizeLicense(license) {
  if (typeof license === 'string') return license.trim() || '未声明'
  if (license && typeof license === 'object' && typeof license.type === 'string') {
    return license.type.trim() || '未声明'
  }
  return '未声明'
}

const groups = [
  { key: 'runtime', deps: pkg.dependencies || {} },
  { key: 'dev', deps: pkg.devDependencies || {} },
]

const packages = []
for (const group of groups) {
  for (const name of Object.keys(group.deps)) {
    const installed = readInstalled(name)
    packages.push({
      name,
      version: installed?.version ?? '未知',
      license: normalizeLicense(installed?.license),
      group: group.key,
    })
  }
}

const payload = {
  generated_at: new Date().toISOString(),
  packages,
}

mkdirSync(OUT_DIR, { recursive: true })
writeFileSync(OUT_FILE, `${JSON.stringify(payload, null, 2)}\n`, 'utf8')

console.log(`[gen-dep-info] 已写入 ${OUT_FILE}（${packages.length} 个依赖）`)

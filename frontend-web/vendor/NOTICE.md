# 第三方产物说明

## libghostty-vt 公开头文件（`ghostty-vt-1.1.0/`）

| 项 | 值 |
|---|---|
| 上游 | `ghostty-org/ghostty`（https://github.com/ghostty-org/ghostty） |
| tag | `vt-1.1.0` |
| 来源 | `https://raw.githubusercontent.com/ghostty-org/ghostty/vt-1.1.0/include/ghostty/vt/` |
| 许可 | MIT |
| 内容 | `include/ghostty/vt/` 下的 35 个公开头文件 |
| 逐文件校验 | `ghostty-vt-1.1.0/HEADERS.json`（每个文件的 sha256 与字节数） |

### 为什么把它们放进仓库

ABI 校验要拿**两个互相独立的来源**交叉比对（见 `web-frontend-rewrite.md` §4.3）：

- **头文件**：结构体的字段集合与声明顺序、枚举项的拼写与取值、标志位的位号；
- **二进制**（WASM 的 `ghostty_type_json()`）：结构体的尺寸、对齐、字段偏移、位域布局。

头文件不入库就没法做这个交叉校验；而头文件必须与二进制**严格同版本** ——
所以这里锁的是 `vt-1.1.0`，与 `scripts/ghostty-vt.lock.json` 里锁定的 WASM 产物
（`libghostty-vt 1.1.0`，sha256 `88a0576b…`）是同一个上游 tag。
`npm run check:abi` 会校验三方的版本号一致（头文件 / 二进制 / 锁定清单）。

### 不要手改

这些文件是上游产物，改了就失去「独立来源」的意义。需要升级引擎版本时：
改 `scripts/ghostty-vt.lock.json` 的版本与 sha256 → 重新下载头文件与 WASM →
重跑 `npm run gen:abi-manifest` → 跑 `npm run check:abi` 与契约测试。

## libghostty-vt WASM 产物（`wasm/`，**不入库**）

| 项 | 值 |
|---|---|
| 来源 | `https://release.files.ghostty.org/libghostty-vt/1.1.0/ghostty-vt-1.1.0-small.wasm` |
| 体积 | 875,305 字节 |
| sha256 | `88a0576be140e0e2202b8308973f72dc4a218a0802f3223593fadcb816a2101b` |
| 许可 | MIT |

产物**不入库**（`.gitignore` 已排除 `vendor/wasm/`）：它由构建期脚本
`scripts/fetch-wasm.mjs` 按锁定清单下载并做 sha256 + 体积双校验；
测试需要它时会自动下载一份到本地（拉不到就**失败**，不静默跳过）。

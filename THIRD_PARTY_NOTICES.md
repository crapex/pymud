# Third-Party Notices / 第三方组件授权说明

本文件记录 PyMUD 0.27（MIT，见 [`LICENSE`](LICENSE)）随附或依赖的第三方组件、
资产及其许可证。**本项目自身的代码自 0.27 起为 MIT；以下组件保留各自许可证。**

检查日期：2026-12-26。依赖版本以 `pyproject.toml` / `uv.lock`、
`frontend-web/package.json` / `frontend-web/package-lock.json`、
`scripts/fonts.lock.json`、`frontend-web/scripts/ghostty-vt.lock.json`
与 `fonts/NOTICE.md`、`fonts/OFL-1.1.txt` 为准。

## 1. 随包/随仓库分发的资产与引擎

| 组件 | 位置 | 版本 / 来源 | 许可证 | 备注 |
|---|---|---|---|---|
| libghostty-vt (WASM) | `frontend-web/scripts/ghostty-vt.lock.json`（产物下载至 `vendor/wasm`、`public/wasm`） | 1.1.0，ghostty-org/ghostty | MIT | 终端语义内核；sha256 锁定，非源码拷贝 |
| PymudMono SC（后端内置唯一运行时字体） | `fonts/pymud-mono{,-bold,-italic}.woff2`、`fonts/NOTICE.md`、`fonts/OFL-1.1.txt` | 由 Sarasa Term SC v1.0.43 + Noto Sans Mono CJK SC 合并改名（OFL-1.1） | SIL Open Font License 1.1 | 后端 `/fonts/default/*` 托管，前端 `@font-face` 引用；派生字体已改名 `PymudMono SC`，遵守 OFL-1.1 保留声明与再分发条款；详见 `fonts/NOTICE.md` |
| 终端主题预设色板 | `src/pymud/core/terminal_themes.py` | xterm 默认 Tango 色板等公开调色值 | 事实性色值数据 | 仅颜色数值，不包含第三方代码 |
| 宽度裁决区间表 | `frontend-web/src/terminal/width/replace-map.json` | 由 Unicode 15.1.0 `East_Asian_Width` 属性与 libghostty-vt 实测差集生成 | 事实性数据（Unicode 数据许可适用） | Unicode Character Database 数据条款（Unicode License v3）；脚本见 `frontend-web/scripts/gen-width-vectors.mjs` |

说明：字体构建源缓存（`scripts/_cache/`）与 `frontend-web/vendor/` 下的头文件/产物
为构建期按锁定清单下载，不随仓库/发行包直接分发（见 `.gitignore`）；其许可证与上表一致。

## 2. Python 运行时依赖（`pyproject.toml`）

`pymud` 按「源码直接 import 的第三方发行包必须显式声明」维护完整直接依赖，
不依赖 `app-framework` 传递提供；下表的直接依赖即「设置 → 关于」面板展示的
`runtime` 清单（`GET /api/v1/pymud/about/packages`）。

| 包 | 当前锁定版本 | 许可证 | 备注 |
|---|---|---|---|
| app-framework | 本地 path editable（开发主仓库同源，0.9.1） | MIT | 同一项目组内部框架包；发布仓库会内联。许可声明见 `app-framework/LICENSE` 与 `app-framework/pyproject.toml` |
| fastapi | 0.141.1 | MIT | 元数据 License-Expression |
| pydantic | 2.13.5 | MIT | |
| sqlalchemy | 2.1.1 | MIT | `[asyncio]` extra（异步引擎） |
| starlette | 1.7.0 | BSD-3-Clause | 静态资源、响应与帮助站点直接导入 |
| typing_extensions | 4.16.0 | PSF-2.0 | Python < 3.13 条件依赖 |
| pyyaml | 6.0.3 | MIT | |
| psutil | 7.2.2 | BSD-3-Clause | |
| wcwidth | 0.9.1 | MIT | 兼容保留：`DStr` / `TextWidthCorrection` 旧宽度实现仍使用 |
| aiohttp | 3.14.5 | Apache-2.0 AND MIT | 元数据 License-Expression |
| aiohttp_socks | 0.12.0 | Apache-2.0 | |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | 更新检查版本比较 |

其余传递依赖（仅由 `app-framework` 或其他直接依赖声明，pymud 源码未直接导入）包括
Uvicorn（BSD-3-Clause）、pydantic-settings（MIT）、pydantic-core（MIT）、
aiosqlite（MIT）、bcrypt（Apache-2.0）、PyJWT（MIT）、email-validator、
python-multipart 等，均为宽松式（permissive）许可证，与 MIT 再分发兼容；按项目
「关于」清单口径不展开传递依赖，完整锁定版本见 `uv.lock`。

开发依赖（`[project.optional-dependencies].dev`，**不随 wheel 分发到最终用户**）：
`pytest`（MIT）、`pytest-asyncio`（Apache-2.0）、`httpx`（BSD-3-Clause）。三者
统一声明在 `dev` extra 中（同时进入「关于」面板的 `dev` 清单），不再在
`[dependency-groups]` 重复声明。

文档构建依赖（仅构建帮助站点时使用，不分发）：`sphinx`（BSD-2-Clause）、
`myst-parser`（MIT）、`sphinx-immaterial`（MIT）；构建后端 `hatchling`（MIT）。

### 2.1 许可证合规口径（运行时 vs 开发依赖）

- **随包分发范围**：wheel 仅包含 pymud 自身代码、随包资源（前端产物/字体/帮助站点）
  与上述 Python 直接/传递运行时依赖；开发依赖与文档构建工具不进入 wheel。
- **运行时依赖**：MIT / BSD-3-Clause / Apache-2.0 / PSF-2.0 等宽松式许可证与 MIT
  主许可兼容；按其条款随仓库保留版权与许可声明，本节表格即对应记录。
- **开发依赖（pytest / pytest-asyncio / httpx 等）**：按标准许可证管理规定，
  未随发行包分发的开发工具不要求在随包 NOTICE 中列出（也不要求在 wheel 中附带其
  完整许可文本）；本文件与「关于」面板仍保留其名称/版本/许可证，作为源码仓库与
  开发环境的审计记录。若将来把开发工具二进制或源码一并打包分发，则须随附对应
  许可证文本；Apache-2.0 组件若含 NOTICE 文件还应保留其 NOTICE。

## 3. 前端依赖（`frontend-web/package.json`，构建进随包静态产物）

运行时依赖以 `frontend-web/dist/dep-info.json` 为准（27 项，26 项 MIT + 1 项
Apache-2.0，均为宽松式许可证）：

- **MIT**：Vue 3、Vue Router、Pinia、Element Plus、CodeMirror 6 及官方 language
  packages、`ansi_up`、`autoprefixer`、`postcss`、`tailwindcss` 等
- **Apache-2.0**：TypeScript（仅开发/构建期；运行时产物不含其代码）
- 其余直接/间接开发依赖（Vite、Vitest、vue-tsc、happy-dom、`@vue/test-utils`、
  esbuild 等）与 `package-lock.json` 中 311 个包的许可证以 lockfile 与
  `dep-info.json` 为准：MIT 281、ISC 13、Apache-2.0 5、BlueOak-1.0.0 5、
  BSD-2-Clause 3、BSD-3-Clause 2、CC-BY-4.0 1（`caniuse-lite` 数据），均为宽松式
  且不构成对 MIT 主许可的冲突。

## 4. 开发工具与随包帮助站点资产

| 组件 | 位置 | 许可证 | 是否随 wheel 分发 | 备注 |
|---|---|---|---|---|
| Playwright Core | `docs/help/tools/package.json` | Apache-2.0 | 否 | 帮助文档截图生成脚本；`node_modules` 不入库 |
| Sphinx / MyST / Sphinx-Immaterial（Python 工具） | `docs/help/requirements.txt` | BSD-2-Clause / MIT / MIT | 否（仅构建期） | 用于生成帮助站点 |
| hatchling | `[build-system]` | MIT | 否（仅构建期） | 构建后端 |
| 帮助站点静态产物（生成物） | `pymud/_data/help/**`（由 `hatch_build.py` 构建并打入 wheel） | 见下 | **是** | 含 Sphinx 生成的 `basic.css` / `documentation_options.js` / `base-stemmer.js` / `english-stemmer.js` / `language_data.js`（BSD-2-Clause）、Sphinx-Immaterial 主题 CSS/JS（MIT）、Font Awesome Free 内联 SVG 图标（Icons CC BY 4.0、Code MIT）及本项目文档内容；**不随包任何字体文件**（主题 `font` 选项已关闭，由系统字体回退栈渲染） |

说明：随包分发的帮助站点静态文件中保留了 Sphinx / Sphinx-Immaterial 生成的版权与许可证注释（含 Font Awesome Free 的许可声明）；上表为摘要说明。若未来调整主题或替换字体/图标资产，需同步更新本表与随包许可文本。

## 5. 审计结论与待办

1. 本项目自 0.27 起主许可为 **MIT**；旧版（≤0.26 / 0.22.x）为 GPL-3.0-or-later，
   详见 `LICENSE` 的授权变更说明。
2. 所有随包分发的第三方资产（字体 OFL-1.1、Ghostty WASM MIT、前端依赖宽松式）
   均与 MIT 兼容，且各自的版权/许可声明已随仓库保留在对应 NOTICE 文件中：
   - `fonts/NOTICE.md`
   - `fonts/OFL-1.1.txt`
   - `frontend-web/vendor/NOTICE.md`
3. `app-framework`（同仓库 `app-framework/`）已补充 MIT 许可：新增 `app-framework/LICENSE`，
   `pyproject.toml` 声明 `license = "MIT"` 与 `license-files = ["LICENSE"]`；随 0.27 发行包
   内联分发时授权链完整。
4. 未发现 GPL/AGPL 或非宽松式代码被引入 pymud 运行时。
5. 开发/测试依赖（pytest / pytest-asyncio / httpx）不进入 wheel；运行时依赖均与本项目 MIT 授权兼容。构建期生成的帮助站点包含主题静态资产，已在本文件第 4 节按「是否随 wheel 分发」单独列出。

// 浏览器全屏（Fullscreen API）的跨平台兼容封装。
//
// 覆盖标准与旧前缀：
//   · 标准：`requestFullscreen / exitFullscreen / fullscreenElement / fullscreenEnabled`
//     （Chrome / Edge / Firefox / 新版 Safari）；
//   · WebKit：`webkitRequestFullscreen / webkitExitFullscreen / webkitFullscreenElement / webkitFullscreenEnabled`
//     （旧版桌面 Safari / iPadOS）；
//   · Firefox 旧前缀：`mozRequestFullScreen / mozCancelFullScreen / mozFullScreenElement / mozFullScreenEnabled`；
//   · IE / 旧 Edge：`msRequestFullscreen / msExitFullscreen / msFullscreenElement / msFullscreenEnabled`。
//
// ⚠️ 已知平台限制（无法由网页绕过）：
//   · iPhone Safari 不支持对任意网页元素进入全屏（只允许 `<video>` 全屏）→ 返回 `unsupported`；
//   · iframe 内嵌页面需 allowfullscreen / allow="fullscreen"，否则 `fullscreenEnabled=false`
//     或 request 被拒 → 返回 `unsupported` / `rejected`；
//   · 浏览器要求调用发生在用户手势内（点击菜单的同步回调里）→ Home.vue 直接在点击处理里调用。

const REQUEST_METHODS = [
  'requestFullscreen',
  'webkitRequestFullscreen',
  'mozRequestFullScreen',
  'msRequestFullscreen',
]

const EXIT_METHODS = [
  'exitFullscreen',
  'webkitExitFullscreen',
  'mozCancelFullScreen',
  'msExitFullscreen',
]

const ELEMENT_KEYS = [
  'fullscreenElement',
  'webkitFullscreenElement',
  'mozFullScreenElement',
  'msFullscreenElement',
]

const ENABLED_KEYS = [
  'fullscreenEnabled',
  'webkitFullscreenEnabled',
  'mozFullScreenEnabled',
  'msFullscreenEnabled',
]

const CHANGE_EVENTS = [
  'fullscreenchange',
  'webkitfullscreenchange',
  'mozfullscreenchange',
  'MSFullscreenChange',
]

/** 当前全屏元素（各前缀；`null` = 不在全屏）。 */
export function fullscreenElement() {
  if (typeof document === 'undefined') return null
  for (const key of ELEMENT_KEYS) {
    const el = document[key]
    if (el) return el
  }
  return null
}

/** 当前是否处于全屏。 */
export function isFullscreen() {
  return fullscreenElement() !== null
}

/**
 * 当前浏览器 / 环境是否允许对网页元素进入全屏。
 *
 * 同时检查 `*FullscreenEnabled`（iframe 权限、平台策略）与方法存在性。
 */
export function fullscreenSupported() {
  if (typeof document === 'undefined') return false
  for (const key of ENABLED_KEYS) {
    if (key in document && document[key] === false) return false
  }
  const root = document.documentElement
  if (!root) return false
  return REQUEST_METHODS.some((key) => typeof root[key] === 'function')
}

/** 发起全屏请求（失败返回 `{ ok:false, reason, error? }`，不抛）。 */
export function requestFullscreen(element) {
  if (typeof document === 'undefined') {
    return Promise.resolve({ ok: false, reason: 'unsupported' })
  }
  for (const key of ENABLED_KEYS) {
    if (key in document && document[key] === false) {
      return Promise.resolve({ ok: false, reason: 'unsupported' })
    }
  }
  const target = element ?? document.documentElement
  if (!target) return Promise.resolve({ ok: false, reason: 'unsupported' })
  const method = REQUEST_METHODS.find((key) => typeof target[key] === 'function')
  if (!method) return Promise.resolve({ ok: false, reason: 'unsupported' })
  try {
    const result = target[method]()
    return Promise.resolve(result).then(
      () => ({ ok: true }),
      (error) => ({ ok: false, reason: 'rejected', error }),
    )
  } catch (error) {
    return Promise.resolve({ ok: false, reason: 'rejected', error })
  }
}

/** 退出全屏（失败返回 `{ ok:false, reason, error? }`，不抛）。 */
export function exitFullscreen() {
  if (typeof document === 'undefined') {
    return Promise.resolve({ ok: false, reason: 'unsupported' })
  }
  const method = EXIT_METHODS.find((key) => typeof document[key] === 'function')
  if (!method) return Promise.resolve({ ok: false, reason: 'unsupported' })
  try {
    const result = document[method]()
    return Promise.resolve(result).then(
      () => ({ ok: true }),
      (error) => ({ ok: false, reason: 'rejected', error }),
    )
  } catch (error) {
    return Promise.resolve({ ok: false, reason: 'rejected', error })
  }
}

/**
 * 切换全屏（已全屏则退出，否则请求全屏）。
 *
 * @returns `{ ok:true, active }` 或 `{ ok:false, reason, error? }`
 */
export function toggleFullscreen(element) {
  if (isFullscreen()) {
    return exitFullscreen().then((result) =>
      result.ok ? { ok: true, active: false } : result,
    )
  }
  return requestFullscreen(element).then((result) =>
    result.ok ? { ok: true, active: true } : result,
  )
}

/**
 * 订阅全屏变化（各前缀事件）；返回取消订阅函数。
 *
 * 浏览器只派发自己支持的那个事件名；全部监听并让回调幂等同步状态。
 */
export function onFullscreenChange(handler) {
  if (typeof document === 'undefined' || typeof handler !== 'function') return () => {}
  const listener = () => handler()
  for (const name of CHANGE_EVENTS) document.addEventListener(name, listener)
  return () => {
    for (const name of CHANGE_EVENTS) document.removeEventListener(name, listener)
  }
}

/** 把全屏失败结果转成给用户看的提示文案。 */
export function fullscreenErrorMessage(result) {
  if (result?.reason === 'unsupported') {
    return '当前浏览器不支持网页全屏（iPhone Safari 等移动端浏览器可能仅支持视频全屏）'
  }
  if (result?.reason === 'rejected') {
    const detail = result?.error?.message ? `：${result.error.message}` : ''
    return `浏览器拒绝了全屏请求（可能未由用户手势触发，或页面受 iframe 权限限制）${detail}`
  }
  return `全屏操作失败${result?.reason ? `（${result.reason}）` : ''}`
}

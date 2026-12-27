// 服务端会话列表：GET /api/v1/pymud/session（后端 PyMudProvider，与 POST 同路径）。
// 早前这里打的是 /api/v1/sessions —— 后端没有该路由（404），且按 {id, label} 解析，
// 而后端实际返回 {name, connected}，等于一直是没人调用的死代码。
import { fetchJSON } from './client.js'

/**
 * 拉取服务端当前拥有的会话列表，归一为 store 用的 {id, label, connected, ignore}。
 *
 * 不传 auth:false：该端点有 get_current_user 依赖，走 client.js 默认的 token 注入与 401 刷新。
 *
 * 失败返回 **null** 而不是 [] —— 下游 setServerSessions 会裁剪列表，
 * 若把「请求失败」当成「服务端没有会话」，一次网络抖动就会清空整个『订阅会话』菜单。
 */
export async function fetchSessions() {
  try {
    const data = await fetchJSON('/api/v1/pymud/session')
    if (!Array.isArray(data)) return []
    return data
      .map((s) => {
        const id = s && (s.id || s.name)
        if (!id) return null
        return {
          id,
          label: s.label || id,
          connected: !!s.connected,
          ignore: !!s.ignore,
        }
      })
      .filter(Boolean)
  } catch (e) {
    console.warn('服务端会话列表不可用：', e?.message || e)
    return null
  }
}

export async function fetchSessionParams(name) {
  if (!name) return null
  try {
    return await fetchJSON(`/api/v1/session/${encodeURIComponent(name)}/params`)
  } catch (e) {
    console.warn('会话参数不可用：', e?.message || e)
    return null
  }
}

/**
 * 拉取单个会话的连接状态：GET /api/v1/session/{name}/connected。
 *
 * 失败返回 **null** 而不是 false —— null 表示「不知道」，
 * 调用方据此保持旧状态；false 是「确实断开」的权威结论。
 */
export async function fetchSessionConnected(name) {
  if (!name) return null
  try {
    const data = await fetchJSON(`/api/v1/session/${encodeURIComponent(name)}/connected`)
    return typeof data === 'boolean' ? data : null
  } catch (e) {
    console.warn('会话连接状态不可用：', e?.message || e)
    return null
  }
}

/** 拉取会话指定触发器的当前状态；触发器已移除或请求失败时返回 null。 */
export async function fetchSessionTriggers(name, ids) {
  if (!name || !Array.isArray(ids) || ids.length === 0) return null
  try {
    const query = ids.map((id) => `id=${encodeURIComponent(id)}`).join('&')
    return await fetchJSON(`/api/v1/session/${encodeURIComponent(name)}/triggers?${query}`)
  } catch (e) {
    console.warn('会话触发器状态不可用：', e?.message || e)
    return null
  }
}

/**
 * 触发器测试：POST /api/v1/session/{name}/trigger_test。
 * body = { mode: 'show'|'test'|'echo', text }；成功时信封 data 为 null ——
 * 命中结果不走 HTTP 响应，走 WebSocket 的 session_view 推送。
 *
 * 失败**不吞异常**（与 fetchSessionParams 的「吞掉返回 null」不同）：错误要冒给
 * 浮窗组件，由它提示用户。会话名为空直接返回 null，不发请求。
 */
export async function triggerSessionTest(name, mode, text) {
  if (!name) return null
  return await fetchJSON(`/api/v1/session/${encodeURIComponent(name)}/trigger_test`, {
    method: 'POST',
    body: { mode, text },
  })
}

/**
 * 正则匹配测试：POST /api/v1/pymud/regex_test。
 * body = { pattern, text, ignore_case }；返回 { matched, error, matched_text, start, end, groups }。
 *
 * 判定**在后端做**（Python re）：前端 JS 的 RegExp 与 Python re 硬性不兼容
 * ——(?P<name>...) 命名组与 (?i)/(?s)/(?m) 内联标志在 JS 里直接抛语法错误，
 * 而 (?i) 在 MUD 触发器里是常用写法。
 *
 * 失败**不吞异常**（同 triggerSessionTest）：错误冒给浮窗组件提示用户。
 */
export async function regexTest(pattern, text, ignoreCase = false) {
  return await fetchJSON('/api/v1/pymud/regex_test', {
    method: 'POST',
    body: { pattern, text, ignore_case: !!ignoreCase },
  })
}

export async function fetchPresetSessions() {
  try {
    const data = await fetchJSON('/api/v1/pymud/preset/sessions')
    return data && typeof data === 'object' ? data : {}
  } catch (e) {
    console.warn('预设会话不可用：', e?.message || e)
    return {}
  }
}

/**
 * 世界菜单的网络列表：GET /api/v1/pymud/preset/iplist。
 *
 * 后端返回 `{ ip_list: [...], proxy_list: [{name, url}], multiport }`，这里归一成
 * `{ ipList, proxyList, multiport }` —— proxy_list 的 name 是显示名（proxies 的键），
 * url 是实际代理地址（proxies 的值）；multiport 是**出口选择总开关**
 * （`Settings.network.multiport`），关时世界菜单不展开「本地地址 / 代理服务器」。
 *
 * 失败返回空列表：网络列表只是四级菜单的候选项，拿不到就显示空的分组，
 * 不该把整个世界菜单清空。
 */
export async function fetchNetworkLists() {
  try {
    const data = await fetchJSON('/api/v1/pymud/preset/iplist')
    const ipList = Array.isArray(data?.ip_list) ? data.ip_list.filter((x) => typeof x === 'string') : []
    const proxyList = Array.isArray(data?.proxy_list)
      ? data.proxy_list
          .filter((p) => p && typeof p.name === 'string' && typeof p.url === 'string')
          .map((p) => ({ name: p.name, url: p.url }))
      : []
    // 缺字段按「不支持多出口」处理：宁可菜单少一项，也不要在不该出现时展开出口选择。
    const multiport = data?.multiport === true
    return { ipList, proxyList, multiport }
  } catch (e) {
    console.warn('网络列表不可用：', e?.message || e)
    return { ipList: [], proxyList: [], multiport: false }
  }
}

/**
 * 预设服务器列表：GET /api/v1/pymud/preset/servers。
 *
 * 后端返回 `{ 显示名: {host, port, encoding, encoding_errors} }`，这里摊平成数组
 * 并把字典键（显示名 / MudServerName）补成 name 字段，供「创建新会话…」弹窗下拉用。
 */
export async function fetchPresetServers() {
  try {
    const data = await fetchJSON('/api/v1/pymud/preset/servers')
    if (!data || typeof data !== 'object') return []
    return Object.entries(data).map(([name, server]) => ({
      name,
      host: server?.host ?? '',
      port: server?.port ?? 5555,
      encoding: server?.encoding ?? 'utf-8',
      encoding_errors: server?.encoding_errors ?? 'ignore',
    }))
  } catch (e) {
    console.warn('预设服务器不可用：', e?.message || e)
    return []
  }
}

/**
 * 按「世界菜单 → server → char」创建会话：POST /api/v1/pymud/session。
 * group = 上级 server 名，name = 本级 char 名（与后端 SessionCreateByConfigModel 同义）。
 * network 可选：世界菜单点四级（网络项）时带上 {kind, local_addr|proxy, address_index}。
 * 失败不吞异常——由调用方决定是弹提示还是回落，交由 UI 层处理。
 */
export async function createSession(group, name, network = null) {
  return fetchJSON('/api/v1/pymud/session', {
    method: 'POST',
    body: network ? { group, name, ...network } : { group, name },
  })
}

/**
 * 按输入参数创建会话（「创建新会话…」弹窗）：POST /api/v1/pymud/session。
 * body 用后端的 SessionCreateByInputModel：name / host / port / encoding /
 * encoding_error + 地址三项（address_index / local_addr / proxy）。
 */
export async function createSessionByInput(payload) {
  return fetchJSON('/api/v1/pymud/session', {
    method: 'POST',
    body: payload,
  })
}


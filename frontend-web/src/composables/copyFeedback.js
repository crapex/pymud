import { ElMessage } from 'element-plus'
import { useClipboardStore } from '../stores/clipboard.js'
import { useMudSocket } from './useMudSocket.js'
import { canSyncCopy } from '../utils/copySync.js'

/**
 * 复制后的统一提示。菜单、快捷键、右键菜单共用这一条路径，
 * 四类结果（无选区 / 剪贴板失败 / ansi 空 / 成功）文案只在这里维护。
 *
 * 成功时把复制到的内容记进 clipboard store —— 触发器测试窗口用它预填，
 * 并在窗口打开期间跟随新的复制内容替换；若调用方给出 sessionId（实时会话，
 * 回放页没有），同时经 WS 上行帧上报后端写入系统变量 `%copy`（超限不传）。
 *
 * **三种口径**（M5 S5.3）：
 *   · `text` —— 纯文本（引擎 formatter 的 PLAIN，不含任何 ANSI）；
 *   · `ansi` —— **源 raw**（选区覆盖的整条消息的服务端原文，逐字节原样）；
 *   · `vt`   —— 引擎 formatter 的 VT 序列（屏幕重建，带 SGR 样式）。
 */
export async function copyWithFeedback(kind, api, options = {}) {
  if (!api) {
    ElMessage.warning?.('当前会话终端不可用')
    return
  }
  const result = await runCopy(kind, api)
  if (result?.reason === 'no-selection') {
    ElMessage.warning?.('请先选中内容（终端或上半屏历史）')
    return
  }
  if (result?.reason === 'clipboard') {
    ElMessage.error('复制失败')
    return
  }
  if (result?.reason === 'unsupported-vt') {
    ElMessage.info?.('跨分屏选区不支持复制 VT 序列')
    return
  }
  if (kind === 'ansi') {
    if (result?.chars > 0) {
      ElMessage.success(`已复制 ${result.chars} 个字符（${result.messages} 条消息）`)
      recordCopy('ansi', result.text, options.sessionId)
    } else {
      ElMessage.info?.('所选内容没有可复制的原始数据')
    }
    return
  }
  if (kind === 'vt') {
    if (result?.chars > 0) {
      ElMessage.success(`已复制 ${result.chars} 个字符（VT 序列）`)
      recordCopy('vt', result.text, options.sessionId)
    } else {
      ElMessage.info?.('所选内容没有可复制的 VT 序列')
    }
    return
  }
  ElMessage.success(`已复制 ${result?.chars ?? 0} 个字符`)
  recordCopy('text', result?.text, options.sessionId)
}

/** 按口径调终端的复制 API。 */
async function runCopy(kind, api) {
  if (kind === 'ansi') return api.copyANSI()
  if (kind === 'vt') return api.copyVT()
  return api.copyText()
}

/** 把复制内容写进 clipboard store，并在有 sessionId 时原样上报后端 `%copy`。 */
function recordCopy(kind, text, sessionId) {
  const content = String(text ?? '')
  if (!content) return
  try {
    useClipboardStore().record(kind, content)
  } catch {
    // 没有 active pinia（如独立测试环境）时不影响复制主流程。
  }
  if (!sessionId || !canSyncCopy(content)) return
  try {
    useMudSocket().sendCopy(sessionId, kind, content)
  } catch (error) {
    // 上报失败不影响本地复制；例如 WS 未就绪或无 active pinia。
    console.warn('上报复制内容到后端失败：', error)
  }
}

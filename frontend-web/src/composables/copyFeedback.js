import { ElMessage } from 'element-plus'
import { useClipboardStore } from '../stores/clipboard.js'

/**
 * 复制后的统一提示。菜单、快捷键、右键菜单共用这一条路径，
 * 四类结果（无选区 / 剪贴板失败 / ansi 空 / 成功）文案只在这里维护。
 *
 * 成功时把复制到的内容记进 clipboard store —— 触发器测试窗口用它预填，
 * 并在窗口打开期间跟随新的复制内容替换。
 */
export async function copyWithFeedback(kind, api) {
  if (!api) {
    ElMessage.warning?.('当前会话终端不可用')
    return
  }
  const result = kind === 'ansi' ? await api.copyANSI() : await api.copyText()
  if (result?.reason === 'no-selection') {
    ElMessage.warning?.('请先选中内容（终端或上半屏历史）')
    return
  }
  if (result?.reason === 'clipboard') {
    ElMessage.error('复制失败')
    return
  }
  if (kind === 'ansi') {
    if (result?.chars > 0) {
      ElMessage.success(`已复制 ${result.chars} 个字符（${result.messages} 条消息）`)
      recordCopy('ansi', result.text)
    } else {
      ElMessage.info?.('所选内容没有可复制的原始数据')
    }
  } else {
    ElMessage.success(`已复制 ${result?.chars ?? 0} 个字符`)
    recordCopy('text', result?.text)
  }
}

/** 把复制内容写进 clipboard store（pinia 未激活时静默跳过）。 */
function recordCopy(kind, text) {
  const content = String(text ?? '')
  if (!content) return
  try {
    useClipboardStore().record(kind, content)
  } catch {
    // 没有 active pinia（如独立测试环境）时不影响复制主流程。
  }
}

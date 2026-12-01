import { ElMessage } from 'element-plus'

/**
 * 复制后的统一提示。菜单、快捷键、右键菜单共用这一条路径，
 * 四类结果（无选区 / 剪贴板失败 / ansi 空 / 成功）文案只在这里维护。
 */
export async function copyWithFeedback(kind, api) {
  if (!api) {
    ElMessage.warning?.('当前会话终端不可用')
    return
  }
  const result = kind === 'ansi' ? await api.copyANSI() : await api.copyText()
  if (result?.reason === 'no-selection') {
    ElMessage.warning?.('请先在终端中选中内容')
    return
  }
  if (result?.reason === 'clipboard') {
    ElMessage.error('复制失败')
    return
  }
  if (kind === 'ansi') {
    if (result?.chars > 0) ElMessage.success(`已复制 ${result.chars} 个字符（${result.messages} 条消息）`)
    else ElMessage.info?.('所选内容没有可复制的原始数据')
  } else {
    ElMessage.success(`已复制 ${result?.chars ?? 0} 个字符`)
  }
}

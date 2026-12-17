import { computed, onBeforeUnmount, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useConfigStore } from '../stores/config.js'
import { useSessionStore } from '../stores/session.js'
import { useMudSocket } from './useMudSocket.js'
import { directionLayout } from '../utils/directionLayout.js'
import { parseChord, chordFromEvent, chordKey, isAllowedKey, isPadNumpadCode } from '../utils/keyChord.js'
import { resolvePadNumpadCommand } from '../utils/padKeyMap.js'
import { buildReservedChordKeys } from '../utils/keyChordReserved.js'
import { isMac } from '../utils/shortcuts.js'

function isEditableTarget(target) {
  if (!target || !(target instanceof Element)) return false
  // 弹窗内不抢键（弹窗自己处理 Esc/Enter 等）。
  if (target.closest('.el-dialog, [role="dialog"]')) return true
  // contentEditable 富文本编辑器不抢；普通 input/textarea 不跳过，
  // 因为白名单只有 F 键/小键盘，不会影响文字输入。
  if (target.isContentEditable) return true
  return false
}

function directionSignature(directions) {
  return Array.isArray(directions) ? directions.filter((d) => typeof d === 'string').join(',') : ''
}

export function buildKeyBindingLookup({ bindings, padNumpad, directions, mac }) {
  const reserved = buildReservedChordKeys({ mac })
  const lookup = new Map()
  const conflicts = []
  const padEnabled = !!padNumpad?.enabled
  const padHub = padNumpad?.hub !== false
  const regions = directionLayout(Array.isArray(directions) ? directions : [])

  // Static bindings
  for (const item of Array.isArray(bindings) ? bindings : []) {
    if (!item || item.enabled === false) continue
    const chord = parseChord(String(item.keys || ''), { mac })
    if (!chord) {
      conflicts.push({ keys: item.keys, reason: 'invalid' })
      continue
    }
    const command = String(item.command ?? '').trim()
    if (!command) {
      conflicts.push({ keys: item.keys, reason: 'empty' })
      continue
    }
    const key = chordKey(chord)
    const reservedHit = reserved.has(key)
    if (reservedHit) {
      conflicts.push({ keys: item.keys, reason: 'reserved' })
      continue
    }
    // pad_numpad.enabled 只占用数字区 Numpad0-9；运算键/Enter/Decimal 不受影响。
    if (padEnabled && isPadNumpadCode(chord.code)) {
      conflicts.push({ keys: item.keys, reason: 'pad_numpad' })
      continue
    }
    if (lookup.has(key)) {
      conflicts.push({ keys: item.keys, reason: 'duplicate' })
      continue
    }
    lookup.set(key, { command, source: 'binding', repeat: !!item.repeat })
  }

  // Dynamic pad numpad mapping (enabled only)
  const padLookup = new Map()
  if (padEnabled) {
    const codes = ['Numpad0','Numpad1','Numpad2','Numpad3','Numpad4','Numpad5','Numpad6','Numpad7','Numpad8','Numpad9']
    const mods = [
      { ctrl:false, shift:false, alt:false, meta:false },
      { ctrl:false, shift:true,  alt:false, meta:false },
      { ctrl:false, shift:false, alt:true,  meta:false },
    ]
    for (const code of codes) {
      for (const m of mods) {
        const chord = { code, ...m }
        const command = resolvePadNumpadCommand(chord, regions, { hub: padHub })
        if (!command) continue
        const key = chordKey(chord)
        padLookup.set(key, { command, source: 'pad_numpad' })
      }
    }
  }

  return { lookup, padLookup, conflicts }
}

export function useKeyBindings() {
  const config = useConfigStore()
  const sessionStore = useSessionStore()
  const { sendCommand } = useMudSocket()

  let lastWarnSig = ''

  const activeDirections = computed(() => {
    const sid = sessionStore.activeSessionId
    const session = sid ? sessionStore.eachSession[sid] : null
    return Array.isArray(session?.directions) ? session.directions : []
  })

  const state = computed(() => {
    const mac = isMac()
    return buildKeyBindingLookup({
      bindings: config.keyBindings,
      padNumpad: config.padNumpadConfig,
      directions: activeDirections.value,
      mac,
    })
  })

  function warnConflicts(conflicts) {
    if (!conflicts.length) return
    const sig = JSON.stringify(conflicts)
    if (sig === lastWarnSig) return
    lastWarnSig = sig
    const lines = conflicts.slice(0, 4).map((c) => {
      if (c.reason === 'pad_numpad') return `${c.keys}：小键盘已用于方向盘映射`
      if (c.reason === 'reserved') return `${c.keys}：与系统/应用快捷键冲突`
      if (c.reason === 'duplicate') return `${c.keys}：重复绑定`
      if (c.reason === 'empty') return `${c.keys}：命令为空`
      return `${c.keys}：按键无效`
    })
    ElMessage.warning(`按键绑定已禁用：${lines.join('；')}`)
  }

  watch(state, (v) => warnConflicts(v.conflicts), { immediate: true })

  function onKeydown(event) {
    if (!event || event.isComposing) return
    if (event.defaultPrevented) return
    if (isEditableTarget(event.target)) return
    const chord = chordFromEvent(event)
    if (!chord || !isAllowedKey(chord.code)) return
    const key = chordKey(chord)
    const { lookup, padLookup } = state.value
    const sid = sessionStore.activeSessionId

    // Pad numpad arbitration: when enabled, numpad digit zone is handled by pad mapping only.
    if (config.padNumpadConfig.enabled && isPadNumpadCode(chord.code)) {
      const hit = padLookup.get(key)
      if (!hit) return          // 方向盘无目标 → 放行（不吞键）
      if (event.repeat) return  // 长按不连发
      if (!sid) return          // 无活动会话 → 放行
      event.preventDefault()
      event.stopPropagation()
      sendCommand(sid, hit.command)
      return
    }

    const hit = lookup.get(key)
    if (!hit) return
    if (event.repeat && !hit.repeat) return
    if (!sid) return            // 无活动会话 → 放行
    event.preventDefault()
    event.stopPropagation()
    sendCommand(sid, hit.command)
  }

  window.addEventListener('keydown', onKeydown, true)
  onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown, true))

  return { state }
}

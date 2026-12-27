<script setup>
// 方向 Pad：SVG 罗盘 + enter/out 底栏 + 更多方向下拉。
// 只负责渲染与点击发命令；几何由 padGeometry 纯函数算，S5 负责挂载与传入 rect。
import { computed } from 'vue'
import { useSessionStore } from '../stores/session.js'
import { useConfigStore } from '../stores/config.js'
import { useMudSocket } from '../composables/useMudSocket.js'
import { splitDirectionTokens } from '../utils/directionTokens.js'
import { directionLayout } from '../utils/directionLayout.js'
import {
  FULL_NAMES,
  PAD_BAR_HEIGHT_RATIO,
  fullNameOf,
  padLabelFontSize,
  padBarMetrics,
} from '../utils/directionConst.js'
import { termFontSize } from '../termFont.js'
import DirectionPadMore from './DirectionPadMore.vue'

const props = defineProps({
  sessionId: { type: String, default: '' },
  // 测试用：直接注入方向数组；不传则从 store 取
  directions: { type: Array, default: null },
  // 测试用：直接注入几何结果；生产路径由 TerminalPane 注入
  geometry: { type: Object, default: null },
})

const sessionStore = useSessionStore()
const configStore = useConfigStore()
const { sendCommand } = useMudSocket()

const targetSessionId = computed(() => props.sessionId || sessionStore.activeSessionId || '')

const rawDirections = computed(() => {
  if (Array.isArray(props.directions)) return props.directions
  const id = targetSessionId.value
  const session = id ? sessionStore.eachSession[id] : null
  return Array.isArray(session?.directions) ? session.directions : []
})

const split = computed(() => splitDirectionTokens(rawDirections.value))
const standardCodes = computed(() => split.value.standard)
const extraCodes = computed(() => split.value.extra)

// 进入罗盘的标准方向：排除 enter/out（走底栏）；u/d 由 directionLayout 放进中心轮毂。
const compassCodes = computed(() =>
  standardCodes.value.filter((c) => c !== 'enter' && c !== 'out'),
)

const regions = computed(() => directionLayout(compassCodes.value))

const hasEnter = computed(() => standardCodes.value.includes('enter'))
const hasOut = computed(() => standardCodes.value.includes('out'))
const hasBar = computed(() => hasEnter.value || hasOut.value || extraCodes.value.length > 0)

const geom = computed(() => {
  if (props.geometry && typeof props.geometry === 'object') return props.geometry
  // 生产路径永远由 TerminalPane 注入 geometry；无 rect 时不自算，直接隐藏。
  return { visible: false, diameter: 0, right: 0, bottom: 0 }
})

const visible = computed(() => !!geom.value?.visible)
const diameter = computed(() => Number(geom.value?.diameter) || 0)

// 视觉字号 = 真实 px：D < 默认盘径时按 D/160 比例缩小（下限 10px），
// D > 默认盘径时沿用原 D×0.075 放大（上限 16px）；环标签与底栏共用同一字号。
const labelFontSize = computed(() => padLabelFontSize(diameter.value, termFontSize.value))

// enter/out 底栏高度 = 四环全满时单环径向厚度 = R / 4 = D / 8。
const barHeight = computed(() => (hasBar.value ? diameter.value * PAD_BAR_HEIGHT_RATIO : 0))

// 底栏最多三个按钮（enter / out / ▾）：基准列宽扣除两处 gap；▾ 可压缩至 moreMin。
const barMetrics = computed(() => padBarMetrics(diameter.value, labelFontSize.value))

// CSS 变量统一按 3 位小数输出，避免无意义的浮点尾数进 DOM。
function cssPx(value) {
  return `${Number(Number(value).toFixed(3))}px`
}

const rootStyle = computed(() => ({
  position: 'absolute',
  right: `${Number(geom.value?.right) || 0}px`,
  bottom: `${Number(geom.value?.bottom) || 0}px`,
  width: `${diameter.value}px`,
  '--pymud-pad-bar-height': cssPx(barHeight.value),
  '--pymud-pad-label-font-size': cssPx(labelFontSize.value),
  '--pymud-pad-bar-gap': cssPx(barMetrics.value.gap),
  '--pymud-pad-col-base': cssPx(barMetrics.value.columnBase),
  '--pymud-pad-more-min': cssPx(barMetrics.value.moreMin),
}))

// 标签绝对定位在盘上；角宽不足时沿半径旋转，避免相邻文字压叠（docs §5.3）。
function labelStyle(r) {
  const ratio = r.labelRatio || { x: 0, y: 0 }
  let rotate = 0
  if (!r.isHub && Number.isFinite(r.bearing) && diameter.value > 0) {
    const midRadius = Math.hypot(ratio.x, ratio.y) * (diameter.value / 2)
    const arc = (((r.a1 - r.a0) * Math.PI) / 180) * midRadius
    const textWidth = String(r.code).length * labelFontSize.value * 0.62
    if (arc < textWidth) rotate = r.bearing - 90
  }
  return {
    left: `${50 + ratio.x * 50}%`,
    top: `${50 + ratio.y * 50}%`,
    transform: `translate(-50%, -50%) rotate(${rotate}deg)`,
    fontSize: `${labelFontSize.value}px`,
    pointerEvents: 'none',
  }
}

function onDirectionClick(code) {
  if (!targetSessionId.value || !code) return
  // 绘制/标签用简称，点击统一发送全称（enter/out 无独立全称，原样发送）。
  sendCommand(targetSessionId.value, FULL_NAMES[code] || code)
}
</script>

<template>
  <div
    v-if="visible"
    class="direction-pad pointer-events-none"
    data-testid="direction-pad"
    :style="rootStyle"
  >
    <div class="direction-pad-dial" :style="{ width: `${diameter}px`, height: `${diameter}px` }">
      <svg
        class="direction-pad-svg pointer-events-auto"
        :width="diameter"
        :height="diameter"
        viewBox="-100 -100 200 200"
        data-testid="direction-pad-svg"
      >
        <path
          v-for="r in regions"
          :key="r.code"
          class="pad-sector pointer-events-auto"
          :d="r.path"
          :data-dir="r.code"
          :data-testid="`pad-sector-${r.code}`"
          :title="fullNameOf(r.code)"
          @click="onDirectionClick(r.code)"
        />
      </svg>
      <span
        v-for="r in regions"
        :key="`label-${r.code}`"
        class="pad-label"
        :style="labelStyle(r)"
        :data-testid="`pad-label-${r.code}`"
        :title="fullNameOf(r.code)"
      >{{ r.code }}<span v-if="r.levelMark" class="pad-level-mark">{{ r.levelMark }}</span></span>
    </div>

    <div
      v-if="hasBar"
      class="direction-pad-bar pointer-events-auto"
      data-testid="direction-pad-bar"
    >
      <button
        v-if="hasEnter"
        type="button"
        class="pad-action pointer-events-auto"
        data-testid="pad-enter"
        title="enter"
        @click="onDirectionClick('enter')"
      >
        enter
      </button>
      <button
        v-if="hasOut"
        type="button"
        class="pad-action pointer-events-auto"
        data-testid="pad-out"
        title="out"
        @click="onDirectionClick('out')"
      >
        out
      </button>
      <DirectionPadMore :session-id="targetSessionId" :items="extraCodes" />
    </div>
  </div>
</template>

<style scoped>
.direction-pad {
  z-index: 10;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0; /* 底栏紧贴盘底：高度由 --pymud-pad-bar-height 按盘径 D/8 动态给出 */
  user-select: none;
}
.direction-pad-dial {
  position: relative;
}
.direction-pad-svg {
  display: block;
}
.pad-sector {
  fill: rgba(70, 70, 70, 0.72);
  stroke: #8a8a8a;
  stroke-width: 1;
  cursor: pointer;
}
.pad-sector:hover {
  fill: rgba(120, 150, 200, 0.85);
  stroke: #cfd8ff;
}
.pad-label {
  position: absolute;
  color: var(--pymud-ui-fg);
  font-family: var(--pymud-ui-font-family, system-ui, sans-serif);
  line-height: 1;
  white-space: nowrap;
  pointer-events: none; /* 标签不挡扇区点击 */
}
.pad-level-mark {
  font-size: 0.75em;
  color: var(--pymud-ui-accent);
}
.direction-pad-bar {
  display: flex;
  align-items: center;
  gap: var(--pymud-pad-bar-gap, 4px);
  width: 100%;
  flex-wrap: nowrap;
  /* 极端小盘径下最小内容宽仍超出 D 时：不换行/不滚动，保持单行向右溢出绘制。 */
  overflow: visible;
}
.pad-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  /* 默认占三列基准宽；内容更宽时按内容扩张（不压缩）。 */
  flex: 0 0 auto;
  width: auto;
  min-width: var(--pymud-pad-col-base, 40px);
  height: var(--pymud-pad-bar-height, 22px);
  padding: 0 0.428571em;
  font-size: var(--pymud-pad-label-font-size, var(--pymud-ui-font-size, 14px));
  line-height: 1;
  font-family: var(--pymud-ui-font-family, system-ui, sans-serif);
  color: var(--pymud-ui-fg);
  background: var(--pymud-ui-surface-2);
  border: 1px solid var(--pymud-ui-border);
  border-radius: 3px;
  cursor: pointer;
}
.pad-action:hover {
  background: var(--pymud-ui-surface-2);
  border-color: var(--pymud-ui-accent);
}
</style>

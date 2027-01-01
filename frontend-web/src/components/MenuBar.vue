<script setup>
// 顶栏菜单：世界 / 系统 / 会话 / 视图。
//
// 世界菜单（唯一的「专用分支」顶级菜单）下有两组：
//   1) 预设服务器（建会话）：「连接到远程」「创建新会话...」+ server → char → 网络项 四级；
//   2) 订阅会话（连已有会话）：服务端 GET /api/v1/pymud/session 的会话列表，扁平一层即点即订阅。
// 两组之间用灰字标题 + 细线分隔（组标题不可点，只作分组说明）。
//
// 「创建新会话...」需要登录才能用（创建会话的端点与数据源都带鉴权），
// 所以由父组件通过 canCreateSession 传登录态：false 时整项不渲染。
//
// 其他顶级菜单的 items 由 props.staticMenus[i].items 提供；
// 项里带 children 的（视图 → 显示 / 字体 / 字号 / 布局）再展开一层子菜单，勾选用 checked；
// 带 group 的（系统 → 账号 / 服务）渲染成灰字分组标题。
import { computed, ref } from 'vue'
import { submenuWidthCh } from '../utils/menuLayout.js'

// 只有「世界」菜单的 items 来自 props 而非 staticMenus，必须从通用渲染分支里排除，
// 否则会被重复渲染成两套。
const SPECIAL_KEYS = new Set(['world'])

const props = defineProps({
  staticMenus: { type: Array, default: () => [] },
  presetSessions: { type: Object, default: () => ({}) },
  serverSessions: { type: Array, default: () => [] },
  activeSessionId: { type: String, default: null },
  // 世界菜单三级（网络项）的数据源：本地地址列表 + 代理服务器列表
  ipList: { type: Array, default: () => [] },
  proxyList: { type: Array, default: () => [] },
  // 是否支持多出口选择（Settings.network.multiport）：关时世界菜单不展开
  // 「本地地址 / 代理服务器」三级项（菜单观感；弹窗与后端 API 仍可选出口）。
  // 默认 true —— 没拿到后端配置时保持旧行为（列表为空时本来也不显示）。
  multiport: { type: Boolean, default: true },
  // 能否创建新会话（= 是否已登录到后端）。false 时「创建新会话...」整项隐藏。
  canCreateSession: { type: Boolean, default: false },
})
const emit = defineEmits(['session-pick', 'subscribe-pick', 'refresh-sessions', 'menu-click', 'network-pick'])

// 顶层 open 状态：哪个顶级菜单展开
const openTop = defineModel('openTop', { type: String, default: '' })
// 二层 open 状态：展开的顶级菜单下，哪个 server hover 展开
const openServer = defineModel('openServer', { type: String, default: '' })
// 三层 open 状态：哪个 char hover 展开（键形如 "pkuxkx:newstart"）
const openChar = ref('')
// 三层 open 状态：静态菜单项下的子菜单（如 视图 → 显示 / 字体 / 字号）。
// key 形如 "view:term_font"（顶级菜单 key + 项 key），与世界菜单的二级展开同款思路。
const openSub = ref('')

const worldMenu = computed(() =>
  props.staticMenus.find((m) => m.key === 'world') || {
    key: 'world',
    label: '世界',
    shortcut: 'W',
  }
)

// 把 presetSessions 转成世界菜单的一级 server 项数组
const worldServers = computed(() => {
  const entries = Object.entries(props.presetSessions || {})
  return entries.map(([serverKey, srv]) => {
    const chars = srv && typeof srv.chars === 'object' ? srv.chars : {}
    return {
      key: serverKey,
      label: serverKey,
      chars: Object.entries(chars).map(([name]) => ({ key: name, label: name })),
    }
  })
})

// 三级（网络项）有没有内容：两个列表都空时，char 项不显示展开箭头；
// multiport 关掉（不支持多出口选择）时同样不展开——菜单只到「角色」这一层。
const hasNetworkItems = computed(
  () => props.multiport && (props.ipList.length > 0 || props.proxyList.length > 0)
)

const otherMenus = computed(() => props.staticMenus.filter((m) => !SPECIAL_KEYS.has(m.key)))

function toggleTop(key) {
  openTop.value = openTop.value === key ? '' : key
  openServer.value = ''
  openChar.value = ''
  openSub.value = ''
}

// 已弹出状态下 hover 另一个一级菜单 → 下拉切过去（VS Code 的行为）。
// 没有弹出状态时 hover 不打开：否则鼠标扫过菜单栏就会到处弹出下拉。
function hoverTop(key) {
  if (!openTop.value || openTop.value === key) return
  openTop.value = key
  // 换了一级菜单，二级 server、三级 char 与三级子菜单的展开状态要复位
  openServer.value = ''
  openChar.value = ''
  openSub.value = ''
}

// 鼠标移出整个菜单栏 → 关掉已展开的菜单。
// 挂在根 div 上（不是按钮上）：下拉 ul 是根 div 的后代，鼠标移进下拉不会触发根 div 的 mouseleave。
function closeMenus() {
  openTop.value = ''
  openServer.value = ''
  openChar.value = ''
  openSub.value = ''
}

// 项级子菜单（视图 → 显示/字体/字号）：hover 切换，点父项开合。
function subKey(menuKey, itemKey) {
  return `${menuKey}:${itemKey}`
}

/** 视图子菜单按最长标签撑开（字体名较长，避免折成两三行）。 */
function submenuStyle(children) {
  return { minWidth: `max(11rem, ${submenuWidthCh(children)}ch)` }
}

function hoverSub(menuKey, itemKey) {
  openSub.value = subKey(menuKey, itemKey)
}

function toggleSub(menuKey, itemKey) {
  const key = subKey(menuKey, itemKey)
  openSub.value = openSub.value === key ? '' : key
}

function hoverServer(serverKey) {
  openServer.value = serverKey
}

// 三级展开键：server 名 + char 名（不同 server 下可能有同名 char）
function charKey(serverKey, charName) {
  return `${serverKey}:${charName}`
}

function hoverChar(serverKey, charName) {
  openChar.value = charKey(serverKey, charName)
}

function pickStatic(menuKey, item) {
  if (item.disabled) return
  // keepOpen：连续调节类菜单项（如字号增大/减小）不关闭菜单，方便连点
  if (!item.keepOpen) {
    openTop.value = ''
    openServer.value = ''
    openChar.value = ''
    openSub.value = ''
  }
  emit('menu-click', { menu: menuKey, item: item.key, label: item.label })
}

function pickChar(group, name) {
  openTop.value = ''
  openServer.value = ''
  openChar.value = ''
  emit('session-pick', { group, name })
}

// 三级（网络项）：带着选中的出口地址 / 代理建会话。
// IP 项带 local_addr 与 address_index（列表下标）；代理项带 proxy（后端可直接用的地址）。
function pickNetwork(group, name, network) {
  openTop.value = ''
  openServer.value = ''
  openChar.value = ''
  emit('network-pick', { group, name, network })
}

// 订阅已存在的会话：emit 裸 session_id（不带任何 group 前缀）。
// 后端 _subscribers 的 key 就是 Session.name，前端拼前缀会挂错 key 导致事件全丢。
function pickServerSession(sessionId) {
  openTop.value = ''
  openServer.value = ''
  openChar.value = ''
  emit('subscribe-pick', sessionId)
}

function refreshSessions() {
  openTop.value = ''
  openServer.value = ''
  openChar.value = ''
  emit('refresh-sessions')
}
</script>

<template>
  <div
    class="pymud-ui-menu-height relative flex items-center gap-1 border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 pymud-ui-text"
    data-testid="menubar"
    @mouseleave="closeMenus"
  >
    <!-- 品牌图标：主界面左上角常驻展示 -->
    <img
      src="/pymud-logo.svg"
      alt="PyMUD"
      class="ml-1 mr-1 h-5 w-5 shrink-0 select-none"
      draggable="false"
      title="PyMUD"
      data-testid="menubar-logo"
    />
    <!-- 世界菜单（带二级 hover + 两个分组） -->
    <div class="relative" data-testid="menu-world-wrap">
      <button
        class="px-2 py-0.5 hover:bg-[var(--pymud-window-hover)]"
        :class="openTop === worldMenu.key ? 'bg-[var(--pymud-window-selected)]' : ''"
        data-testid="menu-world"
        @click="toggleTop(worldMenu.key)"
        @mouseenter="hoverTop(worldMenu.key)"
      >
        {{ worldMenu.label }}
      </button>
      <ul
        v-if="openTop === worldMenu.key"
        class="absolute left-0 top-full z-20 min-w-44 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] py-1 shadow-lg"
        data-testid="menu-world-list"
      >
        <!--
          未登录提示：世界菜单的数据（预设服务器 / 网络列表 / 订阅会话）全部要鉴权，
          未登录时两个分组都是空的。用一行灰字说明原因，免得用户以为菜单坏了。
          登录入口本身在「系统 → 账号」组里。
        -->
        <li
          v-if="!canCreateSession"
          class="px-3 py-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]"
          data-testid="menu-world-login-hint"
        >
          登录后可浏览预设服务器与订阅会话
        </li>
        <!-- 未登录时整项隐藏：创建会话需要后端鉴权，未登录点了也只会 401 -->
        <li v-if="canCreateSession" data-testid="menu-world-create">
          <button
            class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[var(--pymud-window-hover)]"
            @click="emit('menu-click', { menu: 'world', item: 'create-session' })"
          >
            创建新会话...
          </button>
        </li>

        <!-- 分组一：预设服务器（建会话） -->
        <li class="list-none" data-testid="menu-world-group-preset">
          <div class="px-3 pb-0 pt-2 pymud-ui-text-xs text-[var(--pymud-ui-dim)]">预设服务器</div>
          <div class="mx-3 my-1 h-px bg-[var(--pymud-ui-surface-2)]"></div>
        </li>
        <li
          v-if="!worldServers.length"
          class="px-3 py-1 text-[var(--pymud-ui-dim)]"
          data-testid="menu-world-empty-preset"
        >
          （空）
        </li>
        <li
          v-for="srv in worldServers"
          :key="srv.key"
          class="relative"
          data-testid="menu-world-server"
          @mouseenter="hoverServer(srv.key)"
        >
          <button
            class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[var(--pymud-window-hover)]"
            :class="openServer === srv.key ? 'bg-[var(--pymud-window-selected)]' : ''"
            @click.stop="hoverServer(srv.key)"
          >
            <span>{{ srv.label }}</span>
            <span class="pymud-ui-text-xs text-[var(--pymud-ui-dim)]">▶</span>
          </button>
          <ul
            v-if="openServer === srv.key && srv.chars.length"
            class="absolute left-full top-0 z-30 min-w-44 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] py-1 shadow-lg"
            data-testid="menu-world-char-list"
          >
            <li
              v-for="c in srv.chars"
              :key="c.key"
              class="relative"
              data-testid="menu-world-char"
              @mouseenter="hoverChar(srv.key, c.key)"
            >
              <button
                class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[var(--pymud-window-hover)]"
                @click="pickChar(srv.key, c.key)"
              >
                <span>{{ c.label }}</span>
                <span v-if="hasNetworkItems" class="pymud-ui-text-xs text-[var(--pymud-ui-dim)]">▶</span>
              </button>
              <!-- 三级：网络项（本地地址 / 代理服务器）。组标题不可点，只作分组说明。 -->
              <ul
                v-if="openChar === charKey(srv.key, c.key) && hasNetworkItems"
                class="absolute left-full top-0 z-30 min-w-44 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] py-1 shadow-lg"
                data-testid="menu-world-network-list"
              >
                <li v-if="ipList.length" class="list-none">
                  <div
                    class="px-3 pb-0 pt-1 pymud-ui-text-xs text-[var(--pymud-ui-dim)]"
                    data-testid="menu-world-network-group-ip"
                  >
                    本地地址
                  </div>
                  <div class="mx-3 my-1 h-px bg-[var(--pymud-ui-surface-2)]"></div>
                  <ul>
                    <li v-for="(ip, index) in ipList" :key="`ip-${ip}`">
                      <button
                        class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[var(--pymud-window-hover)]"
                        data-testid="menu-world-network-ip"
                        @click="pickNetwork(srv.key, c.key, { kind: 'ip', local_addr: ip, address_index: index })"
                      >
                        <span>{{ ip }}</span>
                      </button>
                    </li>
                  </ul>
                </li>
                <li v-if="proxyList.length" class="list-none">
                  <div
                    class="px-3 pb-0 pt-1 pymud-ui-text-xs text-[var(--pymud-ui-dim)]"
                    data-testid="menu-world-network-group-proxy"
                  >
                    代理服务器
                  </div>
                  <div class="mx-3 my-1 h-px bg-[var(--pymud-ui-surface-2)]"></div>
                  <ul>
                    <li v-for="p in proxyList" :key="`proxy-${p.name}`">
                      <button
                        class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[var(--pymud-window-hover)]"
                        data-testid="menu-world-network-proxy"
                        @click="pickNetwork(srv.key, c.key, { kind: 'proxy', proxy: p.url, address_index: -1 })"
                      >
                        <span>{{ p.name }}</span>
                      </button>
                    </li>
                  </ul>
                </li>
              </ul>
            </li>
          </ul>
        </li>

        <!-- 分组二：订阅会话（连服务端已有的会话） -->
        <li class="list-none" data-testid="menu-world-group-subscribe">
          <div class="px-3 pb-0 pt-2 pymud-ui-text-xs text-[var(--pymud-ui-dim)]">订阅会话</div>
          <div class="mx-3 my-1 h-px bg-[var(--pymud-ui-surface-2)]"></div>
        </li>
        <li>
          <button
            class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[var(--pymud-window-hover)]"
            data-testid="menu-world-subscribe-refresh"
            @click="refreshSessions"
          >
            <span>刷新</span>
          </button>
        </li>
        <li
          v-if="!serverSessions.length"
          class="px-3 py-1 text-[var(--pymud-ui-dim)]"
          data-testid="menu-world-empty-subscribe"
        >
          （空）
        </li>
        <li
          v-for="s in serverSessions"
          :key="s.id"
          data-testid="menu-world-subscribe-item"
        >
          <button
            class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[var(--pymud-window-hover)]"
            :class="s.id === activeSessionId ? 'bg-[var(--pymud-window-selected)]' : ''"
            @click="pickServerSession(s.id)"
          >
            <span>{{ s.label }}</span>
            <span
              class="inline-block h-2 w-2 rounded-full"
              :class="s.connected ? 'bg-[var(--pymud-ui-success)]' : 'bg-[var(--pymud-ui-dim)]'"
              data-testid="menu-world-subscribe-dot"
            />
          </button>
        </li>
      </ul>
    </div>

    <!-- 其他顶级菜单：静态 items -->
    <div v-for="m in otherMenus" :key="m.key" class="relative">
      <button
        class="px-2 py-0.5 hover:bg-[var(--pymud-window-hover)]"
        :class="openTop === m.key ? 'bg-[var(--pymud-window-selected)]' : ''"
        :data-testid="`menu-${m.key}`"
        @click="toggleTop(m.key)"
        @mouseenter="hoverTop(m.key)"
      >
        {{ m.label }}
      </button>
      <ul
        v-if="openTop === m.key"
        class="absolute left-0 top-full z-20 min-w-44 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] py-1 shadow-lg"
      >
        <li
          v-for="i in (m.items || m.children || [])"
          :key="i.key"
          class="relative"
          @mouseenter="!i.group && hoverSub(m.key, i.key)"
        >
          <!-- 分组标题：灰字 + 细线，不可点 -->
          <template v-if="i.group">
            <div
              class="px-3 pb-0 pt-2 pymud-ui-text-xs text-[var(--pymud-ui-dim)]"
              :data-testid="`menu-${m.key}-${i.key}`"
            >
              {{ i.label }}
            </div>
            <div class="mx-3 my-1 h-px bg-[var(--pymud-ui-surface-2)]"></div>
          </template>
          <template v-else>
            <a
              v-if="i.href && !i.disabled && !i.children?.length"
              class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[var(--pymud-window-hover)]"
              :data-testid="`menu-${m.key}-${i.key}`"
              :href="i.href"
              :target="i.external ? '_blank' : undefined"
              :rel="i.external ? 'noopener noreferrer' : undefined"
              @click="closeMenus()"
            >
              <span>{{ i.label }}</span>
              <span class="pymud-ui-text-xs text-[var(--pymud-ui-dim)]">{{ i.shortcut }}</span>
            </a>
            <button
              v-else
              class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left"
              :class="[
                i.disabled ? 'cursor-not-allowed text-[var(--pymud-ui-dim)]' : 'hover:bg-[var(--pymud-window-hover)]',
                i.children && i.children.length && openSub === subKey(m.key, i.key) ? 'bg-[var(--pymud-window-selected)]' : '',
              ]"
              :data-testid="`menu-${m.key}-${i.key}`"
              :disabled="i.disabled"
              @click="
                i.children && i.children.length
                  ? toggleSub(m.key, i.key)
                  : pickStatic(m.key, i)
              "
            >
              <span>{{ i.label }}</span>
              <span class="pymud-ui-text-xs text-[var(--pymud-ui-dim)]">{{ i.children && i.children.length ? '▶' : i.shortcut }}</span>
            </button>
            <ul
              v-if="i.children && i.children.length && openSub === subKey(m.key, i.key)"
              class="absolute left-full top-0 z-30 w-max min-w-44 whitespace-nowrap border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] py-1 shadow-lg"
              :style="submenuStyle(i.children)"
              :data-testid="`menu-${m.key}-${i.key}-list`"
            >
              <li v-for="c in i.children" :key="c.key">
                <button
                  class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left"
                  :class="c.disabled ? 'cursor-not-allowed text-[var(--pymud-ui-dim)]' : 'hover:bg-[var(--pymud-window-hover)]'"
                  :data-testid="`menu-${m.key}-${i.key}-item`"
                  :disabled="c.disabled"
                  @click="pickStatic(m.key, c)"
                >
                  <span>{{ c.label }}</span>
                  <span class="pymud-ui-text-xs text-[var(--pymud-ui-dim)]">{{ c.checked ? '✓' : c.shortcut }}</span>
                </button>
              </li>
            </ul>
          </template>
        </li>
        <li v-if="!(m.items || m.children || []).length" class="px-3 py-1 text-[var(--pymud-ui-dim)]">（空）</li>
      </ul>
    </div>
  </div>
</template>

<script setup>
// 顶栏菜单：世界 / 订阅会话走专用分支，其余静态菜单统一渲染。
// 世界下的"pkuxkx / 风云"等 server 一级项来自 props.presetSessions；
// hover 一级项时弹出该 server 下的 char 二级菜单（newstart / miui 等）。
// 订阅会话下的项来自 props.serverSessions（服务端 GET /api/v1/pymud/session 的会话列表），
// 扁平一层即点即订阅，不需要先让后端建会话。
// 其他顶级菜单的 items 由 props.staticMenus[i].items 提供（静态示例）；
// 项里带 children 的（视图 → 终端字体 / 终端字号）再展开一层子菜单，勾选用 checked。
import { computed, ref } from 'vue'

// 这两个顶级菜单的 items 来自 props 而非 staticMenus，必须从通用渲染分支里排除，
// 否则会被重复渲染成两套。
const SPECIAL_KEYS = new Set(['world', 'subscribe'])

const props = defineProps({
  staticMenus: { type: Array, default: () => [] },
  presetSessions: { type: Object, default: () => ({}) },
  serverSessions: { type: Array, default: () => [] },
  activeSessionId: { type: String, default: null },
})
const emit = defineEmits(['session-pick', 'subscribe-pick', 'refresh-sessions', 'menu-click'])

// 顶层 open 状态：哪个顶级菜单展开
const openTop = defineModel('openTop', { type: String, default: '' })
// 二层 open 状态：展开的顶级菜单下，哪个 server hover 展开
const openServer = defineModel('openServer', { type: String, default: '' })
// 三层 open 状态：静态菜单项下的子菜单（如 视图 → 终端字体 / 终端字号）。
// key 形如 "view:term_font"（顶级菜单 key + 项 key），与世界菜单的二级展开同款思路。
const openSub = ref('')

const worldMenu = computed(() =>
  props.staticMenus.find((m) => m.key === 'world') || {
    key: 'world',
    label: '世界',
    shortcut: 'W',
  }
)

// 与 worldMenu 同款容错：staticMenus 里没写 subscribe 项也能渲染出这个顶级菜单
const subscribeMenu = computed(() =>
  props.staticMenus.find((m) => m.key === 'subscribe') || {
    key: 'subscribe',
    label: '订阅会话',
    shortcut: 'S',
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

const otherMenus = computed(() => props.staticMenus.filter((m) => !SPECIAL_KEYS.has(m.key)))

function toggleTop(key) {
  openTop.value = openTop.value === key ? '' : key
  openServer.value = ''
  openSub.value = ''
}

// 已弹出状态下 hover 另一个一级菜单 → 下拉切过去（VS Code 的行为）。
// 没有弹出状态时 hover 不打开：否则鼠标扫过菜单栏就会到处弹出下拉。
function hoverTop(key) {
  if (!openTop.value || openTop.value === key) return
  openTop.value = key
  // 换了一级菜单，二级 server 与三级子菜单的展开状态要复位
  openServer.value = ''
  openSub.value = ''
}

// 鼠标移出整个菜单栏 → 关掉已展开的菜单。
// 挂在根 div 上（不是按钮上）：下拉 ul 是根 div 的后代，鼠标移进下拉不会触发根 div 的 mouseleave。
function closeMenus() {
  openTop.value = ''
  openServer.value = ''
  openSub.value = ''
}

// 项级子菜单（视图 → 终端字体/字号）：hover 切换，点父项开合。
function subKey(menuKey, itemKey) {
  return `${menuKey}:${itemKey}`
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

function pickStatic(menuKey, item) {
  if (item.disabled) return
  openTop.value = ''
  openServer.value = ''
  openSub.value = ''
  emit('menu-click', { menu: menuKey, item: item.key, label: item.label })
}

function pickChar(group, name) {
  openTop.value = ''
  openServer.value = ''
  emit('session-pick', { group, name })
}

// 订阅已存在的会话：emit 裸 session_id（不带任何 group 前缀）。
// 后端 _subscribers 的 key 就是 Session.name，前端拼前缀会挂错 key 导致事件全丢。
function pickServerSession(sessionId) {
  openTop.value = ''
  openServer.value = ''
  emit('subscribe-pick', sessionId)
}

function refreshSessions() {
  openTop.value = ''
  openServer.value = ''
  emit('refresh-sessions')
}
</script>

<template>
  <div
    class="relative flex h-8 items-center gap-1 border-b border-[#3c3c3c] bg-[#252526] px-2 text-[13px]"
    data-testid="menubar"
    @mouseleave="closeMenus"
  >
    <!-- 世界菜单（带二级 hover） -->
    <div class="relative" data-testid="menu-world-wrap">
      <button
        class="px-2 py-0.5 hover:bg-[#37373d]"
        :class="openTop === worldMenu.key ? 'bg-[#37373d]' : ''"
        data-testid="menu-world"
        @click="toggleTop(worldMenu.key)"
        @mouseenter="hoverTop(worldMenu.key)"
      >
        {{ worldMenu.label }}
      </button>
      <ul
        v-if="openTop === worldMenu.key"
        class="absolute left-0 top-full z-20 min-w-44 border border-[#3c3c3c] bg-[#252526] py-1 shadow-lg"
        data-testid="menu-world-list"
      >
        <li data-testid="menu-world-connect">
          <button
            class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[#04395e]"
            @click="emit('menu-click', { menu: 'world', item: 'connect-remote' })"
          >
            连接到远程
          </button>
        </li>
        <li v-if="!worldServers.length" class="px-3 py-1 text-[#858585]">（空）</li>
        <li
          v-for="srv in worldServers"
          :key="srv.key"
          class="relative"
          data-testid="menu-world-server"
          @mouseenter="hoverServer(srv.key)"
        >
          <button
            class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[#04395e]"
            :class="openServer === srv.key ? 'bg-[#04395e]' : ''"
            @click.stop="hoverServer(srv.key)"
          >
            <span>{{ srv.label }}</span>
            <span class="text-[11px] text-[#858585]">▶</span>
          </button>
          <ul
            v-if="openServer === srv.key && srv.chars.length"
            class="absolute left-full top-0 z-30 min-w-44 border border-[#3c3c3c] bg-[#252526] py-1 shadow-lg"
            data-testid="menu-world-char-list"
          >
            <li v-for="c in srv.chars" :key="c.key">
              <button
                class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[#04395e]"
                @click="pickChar(srv.key, c.key)"
              >
                <span>{{ c.label }}</span>
              </button>
            </li>
          </ul>
        </li>
      </ul>
    </div>

    <!-- 订阅会话菜单：扁平一层，项来自服务端 GET /api/v1/pymud/session 的会话列表 -->
    <div class="relative" data-testid="menu-subscribe-wrap">
      <button
        class="px-2 py-0.5 hover:bg-[#37373d]"
        :class="openTop === subscribeMenu.key ? 'bg-[#37373d]' : ''"
        data-testid="menu-subscribe"
        @click="toggleTop(subscribeMenu.key)"
        @mouseenter="hoverTop(subscribeMenu.key)"
      >
        {{ subscribeMenu.label }}
      </button>
      <ul
        v-if="openTop === subscribeMenu.key"
        class="absolute left-0 top-full z-20 min-w-44 border border-[#3c3c3c] bg-[#252526] py-1 shadow-lg"
        data-testid="menu-subscribe-list"
      >
        <li>
          <button
            class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[#04395e]"
            data-testid="menu-subscribe-refresh"
            @click="refreshSessions"
          >
            <span>刷新</span>
          </button>
        </li>
        <li v-if="!serverSessions.length" class="px-3 py-1 text-[#858585]">（空）</li>
        <li
          v-for="s in serverSessions"
          :key="s.id"
          data-testid="menu-subscribe-item"
        >
          <button
            class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[#04395e]"
            :class="s.id === activeSessionId ? 'bg-[#04395e]' : ''"
            @click="pickServerSession(s.id)"
          >
            <span>{{ s.label }}</span>
            <span
              class="inline-block h-2 w-2 rounded-full"
              :class="s.connected ? 'bg-[#4ec9b0]' : 'bg-[#6e7681]'"
              data-testid="menu-subscribe-dot"
            />
          </button>
        </li>
      </ul>
    </div>

    <!-- 其他顶级菜单：静态 items -->
    <div v-for="m in otherMenus" :key="m.key" class="relative">
      <button
        class="px-2 py-0.5 hover:bg-[#37373d]"
        :class="openTop === m.key ? 'bg-[#37373d]' : ''"
        :data-testid="`menu-${m.key}`"
        @click="toggleTop(m.key)"
        @mouseenter="hoverTop(m.key)"
      >
        {{ m.label }}
      </button>
      <ul
        v-if="openTop === m.key"
        class="absolute left-0 top-full z-20 min-w-44 border border-[#3c3c3c] bg-[#252526] py-1 shadow-lg"
      >
        <li
          v-for="i in (m.items || m.children || [])"
          :key="i.key"
          class="relative"
          @mouseenter="hoverSub(m.key, i.key)"
        >
          <button
            class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left"
            :class="[
              i.disabled ? 'cursor-not-allowed text-[#6e7681]' : 'hover:bg-[#04395e]',
              i.children && i.children.length && openSub === subKey(m.key, i.key) ? 'bg-[#04395e]' : '',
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
            <span class="text-[11px] text-[#858585]">{{ i.children && i.children.length ? '▶' : i.shortcut }}</span>
          </button>
          <ul
            v-if="i.children && i.children.length && openSub === subKey(m.key, i.key)"
            class="absolute left-full top-0 z-30 min-w-44 border border-[#3c3c3c] bg-[#252526] py-1 shadow-lg"
            :data-testid="`menu-${m.key}-${i.key}-list`"
          >
            <li v-for="c in i.children" :key="c.key">
              <button
                class="flex w-full items-center justify-between gap-6 px-3 py-1 text-left hover:bg-[#04395e]"
                :data-testid="`menu-${m.key}-${i.key}-item`"
                @click="pickStatic(m.key, c)"
              >
                <span>{{ c.label }}</span>
                <span class="text-[11px] text-[#858585]">{{ c.checked ? '✓' : c.shortcut }}</span>
              </button>
            </li>
          </ul>
        </li>
        <li v-if="!(m.items || m.children || []).length" class="px-3 py-1 text-[#858585]">（空）</li>
      </ul>
    </div>
  </div>
</template>

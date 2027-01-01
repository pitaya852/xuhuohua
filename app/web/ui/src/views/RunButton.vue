<template>
  <div class="run-split" :class="{ 'is-running': running }">
    <button
      type="button"
      class="run-main"
      :disabled="running"
      :title="`按「${selectedLabel}」启动`"
      @click="commit"
    >
      <span class="play-mark" aria-hidden="true" />
      <span>{{ running ? '正在运行' : '运行' }}</span>
    </button>

    <el-dropdown
      trigger="click"
      placement="bottom-end"
      popper-class="run-menu"
      :teleported="true"
      :disabled="applying"
      @command="onSelect"
      @visible-change="onMenuToggle"
    >
      <button type="button" class="caret-btn" title="选择运行方式" :disabled="applying">
        <span class="caret-mark" aria-hidden="true" />
      </button>

      <template #dropdown>
        <el-dropdown-menu>
          <div class="menu-title">运行方式（选完点「运行」才执行）</div>
          <el-dropdown-item
            v-for="m in options"
            :key="m.id"
            :command="m.id"
            :class="{ 'is-active': selected === m.id }"
          >
            <span class="item-body">
              <span class="item-name">{{ m.label }}</span>
              <span class="item-desc">{{ m.desc }}</span>
            </span>
            <span v-if="selected === m.id" class="item-current">已选</span>
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>

    <TunnelModal
      :open="showTunnel"
      :proxy="tunnelProxy"
      :applying="applying"
      @confirm="onTunnelConfirm"
      @cancel="showTunnel = false"
    />
  </div>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import TunnelModal from './TunnelModal.vue'

const props = defineProps({
  schedule: { type: Object, default: () => ({}) },
  proxy: { type: Object, default: () => ({}) },
  running: { type: Boolean, default: false },
})
// commit：把选中的方式交给上层 —— 上层负责先校验 .env 再执行
const emit = defineEmits(['commit'])

const applying = ref(false)
const showTunnel = ref(false)
const tunnelProxy = ref({ enabled: true })

// 下拉只是「选中」，不触发任何执行；点主按钮才落地。
const options = [
  { id: 'run', label: '马上运行', desc: '立刻跑一轮，跑完就停' },
  { id: 'scheduled', label: '常驻定时', desc: '本机每天定点执行' },
  { id: 'boot', label: '开机执行', desc: '本机开机后检测执行' },
  { id: 'config', label: '生成配置', desc: '只编辑配置供其他设备使用' },
]

const selected = ref('run')
const selectedLabel = computed(() => options.find((m) => m.id === selected.value)?.label || '运行')

// 系统里已注册的方式（scheduled/boot）作为默认选中项；没注册就默认「马上运行」
watch(
  () => props.schedule?.mode,
  (mode) => {
    if (mode === 'scheduled' || mode === 'boot' || mode === 'config') selected.value = mode
    else if (!selected.value) selected.value = 'run'
  },
  { immediate: true }
)

function onSelect(id) {
  selected.value = id
}

// 桌面壳的无边框窗口（titleBarStyle: hidden / hiddenInset）不会在页面外再画一层
// 系统标题栏，浏览器自带的「元素出屏自动翻面」对弹出层失效过：下拉展开瞬间先按
// bottom 定位、再被 Element Plus 的 popper.js 收敛，期间会把面板画到视口下面
// （用户看到「点了没反应」）。展开后强制把面板收回视口内兜底。
function onMenuToggle(visible) {
  if (!visible) return
  nextTick(() => {
    setTimeout(() => {
      const menu = document.querySelector('.run-menu')
      if (!menu) return
      const rect = menu.getBoundingClientRect()
      const margin = 8
      const maxTop = window.innerHeight - rect.height - margin
      const maxLeft = window.innerWidth - rect.width - margin
      let { top, left } = rect
      if (top > maxTop) top = Math.max(margin, maxTop)
      if (left > maxLeft) left = Math.max(margin, maxLeft)
      if (top < margin) top = margin
      if (top !== rect.top || left !== rect.left) {
        menu.style.top = `${top}px`
        menu.style.left = `${left}px`
        menu.style.position = 'fixed'
      }
    }, 30)
  })
}

function commit() {
  if (props.running || applying.value) return
  if (selected.value === 'config') {
    // 「生成配置」要先确认配套代理（出口 IP 要和抓 Cookie 一致），这是填表不是执行
    tunnelProxy.value = { ...(props.proxy || {}), enabled: true }
    showTunnel.value = true
    return
  }
  emit('commit', selected.value)
}

function onTunnelConfirm(draft) {
  emit('commit', 'config', draft)
  showTunnel.value = false
}

defineExpose({
  // 上层切换失败时可以把「已选」退回到实际生效的方式
  resetSelection: (mode) => {
    if (mode) selected.value = mode
  },
})
</script>

<style scoped>
/* 右上角的「运行 + 下拉选方式」分体按钮。原来这个入口在左上角，红绿灯一压过来
   就没法点，所以整块挪到右边；下拉只负责选，执行统一走主按钮。 */
.run-split {
  display: flex;
  align-items: center;
  margin-left: auto;
  border-radius: 9999px;
  background: var(--vg-accent);
  color: var(--vg-on-accent);
  transition: background 0.15s ease;
}

.run-split.is-running { background: var(--vg-fg-4); }

.run-main {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 6px 6px 14px;
  border: none;
  border-radius: 9999px;
  background: transparent;
  color: inherit;
  font-family: inherit;
  font-size: 13px;
  font-weight: 500;
  letter-spacing: 0.01em;
  cursor: pointer;
}

.run-split:not(.is-running):hover { background: var(--vg-accent-hover); }
.run-split.is-running .run-main { cursor: default; }

/* 播放三角：用边框画，不引图标资源 */
.play-mark {
  width: 0;
  height: 0;
  border-style: solid;
  border-width: 5px 0 5px 8px;
  border-color: transparent transparent transparent currentColor;
}

.is-running .play-mark {
  /* 运行中换成两个竖条，表示"正在跑" */
  width: 8px;
  height: 10px;
  border: none;
  background:
    linear-gradient(currentColor, currentColor) left / 3px 100% no-repeat,
    linear-gradient(currentColor, currentColor) right / 3px 100% no-repeat;
}

.caret-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 28px;
  border: none;
  border-radius: 0 9999px 9999px 0;
  background: rgba(0, 0, 0, 0.12);
  color: inherit;
  cursor: pointer;
}

.caret-btn:hover { background: rgba(0, 0, 0, 0.22); }

.caret-mark {
  width: 6px;
  height: 6px;
  border-style: solid;
  border-width: 0 1.6px 1.6px 0;
  border-color: transparent currentColor currentColor transparent;
  /* 右边 + 下边两条边转 45° 才是向下的 V 形；转 -45° 会指向右边 */
  transform: rotate(45deg) translateY(-1px);
}
</style>

<style>
/* 下拉面板被 teleport 到 body，scoped 够不到 */
.run-menu {
  min-width: 280px !important;
  max-height: calc(100vh - 24px);
  overflow-y: auto;
  border-radius: var(--vg-radius) !important;
  box-shadow: var(--vg-shadow-pop) !important;
  border: none !important;
  padding: 6px !important;
}

.run-menu .el-dropdown-menu { padding: 0; background: transparent; }

.run-menu .menu-title {
  font-size: 11px;
  color: var(--vg-fg-4);
  padding: 6px 10px 4px;
}

.run-menu .el-dropdown-menu__item {
  display: flex;
  align-items: center;
  gap: 10px;
  height: auto;
  padding: 9px 10px;
  line-height: 1.4;
  border-radius: var(--vg-radius-sm);
}

.run-menu .el-dropdown-menu__item:hover,
.run-menu .el-dropdown-menu__item.is-active { background: var(--vg-bg-hover); }

.run-menu .item-body { display: flex; flex-direction: column; flex: 1; min-width: 0; }
.run-menu .item-name { font-size: 13px; color: var(--vg-fg); font-weight: 500; }
.run-menu .item-desc { font-size: 11.5px; color: var(--vg-fg-4); }
.run-menu .item-current { font-size: 11px; color: var(--vg-accent); }
</style>

<template>
  <div class="sidebar-content">
    <nav class="nav-items">
      <button
        v-for="item in navItems"
        :key="item.id"
        class="nav-item"
        :class="{ active: activeView === item.id }"
        @click="$emit('navigate', item.id)"
      >
        <span class="nav-label">{{ item.label }}</span>
      </button>

      <!-- 开机自启：紧贴「执行日志」下面，仿 iOS SwitchButton 滑动开关。
           开 = 注册 launchd 登录项（开机后自动补跑一轮）；关 = 卸载注册。 -->
      <div class="nav-boot-row" :class="{ busy: bootBusy }">
        <span class="nav-boot-label" :title="bootHint">开机自启</span>
        <button
          type="button"
          class="ios-switch"
          role="switch"
          :aria-checked="bootOn"
          :aria-busy="bootBusy"
          :disabled="bootBusy || bootUnavailable"
          :title="bootHint"
          @click="toggleBoot"
        >
          <span class="ios-switch-knob" />
        </button>
      </div>
    </nav>

    <div class="sidebar-bottom">
      <button class="action-btn secondary" :disabled="loading" @click="$emit('reload')">重新载入</button>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { py } from '../api'

const props = defineProps({
  navItems: { type: Array, default: () => [] },
  activeView: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  schedule: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['navigate', 'reload', 'boot-changed'])

const bootBusy = ref(false)

// 开关状态直接反映调度模式：当前注册成「开机执行」= 开
const bootOn = computed(() => {
  const schedule = props.schedule || {}
  return schedule.mode === 'boot' && Boolean(schedule.installed)
})

const bootUnavailable = computed(() => {
  const schedule = props.schedule || {}
  return schedule.available === false
})

const bootHint = computed(() => {
  const schedule = props.schedule || {}
  const time = String(schedule.run_time || '').slice(0, 5) || '设置里的执行时间'
  if (schedule.available === false) return `开机自启不可用：${schedule.unavailable_reason || '系统不支持'}`
  if (bootOn.value) {
    return `已开启 —— 每次开机登录后自动检查并补跑一轮（当天跑过就不再跑）。想要「每天到点自动执行」请关掉此开关，再用右上角「运行 → 常驻定时」。`
  }
  if (schedule.mode === 'scheduled' && schedule.installed) {
    return `当前是「常驻定时」：每天 ${time} 自动执行。打开开关会改为「开机执行」（登录后补跑，不定点）。`
  }
  return '未开启 —— 打开后每次开机登录时自动执行一轮（不定点）。想要每天定点执行请用右上角「运行 → 常驻定时」。'
})

// 切换开关：开 = 切到 boot 模式并注册；关 = 卸载注册（模式保留，便于再开）。
// 与「运行方式」下拉共用同一套后端入口，两处状态保持一致。
async function toggleBoot() {
  if (bootBusy.value) return
  bootBusy.value = true
  try {
    if (bootOn.value) {
      await py('schedule_cancel')
      ElMessage({ type: 'info', message: '已关闭开机自启' })
    } else {
      await py('schedule_set_mode', { mode: 'boot' })
      ElMessage({ type: 'success', message: '已开启开机自启：登录后自动执行一轮' })
    }
    emit('boot-changed')
  } catch (e) {
    ElMessage({ type: 'error', message: String(e.message || e) })
  } finally {
    bootBusy.value = false
  }
}
</script>

<style scoped>
.sidebar-content {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: transparent;
  color: var(--vg-fg-2);
  user-select: none;
}

.nav-items {
  flex: 1;
  padding: 14px 10px 6px;
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.nav-item {
  display: flex;
  align-items: center;
  width: 100%;
  text-align: left;
  padding: 7px 12px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--vg-fg-2);
  font-family: inherit;
  font-size: 13px;
  font-weight: 400;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease;
}

.nav-item:hover { background: var(--vg-bg-hover); color: var(--vg-fg); }

.nav-item.active {
  background: var(--vg-bg-active);
  color: var(--vg-fg);
  font-weight: 600;
}

.nav-label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* ── 开机自启行：与导航项同排（执行日志正下方），右侧 iOS 开关 ── */
.nav-boot-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin: 3px 10px 0;
  padding: 4px 2px 2px;
}

.nav-boot-row.busy { opacity: 0.55; }

.nav-boot-label {
  font-size: 13px;
  color: var(--vg-fg-3);
}

.sidebar-bottom {
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

/* ── 开机自启行：标签 + iOS 开关 ── */

/* 仿 iOS SwitchButton：39×23 圆角轨道 + 21 圆形滑块，滑块用
   cubic-bezier 带一点回弹，选中底色走系统绿（跟随深浅色令牌）。 */
.ios-switch {
  position: relative;
  width: 39px;
  height: 23px;
  flex-shrink: 0;
  padding: 0;
  border: none;
  border-radius: 9999px;
  background: var(--vg-bg-active);
  cursor: pointer;
  transition: background 0.22s ease;
  outline: none;
}

.ios-switch:hover:not(:disabled) { filter: brightness(0.96); }

.ios-switch:disabled { opacity: 0.45; cursor: default; }

.ios-switch[aria-checked="true"] { background: var(--vg-ok, #34c759); }

.ios-switch-knob {
  position: absolute;
  top: 1px;
  left: 1px;
  width: 21px;
  height: 21px;
  border-radius: 50%;
  background: #ffffff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.25), 0 1px 1px rgba(0, 0, 0, 0.08);
  transition: transform 0.22s cubic-bezier(0.34, 1.56, 0.64, 1);
}

.ios-switch[aria-checked="true"] .ios-switch-knob {
  transform: translateX(16px);
}
</style>

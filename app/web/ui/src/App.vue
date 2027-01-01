<template>
  <el-container class="app">
    <el-aside width="200px" class="app-aside">
      <SidebarContent
        :nav-items="visibleNavItems"
        :active-view="activeView"
        :loading="loading"
        :schedule="state?.schedule || {}"
        @navigate="onNavigate"
        @reload="load"
        @boot-changed="onBootChanged"
      />
    </el-aside>

    <el-container>
      <el-header class="app-header">
        <span class="page-title">{{ currentTitle }}</span>
        <RunButton
          v-if="state"
          ref="runButton"
          :schedule="state.schedule"
          :proxy="state.proxy"
          :running="running"
          @commit="commitMode"
        />
      </el-header>

      <el-main class="app-main">
        <!-- 「马上运行」的实时进度条：跑的时候悬浮在内容区上方，一步步显示到哪了 -->
        <div v-if="running && runProgress.length" class="run-progress">
          <div class="rp-head">
            <span class="rp-dot" />
            <span class="rp-title">正在运行 — {{ runProgress[runProgress.length - 1]?.text }}</span>
          </div>
          <div class="rp-steps">
            <span v-for="(step, i) in runProgress.slice(-8)" :key="i" class="rp-step">
              <span v-if="step.at" class="rp-time">{{ step.at }}</span>{{ step.text }}
            </span>
          </div>
        </div>
        <div class="content-scroll">
          <template v-if="state">
            <Overview
              v-if="activeView === 'summary'"
              :accounts="state.config.accounts"
              :schedule="state.schedule"
              :status="statusInfo"
              :issues="state.issues"
              :notes="visibleNotes(state.notes)"
              @change="markDirty"
              @refresh="mergeFromServer"
              @cancel="scheduleCancel"
              @reregister="scheduleReregister"
            />
            <BaseConfig v-if="activeView === 'base'" ref="baseConfig" :config="state.config" :options="state.options" :proxy-pool="state.proxy_pool" @change="markDirty" />
            <AiChat v-if="activeView === 'ai-chat'" :config="state.config" @change="markDirty" @start="startAiChat" />
            <Tunnel v-if="activeView === 'tunnel' && isConfigMode" :proxy="state.proxy" @change="markDirty" />
            <RunLog v-if="activeView === 'runlog' && !isConfigMode" />
          </template>
          <div v-else-if="error" class="empty-state">
            <p class="empty-desc">{{ error }}</p>
            <button class="action-btn secondary" @click="load">重试</button>
          </div>
          <div v-else class="empty-state">
            <div class="skeleton-row" v-for="i in 5" :key="i" :style="{ animationDelay: i * 0.08 + 's' }" />
          </div>
        </div>
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { py, on } from './api'
import BaseConfig from './views/BaseConfig.vue'
import Overview from './views/Overview.vue'
import AiChat from './views/AiChat.vue'
import Tunnel from './views/Tunnel.vue'
import RunLog from './views/RunLog.vue'
import RunButton from './views/RunButton.vue'
import SidebarContent from './views/SidebarContent.vue'

const state = ref(null)
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const dirty = ref(false)
const lastSaved = ref('')
const activeView = ref('summary')
let saveTimer = null

const running = ref(false)
const runButton = ref(null)
// 「马上运行」的实时进度：后端把任务日志的关键行推成 run_now/progress 事件
const runProgress = ref([])
// 任务配置页（BaseConfig）：保存时要顺带取多代理池的最新编辑值
const baseConfig = ref(null)

const navItems = [
  { id: 'summary', label: '概览' },
  { id: 'base', label: '任务配置' },
  { id: 'ai-chat', label: 'AI 陪聊' },
  { id: 'runlog', label: '执行日志' },
  { id: 'tunnel', label: '隧道配置' },
]

// 「生成配置」模式：显示隧道配置、隐藏执行日志；本机执行模式反之
const isConfigMode = computed(() => state.value?.schedule?.mode === 'config')

const visibleNavItems = computed(() => {
  const mode = state.value?.schedule?.mode
  return navItems.filter((item) => {
    if (item.id === 'tunnel') return mode === 'config'
    if (item.id === 'runlog') return mode !== 'config'
    return true
  })
})

const currentTitle = computed(
  () => navItems.find((item) => item.id === activeView.value)?.label || '',
)

const saveStatus = computed(() => {
  if (saving.value) return '保存中…'
  return lastSaved.value ? `已保存 ${lastSaved.value}` : '就绪'
})

// 概览页要显示的问题清单直接来自 state.issues / state.notes，
// 这里只剩保存状态；.env 路径不再往界面上抛
const statusInfo = computed(() => ({ saveStatus: saveStatus.value }))

// 马上运行：后端起一轮就立刻返回，进度与结果靠 run_now 事件推回来
async function runNow() {
  if (running.value) return
  runProgress.value = []
  try {
    await py('run_now_start')
    running.value = true
    ElMessage({ type: 'info', message: '开始执行，下面会一步步显示进度（期间别关窗口）' })
  } catch (e) {
    ElMessage({ type: 'error', message: String(e.message || e) })
  }
}

function onRunNow(event) {
  if (event?.kind === 'started') {
    running.value = true
    runProgress.value = [{ text: '任务已启动，正在打开浏览器…', at: event.at || '' }]
    return
  }
  if (event?.kind === 'progress') {
    runProgress.value.push({ text: event.text, at: event.at || '' })
    if (runProgress.value.length > 30) runProgress.value.splice(0, runProgress.value.length - 30)
    return
  }
  if (event?.kind === 'finished') {
    running.value = false
    runProgress.value.push({ text: event.ok ? `🎉 ${event.message}` : `❌ ${event.message}`, at: event.at || '' })
    ElMessage({ type: event.ok ? 'success' : 'error', message: event.ok ? `本轮完成：${event.message}` : `本轮执行：${event.message}` })
    refreshSchedule()
  }
}

const MODE_LABELS = { scheduled: '常驻定时', boot: '开机执行', config: '生成配置' }

// 「运行」是唯一执行入口：先把没保存的改动落盘，再按磁盘上的 .env 校验，
// 有错误就拦下来告诉用户哪里不对，不白起一次浏览器。
async function commitMode(mode, proxy) {
  if (saving.value) {
    ElMessage({ type: 'warning', message: '配置正在保存，稍等一下再点运行' })
    return
  }
  if (dirty.value) await save()

  let report
  try {
    report = await py('validate_config')
  } catch (e) {
    ElMessage({ type: 'error', message: `配置校验失败：${e.message || e}` })
    return
  }
  if (!report?.ok) {
    const errors = report?.errors ?? []
    const lines = errors.slice(0, 5).map((text, i) => `${i + 1}. ${text}`).join('\n')
    const more = errors.length > 5 ? `\n（另有 ${errors.length - 5} 个）` : ''
    ElMessageBox.alert(
      `配置有 ${errors.length} 个问题，修好才能运行：\n\n${lines}${more}`,
      '暂时不能运行',
      { type: 'error', confirmButtonText: '知道了' }
    ).catch(() => {})
    return
  }
  if ((report.warnings ?? []).length) {
    ElMessage({ type: 'warning', message: `${report.warnings.length} 个提醒，不影响运行` })
  }

  if (mode === 'run') {
    runNow()
    return
  }
  try {
    await py('schedule_set_mode', proxy ? { mode, proxy } : { mode })
    ElMessage({ type: 'success', message: `已切换为「${MODE_LABELS[mode] || mode}」` })
    await onScheduleChanged()
  } catch (e) {
    // 切换失败就把下拉的「已选」退回实际生效的方式，别让用户以为已经切了
    runButton.value?.resetSelection(state.value?.schedule?.mode || 'run')
    ElMessage({ type: 'error', message: String(e.message || e) })
  }
}

function onNavigate(id) {
  activeView.value = id
  if (id === 'summary') refreshSchedule()
}

// 侧栏「开机自启」开关切换后刷新调度状态（开关/概览页/运行方式下拉保持一致）
async function onBootChanged() {
  await refreshSchedule()
}

async function refreshSchedule() {
  if (!state.value) return
  try {
    state.value.schedule = await py('schedule_status')
  } catch (e) {
    // 状态刷新失败不影响页面
  }
}

async function scheduleCancel() {
  try {
    state.value.schedule = await py('schedule_cancel')
    ElMessage({ type: 'success', message: '已取消系统注册' })
  } catch (e) {
    ElMessage({ type: 'error', message: String(e.message || e) })
  }
}

async function scheduleReregister() {
  const mode = state.value?.schedule?.mode
  if (mode !== 'scheduled' && mode !== 'boot') return
  try {
    const res = await py('schedule_set_mode', { mode })
    state.value.schedule = res.schedule
    state.value.proxy = res.proxy
    ElMessage({ type: 'success', message: '已重新注册系统任务' })
  } catch (e) {
    ElMessage({ type: 'error', message: String(e.message || e) })
  }
}

onMounted(() => {
  load()
  on('notify', (data) => ElMessage(data?.tip ?? ''))
  on('run_now', onRunNow)
  py('run_now_status')
    .then((res) => { running.value = Boolean(res?.running) })
    .catch(() => {})
})

onUnmounted(() => {
  if (saveTimer) clearTimeout(saveTimer)
})

// .env 是内部实现，不再往界面上抛（要看原始配置的人自己去找文件）
function visibleNotes(notes) {
  return (notes ?? []).filter((text) => !String(text).includes('.env'))
}

async function load() {
  loading.value = true
  error.value = ''
  // 排队的自动保存要取消：整份重载之后再让它落盘，会把刚读回来的数据倒灌覆盖掉
  if (saveTimer) {
    clearTimeout(saveTimer)
    saveTimer = null
  }
  try {
    state.value = await py('get_config')
    dirty.value = false
    for (const note of visibleNotes(state.value.notes)) ElMessage({ type: 'info', message: note })
  } catch (e) {
    error.value = String(e.message || e)
    state.value = null
  } finally {
    loading.value = false
  }
}

// 后台操作（拉会话列表等）完成后的刷新。有未保存改动时只把服务端新数据并进界面，
// 不整份重载 —— 之前这里直接 load()，界面上刚添加、还没写进 .env 的账号会被磁盘上的
// 旧配置冲掉，就是用户看到的「账号消失」。
async function mergeFromServer() {
  if (!dirty.value) {
    await load()
    return
  }
  let fresh
  try {
    fresh = await py('get_config')
  } catch (e) {
    ElMessage({ type: 'error', message: `刷新失败：${e.message || e}` })
    return
  }
  const byId = new Map((fresh.config?.accounts ?? []).map((a) => [String(a.unique_id), a]))
  for (const account of state.value.config.accounts) {
    const src = byId.get(String(account.unique_id))
    if (!src) continue
    account.conversations = src.conversations ?? account.conversations
    account.friends = src.friends ?? account.friends
    account.conversations_at = src.conversations_at ?? account.conversations_at
    account.profile_folder = src.profile_folder || account.profile_folder
    account.fingerprint = src.fingerprint || account.fingerprint
  }
  state.value.issues = fresh.issues
  state.value.schedule = fresh.schedule
}

function markDirty() {
  dirty.value = true
  error.value = ''
  if (saveTimer) clearTimeout(saveTimer)
  saveTimer = setTimeout(save, 500)
}

async function onScheduleChanged() {
  await load()
  if (activeView.value === 'tunnel' && !isConfigMode.value) {
    activeView.value = 'summary'
  }
  if (activeView.value === 'runlog' && isConfigMode.value) {
    activeView.value = 'summary'
  }
}

async function save() {
  if (!state.value || saving.value) return
  saving.value = true
  try {
    // 多代理池从高级配置里取最新编辑值（local.json 的独立块，不进 config）
    const proxyPool = baseConfig.value?.getProxyPool?.() ?? null
    const payload = { config: state.value.config, proxy: state.value.proxy }
    if (proxyPool) payload.proxy_pool = proxyPool
    const res = await py('save_config', payload)
    lastSaved.value = res.saved_at
    for (const note of res.notes ?? []) ElMessage({ type: 'info', message: note })
    if ((res.orphans ?? []).length)
      ElMessage({ type: 'warning', message: `有 ${res.orphans.length} 个未使用的旧 Cookie 变量，可在「汇总」里清理` })
    await load()
  } catch (e) {
    ElMessage({ type: 'error', message: String(e.message || e) })
  } finally {
    saving.value = false
  }
}

async function startAiChat(done) {
  if (saveTimer) clearTimeout(saveTimer)
  // 自动保存进行中时拒绝启动，用户可在保存完成后点击。
  if (saving.value) { done('配置正在保存，请稍后再启动'); return }
  saving.value = true
  try {
    const res = await py('save_config', { config: state.value.config, proxy: state.value.proxy })
    lastSaved.value = res.saved_at
    await py('ai_chat_start')
    done()
  } catch (e) { done(String(e.message || e)) }
  finally { saving.value = false }
}
</script>

<style>
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

html, body, #app {
  height: 100%;
  overflow: hidden;
  font-family: var(--vg-font);
  font-size: 13px;
  line-height: 1.6;
  color: var(--vg-fg);
  background: var(--vg-bg);
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}

.app { height: 100%; }

/* ── 侧边栏：毛玻璃浅底，靠对齐和留白分区，不画边框 ── */
.app-aside {
  background: var(--vg-sidebar);
  backdrop-filter: saturate(180%) blur(20px);
  -webkit-backdrop-filter: saturate(180%) blur(20px);
  border: none;
  /* 桌面壳里红绿灯压在侧栏上，顶部让出安全区（变量只有桌面壳注入） */
  padding-top: var(--traffic-safe-h, 0px);
}

/* ── 顶栏：与系统标题栏同色，视觉上连成一条统一工具栏 ──
 * 高度里包含桌面壳注入的 --traffic-safe-h（mac 红绿灯 / Windows 悬浮窗控压在
 * 顶栏上，必须让位）；浏览器直接跑时变量不存在，自动退回 52px。 */
.app-header {
  display: flex;
  align-items: center;
  gap: 12px;
  height: calc(52px + var(--traffic-safe-h, 0px));
  padding: var(--traffic-safe-h, 0px) 20px 0;
  background: var(--vg-card);
  box-shadow: 0 1px 0 0 var(--vg-border-soft);
}

.page-title {
  margin-left: 4px;
  font-size: 15px;
  font-weight: 600;
  color: var(--vg-fg);
  letter-spacing: -0.01em;
}

/* ── 主区 ── */
.app-main {
  padding: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--vg-bg);
}

/* ── 马上运行 · 实时进度 ── */
.run-progress {
  margin: 14px 32px 0;
  padding: 12px 16px;
  border-radius: var(--vg-radius);
  background: var(--vg-accent-soft);
  box-shadow: var(--vg-ring-soft);
}

.rp-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.rp-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--vg-accent);
  animation: rp-pulse 1.2s ease infinite;
  flex-shrink: 0;
}

@keyframes rp-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.4; transform: scale(0.8); }
}

.rp-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--vg-accent);
}

.rp-steps {
  display: flex;
  flex-direction: column;
  gap: 3px;
  max-height: 132px;
  overflow-y: auto;
}

.rp-step {
  font-size: 12px;
  color: var(--vg-fg-2);
  line-height: 1.5;
}

.rp-time {
  color: var(--vg-fg-4);
  margin-right: 8px;
  font-family: var(--vg-mono);
  font-size: 11px;
}

.content-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 28px 32px 40px;
}

</style>

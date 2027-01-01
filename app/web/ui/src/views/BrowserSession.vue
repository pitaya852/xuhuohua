<template>
  <div class="session-mask" @click.self="session.kind !== 'export' && closeSession()">
    <div class="session-panel">
      <div class="sp-head">
        <span class="sp-title">{{ session.title }}</span>
        <span v-if="session.uniqueId" class="sp-sub">{{ session.uniqueId }}</span>
      </div>

      <div class="sp-status" :class="{ ok: done, err: hasError }">
        <span class="sp-dot" :class="{ ok: done, err: hasError }" />
        {{ statusText }}
      </div>

      <div v-if="friends.length" class="sp-names">
        {{ session.kind === 'spark'
          ? `识别到 ${friends.length} 个正在续火花的好友，正在保存…（点开查看）`
          : `已读到 ${friends.length} 个会话，正在保存…（点开查看）` }}
        <details class="sp-friend-list">
          <summary>{{ session.kind === 'spark' ? '火花好友名单预览' : '好友名单预览' }}</summary>
          <div v-for="f in friends.slice(0, 60)" :key="f.display" class="sp-friend-row">
            <span class="sp-friend-name">{{ session.kind === 'spark' ? '🔥 ' : '' }}{{ f.display }}</span>
            <span class="sp-friend-id">{{ f.douyin_id ? `抖音号 ${f.douyin_id}` : (f.is_group ? '群聊' : '未读到抖音号') }}</span>
          </div>
          <div v-if="friends.length > 60" class="sp-friend-row dim">…另有 {{ friends.length - 60 }} 个</div>
        </details>
      </div>
      <div v-if="exportResult" class="sp-detected">
        <p>已导出 {{ exportResult.metadata.message_count }} 条文字消息（未确认全部历史）。</p>
        <p>{{ exportResult.metadata.first_message_at }} 至 {{ exportResult.metadata.last_message_at }}</p>
        <p>{{ exportResult.metadata.stop_description }}</p>
        <p style="word-break: break-all">文件目录：{{ exportResult.folder }}</p>
        <button class="btn" @click="openExports">打开导出目录</button>
      </div>

      <div v-if="detected && (detected.nickname || detected.unique_id)" class="sp-detected">
        识别到：<b>{{ detected.nickname || '（无昵称）' }}</b>
        <span class="dim">（{{ detected.unique_id || '未读到抖音号' }}）</span>
      </div>

      <div class="sp-log">
        <div v-for="(line, i) in logs" :key="i" class="sp-line" :class="{ err: line.err }">
          <span class="sp-time">{{ line.time }}</span>{{ line.text }}
        </div>
      </div>

      <div class="sp-actions">
        <!-- 账号专属指纹浏览器：用户手动用，只有「关闭浏览器」一个动作 -->
        <template v-if="session.kind === 'browser'">
          <span class="sp-browser-note">{{ props.session.uniqueId }} 的专属浏览器使用中（其他账号不受影响）</span>
          <button class="btn danger" @click="closeSession">关闭浏览器</button>
        </template>
        <template v-else>
        <!-- 登录成功后原地接「一键获取好友列表」：刚登录的账号往往刚续过火花，
             新好友可能还在折叠组里，趁热抓一遍省得回列表再找账号卡 -->
        <button
          v-if="session.kind === 'login' && done && savedUniqueId"
          class="btn primary"
          @click="fetchFriendsNow"
        >
          一键获取好友列表
        </button>
        <button v-if="session.kind !== 'export'" class="btn" :disabled="done" @click="reopen">重新打开浏览器</button>
        <button v-if="session.kind === 'export' && !done && !hasError" class="btn" :disabled="stopping" @click="stopExport">{{ stopping ? '正在停止并保存…' : '停止并保存已读记录' }}</button>
        <button v-if="session.kind === 'login' && !done" class="btn primary" :disabled="done" @click="grabNow">
          立即抓取
        </button>
        <button v-if="session.kind !== 'export' || done || hasError" class="btn danger" @click="closeSession">{{ done ? '关闭' : '取消' }}</button>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { py, on } from '../api'

const props = defineProps({
  session: { type: Object, required: true },
})

const emit = defineEmits(['saved-login', 'conversations-saved', 'spark-friends-saved', 'close'])

const logs = ref([])
const statusText = ref('正在启动…')
const hasError = ref(false)
const done = ref(false)
const detected = ref(null)
const friends = ref([])
const sparkCount = ref(0)
const exportResult = ref(null)
const stopping = ref(false)
// 登录成功后记录到的抖音号：决定「一键获取好友列表」按钮是否出现
const savedUniqueId = ref('')
// 「一键获取好友列表」从登录弹层原地接力时置位：新会话接管弹层，
// 旧会话的 closed 事件不能把弹层关掉
const handoverTaken = ref(false)

// 登录完成后原地换会话抓好友列表：后端 _handover_folder 会自动关闭
// 刚抓完登录信息的旧浏览器，再开无头浏览器扫会话（含折叠组补扫），
// 用户不用关弹窗回列表再找账号卡。
async function fetchFriendsNow() {
  const uniqueId = savedUniqueId.value
  if (!uniqueId) return
  try {
    const res = await py('account_conversations_start', { unique_id: uniqueId })
    if (!res?.ok) throw new Error(res?.error || '启动失败')
    handoverTaken.value = true
    // 原地换成新会话：标题保留，进度从头走
    props.session.id = res.session
    props.session.kind = 'conversations'
    done.value = false
    hasError.value = false
    friends.value = []
    statusText.value = '正在启动无头浏览器抓取好友列表…'
    log(`已切换到好友列表抓取会话（${res.session}）—— 旧的登录浏览器已自动交接关闭`)
  } catch (e) {
    log(String(e.message || e), true)
  }
}

let unsubscribe = null

function log(text, isError = false) {
  const now = new Date()
  const time = [now.getHours(), now.getMinutes(), now.getSeconds()]
    .map((n) => String(n).padStart(2, '0'))
    .join(':')
  logs.value.push({ time, text, err: isError })
  if (isError) hasError.value = true
}

function handleEvent(data) {
  if (!data || data.session !== props.session.id) return
  const kind = data.kind
  const payload = data.data || {}
  switch (kind) {
    case 'log':
      log(String(payload))
      break
    case 'status':
      statusText.value = String(payload || '')
      break
    case 'probe':
      if (payload.running === false) {
        if (!done.value) statusText.value = '浏览器已关闭'
        // 账号专属浏览器：用户手动关掉了 Chromium 窗口，弹层跟着收掉
        if (session.kind === 'browser') emit('close')
      } else if (payload.detected && (payload.detected.nickname || payload.detected.unique_id)) {
        detected.value = payload.detected
      }
      break
    case 'conversation_progress':
      statusText.value = `正在滚动加载${session.kind === 'spark' ? '、识别火花标识' : '好友列表'}… 已读到 ${payload.count ?? 0} 个`
      break
    case 'export_progress':
      statusText.value = `${stopping.value ? '正在停止并保存' : '正在加载历史文字消息'}… 已读到 ${payload.count ?? 0} 条`
      break
    case 'chat_exported':
      exportResult.value = payload
      done.value = true
      statusText.value = `导出完成：${payload.metadata.message_count} 条文字消息，未确认全部历史`
      break
    case 'conversations':
      friends.value = payload.friends?.length
        ? payload.friends
        : (payload.names || []).map((name) => ({ display: name, douyin_id: '', is_group: false }))
      break
    case 'spark_friends':
      // 火花扫描结果：friends 是「正在续火花」的子集
      friends.value = payload.friends || []
      sparkCount.value = friends.value.length
      break
    case 'error':
      log(String(payload), true)
      statusText.value = String(payload)
      break
    case 'saved':
      done.value = true
      if (payload.kind === 'login') {
        statusText.value = '已保存登录信息，正在关闭浏览器…'
        savedUniqueId.value = payload.account?.unique_id || ''
        emit('saved-login', payload)
      } else if (payload.kind === 'spark_friends') {
      statusText.value = `识别到 ${payload.friends?.length ?? 0} 个正在续火花的好友，正在关闭浏览器…`
        emit('spark-friends-saved', payload)
      } else {
        const count = payload.friends?.length ?? payload.names?.length ?? 0
        statusText.value = `已保存 ${count} 个好友，正在关闭浏览器…`
        emit('conversations-saved', payload)
      }
      break
    case 'closed':
      // 登录弹层关闭后停留着「一键获取好友列表」入口（fetchFriendsNow 已换会话），
      // 只有无缝接管时才不自动弹层关闭 —— 这里排除 spark/登录已接管的场景
      if (!exportResult.value && !handoverTaken.value) emit('close')
      break
  }
}

async function stopExport() {
  try {
    const res = await py('account_chat_export_stop', { session: props.session.id })
    if (!res?.ok) throw new Error(res?.error || '停止失败')
    stopping.value = true
  } catch (e) { log(String(e.message || e), true) }
}

async function openExports() {
  try { await py('chat_exports_open') }
  catch (e) { log(String(e.message || e), true) }
}

async function grabNow() {
  try {
    const res = await py('account_grab', { session: props.session.id, manual: true })
    if (res?.ok) log('正在手动抓取登录信息…')
  } catch (e) {
    log(String(e.message || e), true)
  }
}

async function reopen() {
  try {
    const res = await py('account_open_browser', { session: props.session.id })
    if (res?.ok) log('正在重新打开浏览器…')
  } catch (e) {
    log(String(e.message || e), true)
  }
}

async function closeSession() {
  try {
    await py('account_shutdown', { session: props.session.id })
  } catch (e) {
    log(String(e.message || e), true)
  }
  emit('close')
}

onMounted(() => {
  unsubscribe = on('browser_event', handleEvent)
  log('会话已建立，等待浏览器就绪…')
})

onUnmounted(() => {
  if (unsubscribe) unsubscribe()
})
</script>

<style scoped>
.session-mask {
  position: fixed;
  inset: 0;
  z-index: 200;
  background: rgba(0, 0, 0, 0.32);
  backdrop-filter: blur(2px);
  display: flex;
  align-items: center;
  justify-content: center;
}

.session-panel {
  width: 560px;
  max-width: 92vw;
  background: var(--vg-bg);
  border-radius: var(--vg-radius-lg);
  box-shadow: var(--vg-shadow-pop);
  padding: 20px 22px;
}

.sp-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin-bottom: 12px;
}

.sp-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--vg-fg);
  letter-spacing: -0.01em;
}

.sp-sub {
  font-size: 12px;
  color: var(--vg-fg-3);
  font-family: var(--vg-mono);
}

.sp-status {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--vg-fg-2);
  background: var(--vg-bg-subtle);
  border-radius: var(--vg-radius-sm);
  box-shadow: var(--vg-ring-soft);
  padding: 8px 12px;
  margin-bottom: 10px;
}

.sp-status.ok {
  background: var(--vg-bg-subtle);
  box-shadow: 0 0 0 1px var(--vg-ok);
  color: var(--vg-ok);
}

.sp-status.err {
  background: var(--vg-danger-soft);
  box-shadow: 0 0 0 1px var(--vg-danger);
  color: var(--vg-danger);
}

.sp-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--vg-fg);
  flex-shrink: 0;
}

.sp-dot.ok { background: var(--vg-ok); }
.sp-dot.err { background: var(--vg-danger); }

.sp-names {
  font-size: 12px;
  color: var(--vg-ok);
  margin-bottom: 10px;
}

.sp-friend-list {
  margin-top: 6px;
  font-size: 12px;
  color: var(--vg-fg-2);
}

.sp-friend-list summary {
  cursor: pointer;
  color: var(--vg-fg-3);
  user-select: none;
}

.sp-friend-list .sp-friend-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 1px 0 1px 12px;
}

.sp-friend-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.sp-friend-id {
  margin-left: auto;
  flex-shrink: 0;
  font-size: 11px;
  color: var(--vg-fg-4);
  font-family: var(--vg-mono);
}

.sp-friend-row.dim { color: var(--vg-fg-4); }

.sp-detected {
  font-size: 12.5px;
  color: var(--vg-fg);
  background: var(--vg-bg-subtle);
  border-radius: var(--vg-radius-sm);
  box-shadow: var(--vg-ring-soft);
  padding: 8px 12px;
  margin-bottom: 10px;
}

.sp-detected .dim { color: var(--vg-fg-3); }

.sp-log {
  height: 240px;
  overflow-y: auto;
  background: var(--vg-bg-subtle);
  border-radius: var(--vg-radius);
  padding: 10px 12px;
  margin-bottom: 14px;
  font-family: var(--vg-mono);
  font-size: 11.5px;
  line-height: 1.65;
}

.sp-line { color: var(--vg-fg-2); word-break: break-all; }
.sp-line.err { color: var(--vg-danger); }

.sp-time { color: var(--vg-fg-4); margin-right: 8px; user-select: none; }

.sp-actions {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
  align-items: center;
}

/* 账号专属浏览器弹层的说明文字 */
.sp-browser-note {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  color: var(--vg-fg-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.btn {
  padding: 7px 14px;
  border: none;
  border-radius: var(--vg-radius-sm);
  background: var(--vg-bg);
  color: var(--vg-fg);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  box-shadow: var(--vg-ring);
  transition: background 0.14s ease;
}

.btn:hover:not(:disabled) { background: var(--vg-bg-hover); }
.btn:disabled { opacity: 0.45; cursor: default; }

.btn.primary {
  background: var(--vg-fg);
  box-shadow: none;
}

.btn.danger {
  background: var(--vg-bg);
  color: var(--vg-danger);
  box-shadow: 0 0 0 1px var(--vg-danger);
}

.btn.danger:hover { background: var(--vg-danger); color: var(--vg-on-accent); }
</style>

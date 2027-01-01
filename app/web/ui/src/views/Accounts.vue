<template>
  <div class="accounts-page">
    <div class="page-head">
      <button class="add-btn" :disabled="running" @click="startAdd">
        ＋ 添加账号
      </button>
    </div>

    <div v-if="accounts.length === 0" class="empty-state">
      <p class="empty-title">还没有任何账号</p>
      <p class="empty-sub">点「＋ 添加账号」会打开浏览器完成登录，登录信息会自动抓取并保存。也可以把已有账号的信息直接编辑保存。</p>
    </div>

    <template v-else>
      <div v-for="(account, index) in accounts" :key="index" class="account-card" :class="{ collapsed: isCollapsed(index) }">
        <button
          type="button"
          class="card-head card-toggle"
          :aria-expanded="!isCollapsed(index)"
          @click="toggleCollapsed(index)"
        >
          <span class="collapse-arrow" :class="{ open: !isCollapsed(index) }" aria-hidden="true" />
          <span class="card-label">{{ account.username || '未知账号' }}</span>
          <span class="card-id">{{ account.unique_id || '无抖音号' }}</span>
          <!-- 今日执行小标签：绿=今天完成，黄=还没跑，红=失败（Apple 药丸徽章） -->
          <span
            class="run-badge"
            :class="runBadge(account).cls"
            :title="runBadge(account).tip"
          >{{ runBadge(account).text }}</span>
          <span class="card-summary">
            {{ account.targets?.length ? `目标 ${account.targets.length} 个` : '未设目标' }}
            <template v-if="account.spark_friends?.length"> · 火花 {{ account.spark_friends.length }}</template>
          </span>
          <span class="head-actions" @click.stop>
            <button
              class="mini-btn browser-btn"
              :disabled="running || !account.profile_folder"
              :title="account.profile_folder ? `打开「${account.username || account.unique_id}」专属的指纹浏览器（与其他账号互不干扰）` : '先完成一次登录才有专属浏览器'"
              @click="startBrowser(account)"
            >
              打开浏览器
            </button>
            <button class="mini-btn" :disabled="running" @click="startRefresh(account)">刷新登录信息</button>
            <button class="remove-btn" @click="removeAt(index)">移除</button>
          </span>
        </button>
        <div v-show="!isCollapsed(index)" class="card-body">
        <div class="form-grid">
          <div class="field half">
            <label class="label">用户名</label>
            <input v-model="account.username" class="input" @input="emitChange">
          </div>
          <div class="field half">
            <label class="label">抖音号</label>
            <input v-model="account.unique_id" class="input" @input="emitChange">
          </div>
          <div class="field">
            <label class="label">目标好友（按抖音号精确匹配）</label>
            <div class="target-head">
              <el-select
                v-model="account.targets"
                class="target-select"
                multiple
                filterable
                allow-create
                default-first-option
                :loading="fetchingFriends[index]"
                :placeholder="friendEntries(account).length ? '从好友列表勾选（可搜名字或抖音号），也可直接输入抖音号回车' : '先点「一键获取好友列表」，或直接输入好友抖音号回车'"
                @change="emitChange"
              >
                <el-option
                  v-for="entry in friendEntries(account)"
                  :key="optionValue(entry)"
                  :label="optionLabel(entry)"
                  :value="optionValue(entry)"
                >
                  <span class="friend-option">
                    <span class="friend-name">{{ entry.display }}</span>
                    <span v-if="entry.uid" class="friend-douyin">UID {{ entry.uid }}</span>
                    <span v-else-if="entry.douyin_id" class="friend-douyin">抖音号 {{ entry.douyin_id }}</span>
                    <span v-else-if="entry.is_group" class="friend-douyin">群聊</span>
                    <span v-else class="friend-douyin">未读到身份</span>
                  </span>
                </el-option>
              </el-select>
              <button
                type="button"
                class="mini-btn spark-btn"
                :disabled="running || fetchingSpark[index] || !account.unique_id"
                :title="account.unique_id ? '扫描会话列表，自动勾选正在续火花的好友' : '先登录拿到抖音号后才能扫描'"
                @click="startSparkFriends(account, index)"
              >
                {{ fetchingSpark[index] ? '正在识别…' : '🔥 一键获取正在续火花' }}
              </button>
            </div>
            <div class="inner-actions">
              <button class="mini-btn" :disabled="running || fetchingFriends[index]" @click="startConversations(account, index)">
                {{ fetchingFriends[index] ? '正在获取…' : '一键获取好友列表' }}
              </button>
              <span class="inner-hint">抓取含折叠组 / 陌生人组 —— 刚刚续过火花的好友也能抓到</span>
            </div>
            <p v-if="account.spark_friends?.length" class="field-hint">
              上次识别到 {{ account.spark_friends.length }} 个正在续火花的好友，已自动勾选 —— 也可手动增删后保存
            </p>
            <p v-if="account.friends?.length" class="field-hint">
              好友列表共 {{ account.friends.length }} 个 —— 已按抖音号匹配；选中标签显示「名字 (抖音号)」，纯名字表示该好友的抖音号没读到、按名字匹配
            </p>
            <p v-else-if="account.conversations?.length" class="field-hint">
              会话名单 {{ account.conversations.length }} 个（旧版只存了名字）—— 点「一键获取好友列表」重新抓一次即可带上抖音号
            </p>
            <p v-else class="field-hint">
              还没有好友名单：点上面的「一键获取好友列表」，或在登录后输入好友抖音号回车
            </p>
          </div>
          <div class="field">
            <label class="label">导出好友聊天记录</label>
            <el-select v-model="exportFriends[index]" class="target-select" filterable allow-create
              default-first-option placeholder="选择好友，或输入好友抖音号 / 会话 ID">
              <el-option
                v-for="entry in friendEntries(account)"
                :key="`export-${optionValue(entry)}`"
                :label="optionValue(entry)"
                :value="optionValue(entry)"
              >
                <span class="friend-option">
                  <span class="friend-name">{{ entry.display }}</span>
                  <span v-if="entry.uid" class="friend-douyin">UID {{ entry.uid }}</span>
                  <span v-else-if="entry.douyin_id" class="friend-douyin">抖音号 {{ entry.douyin_id }}</span>
                  <span v-else-if="entry.is_group" class="friend-douyin">群聊</span>
                </span>
              </el-option>
            </el-select>
            <div style="display: flex; gap: 8px; margin-top: 8px">
              <button class="mini-btn" :disabled="running || !exportFriends[index]" @click="startExport(account, index)">导出 TXT + JSON</button>
              <button class="mini-btn" @click="openExports">打开导出目录</button>
            </div>
            <p class="field-hint">自动向上加载文字消息。图片、视频、语音不导出；结果会注明实际时间范围，无法保证全部历史。打开会话可能改变未读状态。</p>
          </div>
          <!-- 登录 Cookie / 配置目录 / 指纹属于内部实现，默认收起来 -->
          <div class="field adv-row">
            <button type="button" class="adv-toggle" @click="toggleAdvanced(index)">
              {{ isAdvancedOpen(index) ? '收起高级信息' : '高级信息' }}
            </button>
          </div>
          <template v-if="isAdvancedOpen(index)">
            <div class="field">
              <label class="label">登录 Cookie</label>
              <textarea
                v-model="account.cookies"
                class="input textarea"
                rows="3"
                placeholder="JSON 数组；一般由「刷新登录信息」自动写入，不需要手动改"
                @input="emitChange"
              />
            </div>
            <div class="field half">
              <label class="label">浏览器配置目录</label>
              <input :value="account.profile_folder || '（登录后分配）'" class="input disabled" disabled>
            </div>
            <div class="field half">
              <label class="label">浏览器指纹</label>
              <input :value="account.fingerprint || '（每次随机）'" class="input disabled" disabled>
            </div>
          </template>
        </div>
        </div>
      </div>
    </template>

    <BrowserSession
      v-if="activeSession"
      :session="activeSession"
      @saved-login="onSavedLogin"
      @conversations-saved="onConversationsSaved"
      @spark-friends-saved="onSparkFriendsSaved"
      @close="activeSession = null; running = false"
    />
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { py } from '../api'
import BrowserSession from './BrowserSession.vue'

const props = defineProps({
  accounts: { type: Array, required: true },
})
const emit = defineEmits(['change', 'refresh'])

const activeSession = ref(null)
const running = ref(false)
const exportFriends = ref({})
// 每张账号卡的折叠状态，按索引记：多账号时画面是「折叠列表，点开看详情」，
// 默认全部折叠（只有一张卡时展开，避免单账号还要多点一下）
const collapsed = ref({})
// 每张账号卡的「高级信息」展开状态，按索引记
const advanced = ref({})
// 每张账号卡「一键获取好友列表」的进行中状态，按索引记
const fetchingFriends = ref({})
// 每张账号卡「一键获取正在续火花」的进行中状态，按索引记
const fetchingSpark = ref({})

function emitChange() { emit('change') }

// 折叠：多账号默认收起，单账号默认展开（用户手动收过就尊重手动状态）
function toggleCollapsed(index) {
  collapsed.value[index] = !collapsed.value[index]
}

function isCollapsed(index) {
  if (collapsed.value[index] !== undefined) return collapsed.value[index]
  return props.accounts.length > 1
}

// 好友条目：优先 friends（名字+抖音号），旧数据退化成纯名字条目
function friendEntries(account) {
  if (account.friends?.length) return account.friends
  return (account.conversations || []).map((name) => ({
    display: name, douyin_id: '', is_group: false,
  }))
}

// 下拉选项的提交值：抖音号一定带得出来时用「display (douyin_id)」，
// 否则退回纯 display。value 里的两段信息在保存前由后端拆开分别匹配。
function optionValue(entry) {
  return entry.douyin_id ? `${entry.display} (${entry.douyin_id})` : entry.display
}

function optionLabel(entry) {
  return optionValue(entry)
}

// 今日执行小标签：后端按当天日志给出 run_status（完成/失败/空 = 没跑）
function runBadge(account) {
  const status = String(account.run_status || '')
  if (status === '完成') return { cls: 'ok', text: '今日完成', tip: '今天已经成功执行过一轮续火花' }
  if (status === '失败') return { cls: 'err', text: '执行失败', tip: '今天最近一轮执行失败 —— 可点右上角「运行」重试' }
  return { cls: 'wait', text: '待执行', tip: '今天还没跑 —— 可点右上角「运行」，或等定时任务自动执行' }
}

function toggleAdvanced(index) {
  advanced.value[index] = !advanced.value[index]
}

function isAdvancedOpen(index) {
  return Boolean(advanced.value[index])
}

function removeAt(index) {
  props.accounts.splice(index, 1)
  // 折叠/高级/导出选择等按索引记的状态整体前移一位，别让下一张卡继承旧状态
  const shift = (obj) => {
    const next = {}
    for (const [key, value] of Object.entries(obj)) {
      const k = Number(key)
      if (k < index) next[k] = value
      else if (k > index) next[k - 1] = value
    }
    return next
  }
  collapsed.value = shift(collapsed.value)
  advanced.value = shift(advanced.value)
  const shiftKeep = (obj) => shift(obj) // exportFriends 同样按索引记
  exportFriends.value = shiftKeep(exportFriends.value)
  ElMessage({ type: 'info', message: '已从列表移除，保存后生效' })
  emit('change')
}

async function startAdd() {
  await openSession('account_login_start', { mode: 'add' }, '添加账号', '')
}

async function startRefresh(account) {
  await openSession(
    'account_login_start',
    { mode: 'refresh', unique_id: account.unique_id },
    '刷新登录信息',
    account.unique_id,
  )
}

// 打开账号「自己的」指纹浏览器：同一个配置目录 + 同一个固定指纹，
// 登录态与任务执行完全同源。多账号各开各的、互不干扰；同一账号重复
// 打开会自动交接关闭旧的（不占多余资源）。
async function startBrowser(account) {
  await openSession(
    'account_browser_open',
    { unique_id: account.unique_id },
    `账号浏览器 — ${account.username || account.unique_id}`,
    account.unique_id,
  )
}

async function startConversations(account, index) {
  fetchingFriends.value[index] = true
  try {
    await openSession(
      'account_conversations_start',
      { unique_id: account.unique_id },
      '一键获取好友列表',
      account.unique_id,
    )
  } finally {
    // 会话窗口打开后由 BrowserSession 接管进度；按钮只锁住启动那一瞬
    fetchingFriends.value[index] = false
  }
}

// 一键获取「正在续火花」的好友：扫描带火花徽标的会话，完成后自动勾选进目标列表。
// 需要账号有抖音号（会话流程用它找浏览器配置目录），还没有就先提示去登录。
async function startSparkFriends(account, index) {
  if (!account.unique_id) {
    ElMessage({ type: 'warning', message: '这个账号还没有抖音号 —— 请先「刷新登录信息」完成一次登录' })
    return
  }
  fetchingSpark.value[index] = true
  try {
    await openSession(
      'account_spark_friends_start',
      { unique_id: account.unique_id },
      '一键获取正在续火花的好友',
      account.unique_id,
    )
  } finally {
    fetchingSpark.value[index] = false
  }
}

async function startExport(account, index) {
  await openSession('account_chat_export_start',
    { unique_id: account.unique_id, friend: exportFriends.value[index] },
    `导出聊天记录：${exportFriends.value[index]}`, account.unique_id)
}

async function openExports() {
  try { await py('chat_exports_open') }
  catch (e) { ElMessage({ type: 'error', message: String(e.message || e) }) }
}

async function openSession(method, payload, title, uniqueId) {
  if (running.value) return
  running.value = true
  try {
    const res = await py(method, payload)
    if (!res?.ok) throw new Error(res?.error || '启动失败')
    running.value = true
    activeSession.value = {
      id: res.session,
      kind: method === 'account_chat_export_start' ? 'export'
        : method === 'account_spark_friends_start' ? 'spark'
        : method === 'account_conversations_start' ? 'conversations'
        : method === 'account_browser_open' ? 'browser'
        : 'login',
      title,
      uniqueId,
    }
  } catch (e) {
    running.value = false
    ElMessage({ type: 'error', message: String(e.message || e) })
  }
}

function onSavedLogin(payload) {
  const account = payload.account
  if (!account?.unique_id) return
  const index = props.accounts.findIndex(
    (a) => a.unique_id && a.unique_id.toLowerCase() === account.unique_id.toLowerCase(),
  )
  if (index >= 0) {
    // 刷新已有账号：保留目标好友，更新其余字段
    const existing = props.accounts[index]
    props.accounts.splice(index, 1, {
      ...existing,
      username: account.username || existing.username,
      unique_id: account.unique_id,
      cookies: account.cookies,
      profile_folder: account.profile_folder || existing.profile_folder,
      fingerprint: account.fingerprint || existing.fingerprint,
    })
    ElMessage({ type: 'success', message: `已更新「${account.unique_id}」的登录信息` })
  } else {
    // 添加新账号
    props.accounts.push({
      ...account,
      targets: [],
    })
    // 新账号落到列表尾部，自动展开那张卡让用户接着配置目标好友
    collapsed.value[props.accounts.length - 1] = false
    ElMessage({ type: 'success', message: `已添加账号「${account.unique_id}」，已在下方展开` })
  }
  emit('change')
}

function onConversationsSaved(_payload) {
  const count = _payload?.friends?.length ?? _payload?.names?.length ?? 0
  ElMessage({ type: 'success', message: `好友列表已保存（${count} 个），正在刷新…` })
  emit('refresh')
}

// 火花扫描完成：把识别到的「正在续火花」好友直接勾进目标好友列表。
// 勾选值用「名字 (抖音号)」形态（与好友列表下拉一致），运行端按抖音号精确匹配。
function onSparkFriendsSaved(payload) {
  const entries = payload?.friends || []
  if (!entries.length) {
    ElMessage({ type: 'warning', message: '没识别到正在续火花的好友 —— 火花可能已过期' })
    emit('refresh')
    return
  }
  // 对应的账号卡：后端 saved 事件里没有带 unique_id，用当前活跃会话的
  const account = props.accounts.find((a) => a.unique_id === activeSession.value?.uniqueId)
  const picked = entries
    .map((entry) => (entry.douyin_id ? `${entry.display} (${entry.douyin_id})` : entry.display))
  if (account) {
    // 合并去重：保留用户手动加过的目标，火花好友追加在后
    account.targets = [...new Set([...(account.targets || []), ...picked])]
    // 本地同步一份 spark_friends，提示行立刻可见（服务端 refresh 会再校正）
    account.spark_friends = entries
  }
  ElMessage({
    type: 'success',
    message: `已自动勾选 ${picked.length} 个正在续火花的好友（${picked.slice(0, 3).join('、')}${picked.length > 3 ? ' 等' : ''}），记得保存配置`,
  })
  emit('change')
  emit('refresh')
}
</script>

<style scoped>
/* 这一页的控件、卡片、按钮、下拉全部由 styles/theme.css 的设计令牌统一给样式，
 * 这里只留本页特有的排版。以前那份自带配色的样式（indigo + 一堆灰阶）在深色模式下
 * 会变成一整块不跟着系统变的浅色，删掉后由令牌接管。 */
.accounts-page { width: 100%; }

.page-head {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  margin-bottom: 16px;
}

.head-actions {
  margin-left: auto;
  display: flex;
  gap: 6px;
}

/* 折叠卡：头部是可点按钮（点开 = 查看该账号窗口），展开箭头指示状态 */
.card-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  margin: 0 0 16px;
  padding: 0 0 12px;
  border: none;
  background: none;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  border-bottom: 1px solid var(--vg-border-soft);
  transition: color 0.15s ease;
}

.account-card.collapsed { padding-bottom: 12px; }
.account-card.collapsed .card-toggle { margin-bottom: 0; border-bottom: none; }

.card-toggle:hover .card-label { color: var(--vg-accent); }

.collapse-arrow {
  flex-shrink: 0;
  width: 7px;
  height: 7px;
  border-style: solid;
  border-width: 0 1.6px 1.6px 0;
  border-color: transparent currentColor currentColor transparent;
  transform: rotate(45deg);
  color: var(--vg-fg-4);
  transition: transform 0.18s ease, color 0.15s ease;
}

.collapse-arrow.open {
  /* 向下的 V 转成向右的收起箭头 */
  transform: rotate(-45deg);
}

.card-summary {
  margin-left: 8px;
  font-size: 11.5px;
  color: var(--vg-fg-4);
  white-space: nowrap;
}

/* ── 今日执行小标签：Apple 风格药丸徽章 ──
   浅底色 + 深符号字色 + 状态点，圆润度和系统徽章一致（9999 药丸 + 11px 字）。
   三态：ok（绿，已完成）/ wait（黄，还没跑）/ err（红，失败）。 */
.run-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
  padding: 2px 9px 2px 7px;
  border-radius: 9999px;
  font-size: 11px;
  font-weight: 500;
  line-height: 1.5;
  white-space: nowrap;
}

.run-badge::before {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.run-badge.ok {
  background: rgba(52, 199, 89, 0.14);
  color: var(--vg-ok, #1d7d3f);
}

.run-badge.wait {
  background: rgba(255, 204, 0, 0.16);
  color: var(--vg-warn, #99540f);
}

.run-badge.err {
  background: var(--vg-danger-soft);
  color: var(--vg-danger);
}

.head-actions .mini-btn,
.head-actions .remove-btn { margin-left: 0; }

/* 账户列表比通用空状态紧凑一些 */
.empty-state { padding: 24px 0; }

.target-select { width: 100%; }

/* 目标好友行：下拉占满，火花按钮固定在右侧 */
.target-head {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.target-head .target-select { flex: 1; min-width: 0; }

.spark-btn {
  flex-shrink: 0;
  white-space: nowrap;
  color: var(--vg-accent);
}

.spark-btn:hover:not(:disabled) {
  background: var(--vg-accent-soft);
}

.spark-btn:disabled { opacity: 0.45; cursor: default; }

/* 好友列表抓取入口：按钮 + 一句补充说明 */
.inner-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 8px;
}

.inner-hint {
  font-size: 11.5px;
  color: var(--vg-fg-4);
}

/* 高级信息展开开关 */
.adv-toggle {
  padding: 0;
  border: none;
  background: none;
  color: var(--vg-fg-4);
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: color 0.15s ease;
}

.adv-toggle:hover { color: var(--vg-accent); }

/* 好友下拉选项：名字 + 右侧抖音号（或群聊标记） */
.friend-option {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-width: 0;
}

.friend-name {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.friend-douyin {
  margin-left: auto;
  flex-shrink: 0;
  font-size: 11.5px;
  color: var(--vg-fg-4);
  font-family: var(--vg-mono);
}
</style>

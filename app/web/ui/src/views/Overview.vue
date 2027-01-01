<template>
  <div class="overview">
    <!-- 运行状态：一句话说清楚「现在是怎么个跑法、今天跑没跑」 -->
    <section class="run-card">
      <div class="run-head">
        <div class="run-title">
          <span class="run-mode">{{ modeLabel }}</span>
          <span class="run-sub">{{ modeSub }}</span>
        </div>
        <button
          v-if="schedule.mode === 'scheduled' || schedule.mode === 'boot'"
          class="btn"
          @click="$emit(schedule.installed ? 'cancel' : 'reregister')"
        >
          {{ schedule.installed ? '取消注册' : '重新注册' }}
        </button>
      </div>

      <div class="metrics">
        <div class="metric">
          <span class="m-key">今日执行</span>
          <span class="m-val" :class="runClass(schedule.run?.today)">{{ runText(schedule.run?.today) }}</span>
        </div>
        <div class="metric">
          <span class="m-key">昨日执行</span>
          <span class="m-val" :class="runClass(schedule.run?.yesterday)">{{ runText(schedule.run?.yesterday) }}</span>
        </div>
        <div class="metric">
          <span class="m-key">账号</span>
          <span class="m-val">{{ accounts.length ? accounts.length + ' 个' : '还没有' }}</span>
        </div>
        <div class="metric">
          <span class="m-key">保存</span>
          <span class="m-val">{{ status.saveStatus || '就绪' }}</span>
        </div>
      </div>
    </section>

    <!-- 有问题才出现；没问题时不占地方 -->
    <section v-if="problems.length" class="notice" :class="hasError ? 'err' : 'warn'">
      <p v-for="(text, i) in problems" :key="i" class="notice-line">{{ text }}</p>
    </section>

    <Accounts :accounts="accounts" @change="$emit('change')" @refresh="$emit('refresh')" />
  </div>
</template>

<script setup>
import { computed } from 'vue'
import Accounts from './Accounts.vue'

const props = defineProps({
  accounts: { type: Array, required: true },
  schedule: { type: Object, default: () => ({}) },
  status: { type: Object, default: () => ({}) },
  issues: { type: Array, default: () => [] },
  notes: { type: Array, default: () => [] },
})
defineEmits(['change', 'cancel', 'reregister', 'refresh'])

const MODE_TITLES = {
  scheduled: '常驻定时',
  boot: '开机执行',
  config: '只生成配置',
}

const modeLabel = computed(() => MODE_TITLES[props.schedule.mode] || '还没选运行方式')

const modeSub = computed(() => {
  const schedule = props.schedule
  if (schedule.mode === 'scheduled') {
    const time = schedule.run_time ? schedule.run_time.slice(0, 5) : ''
    return `每天 ${time || '—'} 自动执行 · ${schedule.installed ? '已注册到系统' : '尚未注册'}`
  }
  if (schedule.mode === 'boot') {
    return schedule.installed ? '登录后自动检查并补跑' : '尚未注册到系统'
  }
  if (schedule.mode === 'config') return '本机不执行，只编辑配置'
  return '点右上角「运行」选择一种方式'
})

// 错误排在前面，警告加前缀区分；notes 已由上层过滤过
const problems = computed(() => {
  const errors = props.issues.filter(([level]) => level === '错误').map(([, text]) => text)
  const warns = props.issues.filter(([level]) => level !== '错误').map(([, text]) => `提醒：${text}`)
  return [...errors, ...warns, ...(props.notes ?? [])]
})

const hasError = computed(() => props.issues.some(([level]) => level === '错误'))

function runText(entry) {
  if (!entry) return '未执行'
  const time = String(entry.last_at || '').slice(11, 19)
  const result = entry.success ? '成功' : `失败（退出码 ${entry.last_exit_code}）`
  return time ? `${result} · ${time}` : result
}

function runClass(entry) {
  if (!entry) return 'muted'
  return entry.success ? 'ok' : 'err'
}
</script>

<style scoped>
.overview { width: 100%; }

/* 运行状态卡：大标题 + 一行关键指标，Apple 的 dashboard 排法 */
.run-card {
  background: var(--vg-card);
  border-radius: var(--vg-radius);
  box-shadow: var(--vg-shadow-card);
  padding: 20px 22px;
  margin-bottom: 18px;
}

.run-head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}

.run-title { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }

.run-mode {
  font-size: 20px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--vg-fg);
}

.run-sub { font-size: 12.5px; color: var(--vg-fg-3); }

.metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 34px;
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--vg-border-soft);
}

.metric { display: flex; flex-direction: column; gap: 2px; min-width: 84px; }
.m-key { font-size: 11.5px; color: var(--vg-fg-4); }
.m-val { font-size: 13.5px; color: var(--vg-fg); font-weight: 500; }
.m-val.ok { color: var(--vg-ok); }
.m-val.err { color: var(--vg-danger); }
.m-val.muted { color: var(--vg-fg-4); font-weight: 400; }

/* 提醒条 */
.notice {
  border-radius: var(--vg-radius-sm);
  padding: 12px 16px;
  margin-bottom: 18px;
  font-size: 12.5px;
  line-height: 1.7;
}

.notice.err { background: var(--vg-danger-soft); color: var(--vg-danger); }
.notice.warn { background: var(--vg-warn-bg); color: var(--vg-warn); }
.notice-line + .notice-line { margin-top: 2px; }
</style>

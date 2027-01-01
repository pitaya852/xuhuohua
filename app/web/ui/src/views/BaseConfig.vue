<template>
  <div class="config-page">
    <div class="form-grid">
      <div class="field half">
        <label class="label">执行时间</label>
        <el-time-picker
          v-model="config.run_time"
          format="HH:mm:ss"
          value-format="HH:mm:ss"
          placeholder="09:00:00"
          class="time-picker"
          @change="emitChange"
        />
        <p class="field-hint">
          「常驻定时」每天在这个点执行；保存后自动重新注册本机定时任务，只精确到分钟。
        </p>
      </div>

      <div class="field half">
        <label class="label">输出日志级别</label>
        <select v-model="config.log_level" class="input select" @change="emitChange">
          <option v-for="t in options.log_level_options" :key="t" :value="t">{{ t }}</option>
        </select>
      </div>

      <div class="field">
        <label class="label">一言类型</label>
        <div class="checkbox-row">
          <label v-for="t in options.hitokoto_options" :key="t" class="checkbox-item">
            <input type="checkbox" :value="t" v-model="config.hitokoto_types" @change="emitChange">
            <span>{{ t }}</span>
          </label>
        </div>
      </div>

      <div class="field">
        <label class="label">消息模板</label>
        <textarea v-model="config.message_template" class="input textarea" rows="4" placeholder="用回车换行，写入 .env 时自动转成 \n" @input="emitChange" />
      </div>
    </div>

    <Notifications
      :notifications="config.notifications || []"
      :notify-types="options.notify_types || []"
      @change="emitChange"
    />

    <el-collapse v-model="activeNames" class="advanced-collapse">
      <el-collapse-item title="高级配置" name="advanced">
        <div class="form-grid">
          <div class="field">
            <label class="label">代理地址</label>
            <input v-model="config.proxy_address" class="input" placeholder="留空直连；填了任务就走这个代理" @input="emitChange">
          </div>

          <div class="field half">
            <label class="label">时区</label>
            <select v-model="config.tz" class="input select" @change="emitChange">
              <option v-for="t in options.tz_options" :key="t" :value="t">{{ t }}</option>
            </select>
          </div>

          <div class="field third">
            <label class="label">浏览器最长等待（秒）</label>
            <input v-model.number="config.browser_action_timeout" type="number" class="input" :min="ranges.browser_action_timeout?.[0]" :max="ranges.browser_action_timeout?.[1]" @input="emitChange">
          </div>
          <div class="field third">
            <label class="label">扫描总预算（秒）</label>
            <input v-model.number="config.im_scan_timeout" type="number" class="input" :min="ranges.im_scan_timeout?.[0]" :max="ranges.im_scan_timeout?.[1]" @input="emitChange">
          </div>
          <div class="field third">
            <label class="label">门禁等待上限（秒）</label>
            <input v-model.number="config.im_ready_timeout" type="number" class="input" :min="ranges.im_ready_timeout?.[0]" :max="ranges.im_ready_timeout?.[1]" @input="emitChange">
          </div>
          <div class="field third">
            <label class="label">好友列表等待（秒）</label>
            <input v-model.number="config.friend_list_wait_time" type="number" class="input" :min="ranges.friend_list_wait_time?.[0]" :max="ranges.friend_list_wait_time?.[1]" @input="emitChange">
          </div>
          <div class="field third">
            <label class="label">滚动步数上限</label>
            <input v-model.number="config.im_max_steps" type="number" class="input" :min="ranges.im_max_steps?.[0]" :max="ranges.im_max_steps?.[1]" @input="emitChange">
          </div>
          <div class="field third">
            <label class="label">任务重试次数</label>
            <input v-model.number="config.task_retry_times" type="number" class="input" :min="ranges.task_retry_times?.[0]" :max="ranges.task_retry_times?.[1]" @input="emitChange">
          </div>

          <!-- ── 多代理池：按账号顺序分组共用代理，出口 IP 归属地各不相同 ── -->
          <div class="field pool-field">
            <div class="pool-head">
              <span class="pool-title">多代理池</span>
              <button
                type="button"
                class="ios-switch"
                role="switch"
                :aria-checked="pool.enabled"
                :title="pool.enabled ? '已开启 —— 点击关闭，全部账号回到统一代理' : '已关闭 —— 点击开启多代理池'"
                @click="togglePool"
              >
                <span class="ios-switch-knob" />
              </button>
            </div>
            <template v-if="pool.enabled">
              <div class="pool-grid">
                <div class="field third">
                  <label class="label">每 N 个账号一组</label>
                  <input v-model.number="pool.group_size" type="number" class="input" min="1" max="50" @input="emitChange">
                  <p class="field-hint">账号 1-N 走代理 1，账号 N+1 起 走代理 2……</p>
                </div>
              </div>
              <div class="pool-list">
                <div v-for="(address, i) in pool.proxies" :key="i" class="pool-row">
                  <span class="pool-tag">代理 {{ i + 1 }}</span>
                  <input
                    v-model="pool.proxies[i]"
                    class="input"
                    placeholder="http://用户名:密码@1.2.3.4:8080 或 socks5://1.2.3.4:1080"
                    @input="emitChange"
                  >
                  <button class="mini-btn pool-remove" @click="removeProxy(i)">删除</button>
                </div>
                <div v-if="!pool.proxies.length" class="field-hint">还没有代理 —— 点「添加代理」录入</div>
              </div>
              <div style="display: flex; gap: 8px; margin-top: 8px">
                <button class="mini-btn" @click="addProxy">＋ 添加代理</button>
              </div>
              <p class="field-hint">
                代理格式：http:// 或 socks5://（用户名密码可带在地址里）。每个代理 = 一批账号共用一个出口 IP，
                归属地互不相同；代理数量不够时按顺序循环使用。
              </p>
            </template>
            <p v-else class="field-hint">
              已关闭 —— 所有账号使用统一的代理地址（或直连）。开启后可录入多个代理，按每 N 个账号一组分配，出口 IP 归属地互不相同。
            </p>
          </div>
        </div>
      </el-collapse-item>
    </el-collapse>
  </div>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'
import Notifications from './Notifications.vue'

const props = defineProps({
  config: { type: Object, required: true },
  options: { type: Object, required: true },
  proxyPool: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['change'])

const ranges = computed(() => props.options.ranges ?? {})
const activeNames = ref([]) // 默认折叠

// 多代理池是 local.json 的独立块（不进 config/.env），从上层整块拿来编辑
const pool = reactive({
  enabled: Boolean(props.proxyPool?.enabled),
  group_size: Number(props.proxyPool?.group_size) || 5,
  proxies: [...(props.proxyPool?.proxies || [])],
})

function togglePool() {
  pool.enabled = !pool.enabled
  emitChange()
}

function addProxy() {
  pool.proxies.push('')
  emitChange()
}

function removeProxy(index) {
  pool.proxies.splice(index, 1)
  emitChange()
}

function emitChange() {
  // 代理池与表单一起交给上层保存（App.vue 的 save 会把 proxy_pool 传给后端）
  emit('change')
}

// 上层保存前要拿最新代理池：暴露给父组件
defineExpose({
  getProxyPool: () => ({
    enabled: pool.enabled,
    group_size: Number(pool.group_size) || 5,
    proxies: pool.proxies.map((item) => String(item || '').trim()).filter(Boolean),
  }),
})
</script>

<style scoped>
.config-page { width: 100%; }

.form-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 20px;
}

.field {
  flex: 1 1 100%;
  min-width: 200px;
}

.field.half { flex: 1 1 calc(50% - 10px); min-width: 160px; }
.field.third { flex: 1 1 calc(33.3% - 14px); min-width: 140px; }

.label {
  display: block;
  font-size: 12px;
  font-weight: 500;
  margin-bottom: 4px;
  line-height: 1.3;
}

.input {
  display: block;
  width: 100%;
  padding: 6px 8px;
  border-radius: 5px;
  font-size: 13px;
  font-family: inherit;
  outline: none;
}

.select {
  appearance: none;
  background-repeat: no-repeat;
  background-position: right 8px center;
  padding-right: 26px;
  cursor: pointer;
}

.textarea {
  resize: vertical;
  line-height: 1.5;
  min-height: 60px;
}

.checkbox-row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 14px;
}

.checkbox-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 13px;
  cursor: pointer;
  user-select: none;
}

.checkbox-item input[type="checkbox"] {
  width: 14px;
  height: 14px;
  cursor: pointer;
}

.time-picker :deep(.el-input__wrapper) {
  border-radius: 5px;
  box-shadow: none;
  padding: 0 8px;
  height: 32px;
}

.time-picker :deep(.el-input__wrapper:focus-within) {
  box-shadow: 0 0 0 1px var(--vg-focus), var(--vg-focus-ring);
}

.time-picker :deep(.el-input__inner) {
  font-size: 13px;
  font-family: inherit;
}

/* ── 高级配置折叠面板 ── */
.advanced-collapse {
  margin-top: 8px;
  background: var(--vg-bg);
  border-radius: var(--vg-radius);
  box-shadow: var(--vg-shadow-card);
  padding: 0 18px;
}

.advanced-collapse :deep(.el-collapse),
.advanced-collapse :deep(.el-collapse-item__header),
.advanced-collapse :deep(.el-collapse-item__wrap) {
  border: none;
  background: transparent;
}

.advanced-collapse :deep(.el-collapse-item__header) {
  height: 48px;
  font-size: 13px;
  font-weight: 600;
  color: var(--vg-fg);
  letter-spacing: -0.01em;
}

.advanced-collapse :deep(.el-collapse-item__header:hover) { color: var(--vg-fg); }

.advanced-collapse :deep(.el-collapse-item__arrow) { color: var(--vg-fg-3); }

.advanced-collapse :deep(.el-collapse-item__content) {
  padding-bottom: 18px;
  color: inherit;
}

/* ── 多代理池 ── */
.pool-field { flex: 1 1 100%; }

.pool-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 12px;
  border-radius: var(--vg-radius-sm);
  background: var(--vg-bg-subtle);
  margin-bottom: 10px;
}

.pool-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--vg-fg);
}

.pool-grid { margin-bottom: 8px; }

.pool-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.pool-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.pool-tag {
  flex-shrink: 0;
  padding: 3px 10px;
  border-radius: 9999px;
  background: var(--vg-accent-soft);
  color: var(--vg-accent);
  font-size: 11.5px;
  white-space: nowrap;
}

.pool-row .input { flex: 1; min-width: 0; }

.pool-remove { flex-shrink: 0; }

/* ── iOS SwitchButton（与侧栏开机自启同款） ── */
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

.ios-switch:hover { filter: brightness(0.96); }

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

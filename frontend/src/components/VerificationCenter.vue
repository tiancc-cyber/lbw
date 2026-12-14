<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElNotification } from 'element-plus'
import { Bell } from '@element-plus/icons-vue'
import { isChannel } from '../channels'
import { socialApi } from '../api'
import { centerOpen, selected, promptKey, showVerification, prompts, notices, refreshSignal, type Prompt, type Notice } from '../store/verification'
import { session, isPlatformView } from '../store/session'

const route = useRoute()
const router = useRouter()
const current = computed(() => prompts.value.find(p => promptKey(p) === selected.value) || prompts.value[0])
const code = ref('')
const qr = ref('')
const qrError = ref(false)
const posting = ref(false)
const offline = ref(false)
const tick = ref(Date.now())
const receivedAt = ref(Date.now())
const seconds = computed(() => Math.max(0, (current.value?.remaining || 0) - Math.floor((tick.value - receivedAt.value) / 1000)))
const locked = computed(() => !seconds.value || posting.value || current.value?.busy || offline.value)
const tenant = computed(() => isPlatformView.value ? undefined : session.tenantId)
const valid = computed(() => /^[0-9]{4,8}$/.test(code.value))
let timer: number | undefined
let clock: number | undefined
let generation = 0
let lastCheck = 0
let notified = new Set<string>()
let flagged = new Set<number>()

async function poll() {
  const version = ++generation
  window.clearTimeout(timer)
  const include = Date.now() - lastCheck > 60000
  try {
    const data = await socialApi.attention(isPlatformView.value, include, tenant.value)
    if (version !== generation) return
    offline.value = false
    receivedAt.value = tick.value = Date.now()
    const before = current.value
    prompts.value = data.prompts
    if (include) {
      notices.value = data.notices.filter((n: Notice) => isChannel(n.platform))
      const expiring = notices.value.filter(n => /失效|到期|过期|无法读取/.test(n.message))
      if (!centerOpen.value && expiring.some(n => !flagged.has(n.account_id))) {
        ElNotification({
          title: '账号登录提醒', message: expiring.length + ' 个账号已失效或需要检查有效期，点击查看',
          type: 'warning', duration: 6000, onClick: () => showVerification(),
        })
      }
      flagged = new Set(expiring.map(n => n.account_id))
      lastCheck = Date.now()
    }
    if (before && !prompts.value.length && centerOpen.value) {
      centerOpen.value = false
      ElMessage.info('验证等待已结束，请查看分发结果')
    }
    const newPrompts = prompts.value.filter(p => !notified.has(promptKey(p)))
    notified = new Set(prompts.value.map(promptKey))
    if (newPrompts.length && !centerOpen.value) {
      ElNotification({
        title: '发布需要人工验证',
        message: newPrompts.map(p => p.label + ' · ' + p.account_name).join('、') + '，点击处理',
        type: 'warning', duration: 6500, onClick: () => showVerification(),
      })
    }
  } catch {
    if (version === generation) offline.value = true
  } finally {
    if (version === generation) {
      timer = window.setTimeout(poll, prompts.value.length || centerOpen.value ? 1800 : route.path === '/distribute' ? 3500 : 12000)
    }
  }
}

function reset() {
  generation++
  window.clearTimeout(timer)
  centerOpen.value = false
  prompts.value = []
  notices.value = []
  code.value = ''
  lastCheck = 0
}
onMounted(() => { poll(); clock = window.setInterval(() => { tick.value = Date.now() }, 1000) })
onBeforeUnmount(() => { reset(); window.clearInterval(clock) })
watch(tenant, () => { reset(); poll() })
watch(refreshSignal, () => { lastCheck = 0; poll() })
watch(centerOpen, open => { if (open) { lastCheck = 0; poll() } })

async function loadQR() {
  const p = current.value
  qrError.value = false
  if (!centerOpen.value || !p || p.kind !== 'qr') return
  try {
    const blob = await socialApi.verificationQR(p.id, p.tenant_id)
    if (centerOpen.value && current.value?.id === p.id) {
      if (qr.value) URL.revokeObjectURL(qr.value)
      qr.value = URL.createObjectURL(blob)
    }
  } catch { if (current.value?.id === p.id) qrError.value = true }
}
watch([centerOpen, () => current.value?.id], (_, __, cleanUp) => {
  code.value = ''
  cleanUp(() => {
    if (qr.value) URL.revokeObjectURL(qr.value)
    qr.value = ''
  })
  loadQR()
})

async function act(action: 'send' | 'submit' | 'cancel') {
  const p = current.value
  if (!p || locked.value || (action === 'submit' && !valid.value)) return
  posting.value = true
  try {
    const request = socialApi.verify(p.id, action, p.tenant_id, action === 'submit' ? code.value : '')
    code.value = ''
    await request
  } catch (e: any) {
    ElMessage.warning(e.response?.data?.detail || '无法确认操作结果，请查看验证状态')
  } finally {
    code.value = ''
    await poll()
    posting.value = false
  }
}

function configure(n: Notice) {
  centerOpen.value = false
  router.push({ path: '/platform-config', query: { tenantId: n.tenant_id, platform: n.platform } })
}
const label = (p: Prompt) => p.label + ' · ' + p.account_name
</script>

<template>
  <el-button :icon="Bell" :type="prompts.length ? 'warning' : 'default'" size="small"
    :plain="!prompts.length" @click="showVerification()">
    {{ prompts.length ? '等待验证 ' + prompts.length : offline ? '提醒连接中断' : '账号提醒 ' + notices.length }}
  </el-button>
  <el-dialog v-model="centerOpen" title="发布验证与账号提醒" width="min(540px, 94vw)" top="8vh"
    append-to-body destroy-on-close :close-on-click-modal="false">
    <el-alert v-if="offline" title="连接暂时中断，正在重新获取验证状态" type="warning" :closable="false" />
    <template v-if="current">
      <el-select v-if="prompts.length > 1" :model-value="promptKey(current)" @change="(v: string) => selected = v" class="pick">
        <el-option v-for="p in prompts" :key="promptKey(p)" :value="promptKey(p)" :label="label(p) + ' · ' + p.title" />
      </el-select>
      <section class="task">
        <div class="line"><strong>{{ label(current) }}</strong><el-tag type="warning">等待验证 · {{ seconds }} 秒</el-tag></div>
        <div class="scope">{{ current.tenant_name }} · {{ current.title }}</div>
        <p>{{ current.busy ? '已提交操作，等待平台响应…' : current.message }}</p>
        <div v-if="current.kind === 'qr'" class="scan">
          <img v-if="qr && seconds > 0" :src="qr" alt="视频号实名验证二维码" />
          <el-button v-else-if="qrError" @click="loadQR">重新获取二维码</el-button>
          <span v-else>正在获取当前验证状态…</span>
        </div>
        <template v-else>
          <div class="line">
            <el-input v-model="code" type="password" inputmode="numeric" autocomplete="one-time-code" maxlength="8"
              :disabled="locked" placeholder="输入抖音短信验证码" @keyup.enter="act('submit')" />
            <el-button v-if="current.can_send" :disabled="locked" @click="act('send')">获取验证码</el-button>
          </div>
          <div class="hint">仅用于本次发布验证。请核对账号和内容，勿向他人转发验证码。</div>
        </template>
        <div class="line actions">
          <el-popconfirm title="停止等待后请到平台核对是否已发布。确定停止吗？" @confirm="act('cancel')">
            <template #reference><el-button text type="danger" :disabled="locked">停止等待</el-button></template>
          </el-popconfirm>
          <el-button v-if="current.kind === 'sms'" type="primary" :disabled="locked || !valid" :loading="posting" @click="act('submit')">提交验证</el-button>
          <span v-else class="hint">完成后自动继续</span>
        </div>
      </section>
      <div class="hint">关闭窗口不会取消任务。其他账号可继续分发。</div>
    </template>
    <template v-if="notices.length">
      <h4>登录提醒（{{ notices.length }}）</h4>
      <div class="notices">
        <div v-for="n in notices" :key="n.account_id" class="line notice">
          <div>{{ n.tenant_name }} · {{ n.label }} · {{ n.account_name }}<div class="hint">{{ n.message }}</div></div>
          <el-button link type="primary" @click="configure(n)">去处理</el-button>
        </div>
      </div>
    </template>
    <el-empty v-if="!offline && !current && !notices.length" description="暂无待处理的验证或登录提醒" :image-size="70" />
  </el-dialog>
</template>

<style scoped>
.line{display:flex;align-items:center;justify-content:space-between;gap:12px;overflow-wrap:anywhere}
.task{border:1px solid #e2e8f0;border-radius:10px;padding:17px;background:#f8fafc;margin-bottom:10px}
.task strong{color:#18263e;font-size:16px}
.task p{margin:18px 0 12px;line-height:1.6}
.hint,.scope{font-size:13px;color:#64748b;line-height:1.6;margin-top:6px;overflow-wrap:anywhere}
.pick{margin-bottom:12px}
.scan{text-align:center;min-height:160px}
.scan img{max-width:100%;max-height:42vh}
.actions{margin-top:14px}
.notices{max-height:24vh;overflow:auto}
.notice{padding:12px 4px;border-top:1px solid #e5e7eb}
h4{margin:22px 0 8px}
</style>

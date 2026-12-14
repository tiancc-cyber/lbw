<script setup lang="ts">
// 通用平台账号配置组件：扫码登录、检查、cookie 上传。抖音/公众号用各自专用组件，
// 其余 sau 平台（小红书/快手/微博/B站/视频号/知乎等）用本组件，靠 platform prop 区分。
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { refreshSignal } from '../store/verification'
import { ElMessage, ElMessageBox } from 'element-plus'
import { platformApi, socialApi } from '../api'
import { isPlatformView, canWriteContent as canEdit, canManageAccounts } from '../store/session'

const props = defineProps<{
  platform: string
  platformLabel: string
  kind?: 'image' | 'video' | 'article'
  embedded?: boolean
  scopedTenantId?: number | null
}>()

const tenants = ref<any[]>([])
const scopeTenantId = ref<number | null>(props.scopedTenantId ?? null)
const accounts = ref<any[]>([])
const loading = ref(false)

const editOpen = ref(false)
const editLoading = ref(false)
const editingId = ref<number | null>(null)
const form = ref<any>({ name: '', cookie_json: '', remark: '', status: 1 })

const loginOpen = ref(false)
const loginAccount = ref<any>(null)
const qrcode = ref<string | null>(null)
const qrcodeAt = ref<string | null>(null)
const loginStatus = ref('idle')
const phase = ref('')
const loginMessage = ref('')
const loginTimer = ref<number | null>(null)
const clockTimer = ref<number | null>(null)
const tick = ref(0)
const refreshing = ref(false)

const qrAge = computed(() => {
  void tick.value
  if (!qrcodeAt.value) return null
  const t = new Date(qrcodeAt.value.replace(' ', 'T')).getTime()
  return Number.isNaN(t) ? null : Math.max(0, Math.floor((Date.now() - t) / 1000))
})
const qrStale = computed(() => qrAge.value !== null && qrAge.value >= 90)
const kindLabel = computed(() => props.kind === 'video' ? '视频' : props.kind === 'article' ? '文章' : '图文')

// 登录方式：qrcode=扫码；manual=弹出 Chrome 手动输账号密码/验证码；terminal=本地终端。
// 与后端 social_upload.LOGIN_KIND 保持一致，后端返回值优先。
const LOGIN_KIND_MAP: Record<string, 'qrcode' | 'manual' | 'terminal'> = {
  toutiao: 'qrcode', douyin: 'qrcode', xiaohongshu: 'qrcode', kuaishou: 'qrcode', weibo: 'qrcode',
  tencent: 'qrcode', baijiahao: 'qrcode', alipay: 'qrcode', hupu: 'qrcode',
  zhihu: 'manual', xueqiu: 'manual', dayu: 'manual',
  facebook: 'manual', 'facebook-page': 'manual', instagram: 'manual', youtube: 'manual',
  bilibili: 'terminal',
}
const loginKind = ref<'qrcode' | 'manual' | 'terminal'>(LOGIN_KIND_MAP[props.platform] || 'qrcode')
const isQrLogin = computed(() => loginKind.value === 'qrcode')
const isManualLogin = computed(() => loginKind.value === 'manual')
const loginBtnLabel = computed(() => isQrLogin.value ? '扫码登录' : '登录')
const refreshBtnLabel = computed(() => isQrLogin.value ? '刷新二维码' : '重新发起登录')
const terminalCmd = computed(() => `sau ${props.platform} login --account <账号标识>`)

function scopedTenant() { return isPlatformView.value ? (scopeTenantId.value ?? undefined) : undefined }
function formatTime(v: string) { return v ? v.replace('T', ' ').slice(0, 16) : '-' }
function cookieType(v: string) { return v === 'valid' ? 'success' : v === 'invalid' ? 'danger' : 'info' }
function cookieLabel(v: string) { return v === 'valid' ? '有效' : v === 'invalid' ? '已失效' : '未检查' }

async function loadBase() {
  if (props.embedded || !isPlatformView.value) return
  try {
    tenants.value = await platformApi.tenants() as any[]
    if (!scopeTenantId.value && tenants.value.length) scopeTenantId.value = tenants.value[0].id
  } catch { /* 忽略 */ }
}

async function load() {
  loading.value = true
  try {
    accounts.value = await socialApi.accounts({
      all: false, tenant_id: scopedTenant(), platform: props.platform,
    }) as any[]
    refreshSignal.value++
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '账号加载失败')
    accounts.value = []
  } finally { loading.value = false }
}

onMounted(async () => {
  await loadBase()
  if (props.scopedTenantId) scopeTenantId.value = props.scopedTenantId
  await load()
})
onBeforeUnmount(() => { stopPolling() })
watch(scopeTenantId, load)
watch(() => props.scopedTenantId, (v) => { if (v) scopeTenantId.value = v })

function openCreate() {
  editingId.value = null
  form.value = { name: '', cookie_json: '', remark: '', status: 1 }
  editOpen.value = true
}

function openEdit(row: any) {
  editingId.value = row.id
  form.value = {
    name: row.name, cookie_json: '',
    expected_name: row.extra_json?.expected_name,
    remark: row.remark || '', status: row.status,
  }
  editOpen.value = true
}

async function onCookieFile(options: any) {
  const file = options.file?.raw || options.file
  if (file) form.value.cookie_json = await file.text()
}

async function save() {
  if (!form.value.name.trim()) return ElMessage.warning('请填写账号名称')
  editLoading.value = true
  try {
    const data: any = {
      name: form.value.name.trim(),
      platform: props.platform,
      extra: { expected_name: form.value.expected_name?.trim() || "" },
      remark: form.value.remark || null, status: form.value.status,
    }
    const cookie = (form.value.cookie_json || '').trim()
    if (cookie) data.cookie_json = cookie
    if (editingId.value) {
      delete data.platform
      await socialApi.updateAccount(editingId.value, data, scopedTenant())
      ElMessage.success('账号已更新')
    } else {
      const created: any = await socialApi.createAccount(data, scopedTenant())
      ElMessage.success('账号已添加')
      editOpen.value = false
      await load()
      if (!cookie && data.status === 1) startQrLogin(created)
      return
    }
    editOpen.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  } finally { editLoading.value = false }
}

async function remove(row: any) {
  await ElMessageBox.confirm(`确认删除${props.platformLabel}账号「${row.name}」？删除后发布页将不再列出。`, '提示', { type: 'warning' })
  try {
    await socialApi.removeAccount(row.id, scopedTenant())
    ElMessage.success('已删除')
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '删除失败')
  }
}

async function check(row: any) {
  try {
    const res: any = await socialApi.checkAccount(row.id, scopedTenant())
    if (res.valid) ElMessage.success('登录态有效')
    else ElMessage.warning(res.error || '登录态已失效，请重新扫码')
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '检查失败')
  }
}

let loginVersion = 0
function stopPolling() {
  loginVersion++
  stopClock()
  if (loginTimer.value !== null) { window.clearTimeout(loginTimer.value); loginTimer.value = null }
}
function stopClock() {
  if (clockTimer.value !== null) { window.clearInterval(clockTimer.value); clockTimer.value = null }
}
function startClock() {
  stopClock()
  clockTimer.value = window.setInterval(() => { tick.value += 1 }, 1000)
}

async function pollLogin(version: number) {
  if (!loginAccount.value || version !== loginVersion) return
  try {
    const res: any = await socialApi.loginStatus(loginAccount.value.id, scopedTenant())
    if (version !== loginVersion) return
    loginStatus.value = res.status || 'idle'
    phase.value = res.phase || ''
    if (res.login_kind) loginKind.value = res.login_kind
    qrcode.value = res.qrcode || null
    qrcodeAt.value = res.qrcode_at || null
    if (res.status === 'running') {
      loginTimer.value = window.setTimeout(() => pollLogin(version), ['tencent', 'toutiao'].includes(props.platform) ? 450 : 1000)
      loginMessage.value = res.message || `请用${props.platformLabel} App 扫描二维码登录`
    } else if (res.status === 'success' || res.status === 'done') {
      loginStatus.value = 'success'
      loginMessage.value = '登录成功，登录态已加密保存'
      stopPolling()
      ElMessage.success('登录成功')
      await load()
    } else if (res.status === 'failed') {
      loginMessage.value = res.error || '登录失败，请重试'
      stopPolling()
    } else {
      loginStatus.value = 'failed'
      loginMessage.value = '登录会话已结束，请重新发起扫码'
      stopPolling()
    }
  } catch (e: any) {
    if (version !== loginVersion) return
    loginStatus.value = 'failed'
    loginMessage.value = e.response?.data?.detail || '查询登录状态失败'
    stopPolling()
  }
}

async function startQrLogin(row: any) {
  stopPolling()
  loginAccount.value = row
  loginOpen.value = true
  qrcode.value = null
  qrcodeAt.value = null
  phase.value = ''
  loginStatus.value = 'running'
  loginMessage.value = isQrLogin.value ? '正在启动扫码登录…' : '正在启动浏览器，请在弹出的窗口里登录…'
  startClock()
  const version = loginVersion
  try {
    await socialApi.startLogin(row.id, false, scopedTenant())
    await pollLogin(version)
  } catch (e: any) {
    if (version !== loginVersion) return
    stopClock()
    loginStatus.value = 'failed'
    loginMessage.value = e.response?.data?.detail || '启动扫码失败'
  }
}

async function refreshQr() {
  if (!loginAccount.value) return
  refreshing.value = true
  stopPolling()
  qrcode.value = null
  qrcodeAt.value = null
  phase.value = ''
  loginStatus.value = 'running'
  loginMessage.value = isQrLogin.value ? '正在终止旧会话并重新生成二维码…' : '正在终止旧会话并重新打开登录窗口…'
  startClock()
  const version = loginVersion
  try {
    await socialApi.startLogin(loginAccount.value.id, true, scopedTenant())
    await pollLogin(version)
  } catch (e: any) {
    if (version !== loginVersion) return
    stopClock()
    loginStatus.value = 'failed'
    loginMessage.value = e.response?.data?.detail || '刷新二维码失败'
  } finally {
    refreshing.value = false
  }
}

function closeLogin() { stopPolling(); loginOpen.value = false }
</script>

<template>
  <div>
    <div class="toolbar">
      <div v-if="!embedded">
        <h2>{{ platformLabel }}账号</h2>
        <p class="subtitle">{{ platformLabel }}{{ isQrLogin ? '扫码' : '账号密码' }}登录，登录态加密保存且不回显；不同账号独立存储</p>
      </div>
      <p v-else class="account-hint">使用{{ platform === 'tencent' ? '微信' : platformLabel + ' App' }} 扫码并在手机上确认，即可分发{{ platform === 'tencent' ? '图文或视频' : kindLabel }}。</p>
      <div class="toolbar-actions" style="margin-left:auto">
        <el-button v-if="canEdit" type="primary" @click="openCreate"><el-icon><Plus /></el-icon>添加账号</el-button>
      </div>
    </div>

    <template v-if="!embedded">
    <el-alert v-if="isQrLogin" type="info" :closable="false" show-icon style="margin-bottom:14px"
      :title="`添加${platformLabel}账号后点「扫码登录」，会弹出浏览器窗口，用${platform === 'hupu' ? '手机 QQ' : platform === 'tencent' ? '微信' : platformLabel + ' App'} 扫描页面二维码并在手机上确认。二维码通常 5–15 秒生成，过期请点「刷新二维码」。账号标识系统自动生成、用于隔离登录态。可在「一键分发到多平台」提交${kindLabel}。`" />
    <el-alert v-else-if="isManualLogin" type="info" :closable="false" show-icon style="margin-bottom:14px"
      :title="`${platformLabel}是账号密码登录：添加账号后点「登录」，会弹出 Chrome 浏览器窗口，请在窗口里输入账号密码与验证码（可能需二次验证）。登录成功后登录态自动加密保存，即可点「检查」验证。账号标识系统自动生成。可在「一键分发到多平台」提交${kindLabel}。`" />
    <el-alert v-else type="warning" :closable="false" show-icon style="margin-bottom:14px"
      :title="`${platformLabel}需在服务器本地交互终端扫码登录（sau 在后台服务里无法代登）。请在服务器终端执行 sau ${props.platform} login --account <账号标识>，登录后回到本页点「检查」验证。`" />

    </template>
    <div :class="{ 'standalone-table': !embedded }">
      <el-table :data="accounts" v-loading="loading" :empty-text="platformLabel + '暂无账号'" :border="!embedded">
        <el-table-column v-if="isPlatformView && !embedded" prop="tenant_name" label="所属平台" width="120">
          <template #default="{ row }"><el-tag size="small" type="warning" effect="plain">{{ row.tenant_name }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="name" label="账号名称" min-width="150" />
        <el-table-column prop="account_key" label="账号标识" min-width="170" show-overflow-tooltip />
        <el-table-column label="登录态" min-width="165">
          <template #default="{ row }"><el-tag size="small" :type="cookieType(row.cookie_status)">{{ row.cookie_set ? cookieLabel(row.cookie_status) : '未登录' }}</el-tag>
            <div v-if="row.login_notice" style="font-size:12px;line-height:18px;margin-top:4px;color:#a35a08">{{ row.login_notice }}</div></template>
        </el-table-column>
        <el-table-column label="最近登录" width="160">
          <template #default="{ row }">{{ formatTime(row.last_login_at) }}</template>
        </el-table-column>
        <el-table-column label="最近检查" width="160">
          <template #default="{ row }">{{ formatTime(row.last_check_at) }}</template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip />
        <el-table-column label="状态" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 1 ? 'success' : 'info'">{{ row.status === 1 ? '启用' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column v-if="canEdit" label="操作" width="240" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="startQrLogin(row)">{{ loginBtnLabel }}</el-button>
            <el-button link type="primary" @click="check(row)">检查</el-button>
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button v-if="canManageAccounts" link type="danger" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="editOpen" :title="editingId ? `编辑${platformLabel}账号` : `添加${platformLabel}账号`" width="600px">
      <el-form label-width="110px">
        <el-form-item label="账号名称" required>
          <el-input v-model="form.name" maxlength="100" :placeholder="`例如：我的${platformLabel}号`" />
        </el-form-item>
        <el-form-item v-if="['dayu', 'xueqiu'].includes(platform)" label="期望昵称">
          <el-input v-model="form.expected_name" placeholder="选填，登录时核对昵称" />
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="form.status" style="width:120px">
            <el-option label="启用" :value="1" />
            <el-option label="停用" :value="0" />
          </el-select>
        </el-form-item>
        <!-- 扫码类：登录态由扫码自动获取，cookie 导入是高级兜底，默认收起 -->
        <el-collapse v-if="isQrLogin" class="advanced">
          <el-collapse-item :title="editingId ? '高级：更新 cookie（一般不用）' : '高级：已有 cookie 可直接导入（一般不用）'" name="cookie">
            <el-upload :auto-upload="false" :show-file-list="false" :on-change="onCookieFile" accept=".json">
              <el-button size="small">选择 cookie 文件</el-button>
            </el-upload>
            <div class="hint" style="margin-top:6px">已有 Playwright storage_state 文件时可导入跳过扫码；通常直接扫码更简单。已有账号留空表示保留原登录态</div>
            <el-input v-model="form.cookie_json" type="textarea" :rows="4" style="margin-top:8px"
              placeholder="粘贴 storage_state JSON 内容（高级用户）" />
          </el-collapse-item>
        </el-collapse>
        <!-- 账密/终端类：凭据只能通过登录流程获得，不提供手动导入 -->
        <el-alert v-else type="info" :closable="false" show-icon style="margin:0 0 4px"
          :title="`${platformLabel}的登录凭据无法手动填写：保存后点「${isManualLogin ? '登录' : '检查'}」，${isManualLogin ? '在弹出的浏览器窗口输入账号密码自动获取' : '需在服务器终端执行登录命令获取'}。`" />
        <el-form-item label="备注">
          <el-input v-model="form.remark" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="editLoading" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="loginOpen" :title="`${platformLabel}${isQrLogin ? '扫码登录' : '登录'}`" width="480px" :close-on-click-modal="false" @closed="closeLogin">
      <div class="qr-wrap">
        <div v-if="loginStatus === 'success'" class="qr-result success">
          <el-icon :size="56" color="#22c55e"><CircleCheckFilled /></el-icon>
          <div class="qr-result-title">登录成功</div>
          <div class="qr-result-sub">登录态已加密保存，可关闭此窗口</div>
        </div>
        <div v-else-if="loginStatus === 'failed'" class="qr-result failed">
          <el-icon :size="56" color="#ef4444"><CircleCloseFilled /></el-icon>
          <div class="qr-result-title">登录失败</div>
          <div class="qr-result-sub">{{ loginMessage }}</div>
        </div>
        <!-- 账密类：不落二维码，提示去弹出的 Chrome 窗口手动登录 -->
        <div v-else-if="isManualLogin" class="manual-guide">
          <el-icon :size="40" color="#2563eb"><Monitor /></el-icon>
          <div class="manual-guide-title">请在弹出的 Chrome 窗口中登录</div>
          <div class="manual-guide-text">输入账号密码与验证码（可能需短信/二次验证），完成后本窗口会自动检测到并保存登录态。</div>
          <div class="manual-guide-step">若窗口被盖住，请到任务栏找 Chrome / 浏览器图标切换过去。</div>
        </div>
        <!-- 终端类：给出本地执行命令 -->
        <div v-else-if="loginKind === 'terminal'" class="manual-guide">
          <el-icon :size="40" color="#d97706"><Terminal /></el-icon>
          <div class="manual-guide-title">需本地交互终端登录</div>
          <div class="manual-guide-text">后台服务无法代替扫码，请在服务器终端执行：</div>
          <code class="terminal-cmd">{{ terminalCmd }}</code>
        </div>
        <div v-else-if="phase" class="qr-result">
          <el-icon :size="48" color="#2563eb"><CircleCheckFilled v-if="phase === 'scanned'" /><Loading v-else class="is-loading" /></el-icon>
          <div class="qr-result-title">{{ loginMessage }}</div>
        </div>
        <el-image v-else-if="qrcode" :src="qrcode" style="width:280px;height:280px" fit="contain" />
        <div v-else class="qr-placeholder"><el-icon :size="36"><Loading /></el-icon><div>二维码生成中…</div></div>
      </div>
      <p v-if="loginStatus === 'running' && !phase" class="qr-tip">{{ loginMessage }}</p>
      <p v-if="isQrLogin && qrAge !== null && loginStatus === 'running'" class="qr-tip" :class="qrStale ? 'qr-stale' : ''">
        二维码已生成 {{ qrAge }} 秒<span v-if="qrStale">，若扫码提示已过期，请点「刷新二维码」</span>
      </p>
      <template #footer>
        <el-button @click="closeLogin">关闭</el-button>
        <el-button v-if="loginStatus === 'running' && phase !== 'verifying'" type="primary" :loading="refreshing" @click="refreshQr">
          {{ refreshBtnLabel }}
        </el-button>
        <el-button v-else-if="loginStatus === 'failed'" type="primary" :loading="refreshing" @click="refreshQr">
          {{ isQrLogin ? '重新发起扫码' : '重新发起登录' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.standalone-table { background: white; padding: 16px; }
.toolbar { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 16px; }
.toolbar h2 { margin: 0 0 6px; font-size: 20px; font-weight: 600; }
.subtitle { margin: 0; color: #64748b; font-size: 13px; }
.toolbar-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.advanced { margin-bottom: 18px; border-top: none; }
.alert-hint { margin: 0; color: #64748b; font-size: 13px; }
.hint { margin: 0; color: #64748b; font-size: 13px; }
.qr-wrap { display: flex; justify-content: center; align-items: center; min-height: 300px; }
.qr-placeholder { width: 280px; height: 280px; display: flex; flex-direction: column; gap: 12px; align-items: center; justify-content: center; color: #94a3b8; border: 1px dashed #cbd5e1; border-radius: 8px; }
.qr-result { display: flex; flex-direction: column; gap: 8px; align-items: center; justify-content: center; min-height: 280px; text-align: center; }
.qr-result-title { font-size: 18px; font-weight: 600; }
.qr-result.success .qr-result-title { color: #16a34a; }
.qr-result.failed .qr-result-title { color: #dc2626; }
.qr-result-sub { font-size: 13px; color: #64748b; max-width: 320px; }
.qr-tip { text-align: center; color: #475569; font-size: 13px; margin: 8px 0 0; }
.qr-stale { color: #d97706; }
.manual-guide { display: flex; flex-direction: column; gap: 12px; align-items: center; justify-content: center; min-height: 260px; padding: 0 12px; text-align: center; }
.manual-guide-title { font-size: 17px; font-weight: 600; color: #1e293b; }
.manual-guide-text { font-size: 13px; color: #475569; line-height: 1.6; max-width: 380px; }
.manual-guide-step { font-size: 12px; color: #94a3b8; }
.terminal-cmd { display: block; width: 100%; padding: 10px 12px; background: #f1f5f9; border: 1px solid #e2e8f0; border-radius: 6px; font-size: 12px; color: #0f172a; word-break: break-all; user-select: all; }
</style>

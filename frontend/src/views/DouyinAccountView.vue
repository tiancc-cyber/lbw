<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { refreshSignal } from '../store/verification'
import { ElMessage, ElMessageBox } from 'element-plus'
import { platformApi, socialApi } from '../api'
import { isPlatformView, canWriteContent as canEdit, canManageAccounts } from '../store/session'

const props = defineProps<{ embedded?: boolean; scopedTenantId?: number | null }>()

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
const loginMessage = ref('')
const loginTimer = ref<number | null>(null)
const clockTimer = ref<number | null>(null)
const tick = ref(0)
const refreshing = ref(false)

const qrAge = computed(() => {
  void tick.value // 每秒触发一次重算
  if (!qrcodeAt.value) return null
  const t = new Date(qrcodeAt.value.replace(' ', 'T')).getTime()
  return Number.isNaN(t) ? null : Math.max(0, Math.floor((Date.now() - t) / 1000))
})
const qrStale = computed(() => qrAge.value !== null && qrAge.value >= 90)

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
      all: false, tenant_id: scopedTenant(), platform: 'douyin',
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
      remark: form.value.remark || null, status: form.value.status,
    }
    const cookie = (form.value.cookie_json || '').trim()
    if (cookie) data.cookie_json = cookie
    if (editingId.value) {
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
  await ElMessageBox.confirm(`确认删除抖音账号「${row.name}」？删除后发布页将不再列出。`, '提示', { type: 'warning' })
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
    qrcode.value = res.qrcode || null
    qrcodeAt.value = res.qrcode_at || null
    if (res.status === 'running') {
      loginTimer.value = window.setTimeout(() => pollLogin(version), 1000)
      loginMessage.value = res.message || (qrcode.value ? '请用抖音 App 扫描二维码登录' : '正在生成二维码，请稍候…')
    } else if (res.status === 'success' || res.status === 'done') {
      // 后端把 cookie 取走后状态变 done，同样是成功，不能当成"会话已结束"
      loginStatus.value = 'success'
      loginMessage.value = '扫码登录成功，登录态已加密保存'
      stopPolling()
      ElMessage.success('扫码登录成功')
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
  loginStatus.value = 'running'
  loginMessage.value = '正在启动扫码登录…'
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
  loginStatus.value = 'running'
  loginMessage.value = '正在终止旧会话并重新生成二维码…'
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
        <h2>抖音配置</h2>
        <p class="subtitle">扫码添加抖音账号，登录态加密保存且不回显；不同账号各自扫码、独立存储</p>
      </div>
      <p v-else class="account-hint">使用抖音 App 扫码登录。发布时如需短信验证，请在「等待验证」中处理。</p>
      <div class="toolbar-actions" style="margin-left:auto">
        <el-select v-if="isPlatformView && !embedded" v-model="scopeTenantId" size="default" style="width:150px" placeholder="选择平台">
          <el-option v-for="t in tenants" :key="t.id" :label="t.name" :value="t.id" />
        </el-select>
        <el-button v-if="canEdit" type="primary" @click="openCreate"><el-icon><Plus /></el-icon>添加账号</el-button>
      </div>
    </div>

    <template v-if="!embedded">
    <el-alert type="info" :closable="false" show-icon style="margin-bottom:14px"
      title="用抖音 App 扫码并在手机确认。登录有效期由平台决定。发布时如需短信验证，可在顶部「等待验证」中处理。" />

    </template>
    <div :class="{ 'standalone-table': !embedded }">
      <el-table :data="accounts" v-loading="loading" empty-text="暂无抖音账号" :border="!embedded">
        <el-table-column v-if="isPlatformView && !embedded" prop="tenant_name" label="所属平台" width="120">
          <template #default="{ row }"><el-tag size="small" type="warning" effect="plain">{{ row.tenant_name }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="name" label="账号名称" min-width="150" />
        <el-table-column prop="account_key" label="账号标识" min-width="160" show-overflow-tooltip />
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
            <el-button link type="primary" @click="startQrLogin(row)">扫码登录</el-button>
            <el-button link type="primary" @click="check(row)">检查</el-button>
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button v-if="canManageAccounts" link type="danger" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="editOpen" :title="editingId ? '编辑抖音账号' : '添加抖音账号'" width="600px">
      <el-form label-width="100px">
        <el-form-item label="账号名称" required>
          <el-input v-model="form.name" maxlength="100" placeholder="例如：陇八味抖音号" />
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="form.status" style="width:120px">
            <el-option label="启用" :value="1" />
            <el-option label="停用" :value="0" />
          </el-select>
        </el-form-item>
        <el-form-item :label="editingId ? '更新 cookie' : 'cookie JSON（可选）'">
          <el-upload :auto-upload="false" :show-file-list="false" :on-change="onCookieFile" accept=".json">
            <el-button size="small">选择 cookie 文件</el-button>
          </el-upload>
          <div class="hint" style="margin-top:6px">不填则走扫码登录；已有账号留空表示保留原登录态</div>
          <el-input v-model="form.cookie_json" type="textarea" :rows="4" style="margin-top:8px"
            placeholder="也可以直接粘贴 Playwright storage_state JSON 内容" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="editLoading" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="loginOpen" title="抖音扫码登录" width="480px" :close-on-click-modal="false" @closed="closeLogin">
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
        <el-image v-else-if="qrcode" :src="qrcode" style="width:280px;height:280px" fit="contain" />
        <div v-else class="qr-placeholder"><el-icon :size="36"><Loading /></el-icon><div>二维码生成中…</div></div>
      </div>
      <p v-if="loginStatus === 'running'" class="qr-tip">{{ loginMessage }}</p>
      <p v-if="qrAge !== null && loginStatus === 'running'" class="qr-tip" :class="qrStale ? 'qr-stale' : ''">
        二维码已生成 {{ qrAge }} 秒<span v-if="qrStale">，若扫码提示已过期，请点「刷新二维码」</span>
      </p>
      <template #footer>
        <el-button @click="closeLogin">关闭</el-button>
        <el-button v-if="loginStatus === 'running'" type="primary" :loading="refreshing" @click="refreshQr">
          刷新二维码
        </el-button>
        <el-button v-else-if="loginStatus === 'failed'" type="primary" :loading="refreshing" @click="refreshQr">
          重新发起扫码
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.standalone-table { background: white; padding: 16px; }
.toolbar { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 16px; }
.toolbar h2 { margin: 0 0 6px; font-size: 20px; font-weight: 600; }
.subtitle, .hint { margin: 0; color: #64748b; font-size: 13px; }
.toolbar-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.qr-wrap { display: flex; justify-content: center; align-items: center; min-height: 300px; }
.qr-placeholder { width: 280px; height: 280px; display: flex; flex-direction: column; gap: 12px; align-items: center; justify-content: center; color: #94a3b8; border: 1px dashed #cbd5e1; border-radius: 8px; }
.qr-result { display: flex; flex-direction: column; gap: 8px; align-items: center; justify-content: center; min-height: 280px; text-align: center; }
.qr-result-title { font-size: 18px; font-weight: 600; }
.qr-result.success .qr-result-title { color: #16a34a; }
.qr-result.failed .qr-result-title { color: #dc2626; }
.qr-result-sub { font-size: 13px; color: #64748b; max-width: 320px; }
.qr-tip { text-align: center; color: #475569; font-size: 13px; margin: 8px 0 0; }
.qr-stale { color: #d97706; }
</style>

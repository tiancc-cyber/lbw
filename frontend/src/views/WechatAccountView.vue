<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { platformApi, wechatApi } from '../api'
import { isPlatformView, canWriteContent as canEdit, canManageAccounts } from '../store/session'

const props = defineProps<{ embedded?: boolean; scopedTenantId?: number | null }>()

const accounts = ref<any[]>([])
const tenants = ref<any[]>([])
const scopeTenantId = ref<number | null>(props.scopedTenantId ?? null)
const loading = ref(false)

const editOpen = ref(false)
const editLoading = ref(false)
const helpOpen = ref(false)
const editingId = ref<number | null>(null)
const form = ref<any>({ name: '', app_id: '', app_secret: '', remark: '', status: 1 })

const emptyForm = () => ({ name: '', app_id: '', app_secret: '', remark: '', status: 1 })

// 浏览器密码管理器常把登录用户名自动填进 AppID（如 superadmin）。
// 弹窗打开后再清一次敏感字段，确保新增时始终是空值、无默认值。
function clearAutofill() {
  if (editingId.value) return
  nextTick(() => {
    form.value.app_id = ''
    form.value.app_secret = ''
  })
}


function scopedTenant() { return isPlatformView.value ? (scopeTenantId.value ?? undefined) : undefined }

async function loadBase() {
  if (isPlatformView.value && !props.embedded) {
    try {
      tenants.value = await platformApi.tenants() as any[]
      if (!scopeTenantId.value && tenants.value.length) scopeTenantId.value = tenants.value[0].id
    } catch { /* 忽略 */ }
  }
}

async function load() {
  loading.value = true
  try {
    accounts.value = await wechatApi.accounts({
      all: isPlatformView.value,
      tenant_id: scopedTenant(),
    }) as any[]
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '公众号列表加载失败')
    accounts.value = []
  } finally { loading.value = false }
}

onMounted(async () => {
  await loadBase()
  if (props.scopedTenantId) scopeTenantId.value = props.scopedTenantId
  await load()
})
watch(scopeTenantId, load)
watch(() => props.scopedTenantId, (v) => { if (v) scopeTenantId.value = v })

function openCreate() {
  editingId.value = null
  form.value = emptyForm()
  editOpen.value = true
}

function openEdit(row: any) {
  editingId.value = row.id
  form.value = {
    name: row.name, app_id: row.app_id, app_secret: '', remark: row.remark || '', status: row.status,
  }
  editOpen.value = true
}

async function save() {
  if (!form.value.name.trim()) return ElMessage.warning('请填写公众号名称')
  if (!form.value.app_id.trim()) return ElMessage.warning('请填写 AppID')
  if (!editingId.value && !form.value.app_secret.trim()) return ElMessage.warning('请填写 AppSecret')
  editLoading.value = true
  try {
    const data: any = {
      name: form.value.name.trim(), app_id: form.value.app_id.trim(),
      remark: form.value.remark || null, status: form.value.status,
    }
    if (form.value.app_secret.trim()) data.app_secret = form.value.app_secret.trim()
    if (editingId.value) await wechatApi.updateAccount(editingId.value, data, scopedTenant())
    else await wechatApi.createAccount(data, scopedTenant())
    ElMessage.success(editingId.value ? '公众号已更新' : '公众号已添加')
    editOpen.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  } finally { editLoading.value = false }
}

const checking = ref<number | null>(null)
async function check(row: any) {
  checking.value = row.id
  try {
    await wechatApi.checkAccount(row.id, scopedTenant())
    ElMessage.success('公众号访问凭证可用，未发送草稿')
  } catch (e: any) {
    const detail = e.response?.data?.detail || (e.code === 'ECONNABORTED'
      ? '检查超时，请稍后重试。' : '未收到后台响应，请确认服务正在运行。')
    await ElMessageBox.alert(detail, '公众号检查失败 · ' + row.name, {
      type: 'warning', confirmButtonText: '知道了', closeOnClickModal: false,
    }).catch(() => {})
  } finally { checking.value = null }
}

async function remove(row: any) {
  await ElMessageBox.confirm(`确认删除公众号「${row.name}」？删除后发布页面将不再列出。`, '提示', { type: 'warning' })
  try {
    await wechatApi.removeAccount(row.id, scopedTenant())
    ElMessage.success('已删除')
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '删除失败')
  }
}

function formatTime(v: string) { return v ? v.replace('T', ' ').slice(0, 16) : '-' }
</script>

<template>
  <div>
    <div class="toolbar">
      <div v-if="!embedded">
        <h2>公众号配置</h2>
        <p class="subtitle">配置可发布到草稿箱的公众号白名单（AppID + AppSecret），密钥加密保存且不回显</p>
      </div>
      <p v-else class="account-hint">使用 AppID 和 AppSecret 连接公众号，文章将保存到草稿箱。</p>
      <div class="toolbar-actions" style="margin-left:auto">
        <el-select v-if="isPlatformView && !embedded" v-model="scopeTenantId" size="default" style="width:150px" placeholder="选择平台">
          <el-option v-for="t in tenants" :key="t.id" :label="t.name" :value="t.id" />
        </el-select>
        <el-button @click="helpOpen = true"><el-icon><QuestionFilled /></el-icon>配置说明</el-button>
        <el-button v-if="canEdit" type="primary" @click="openCreate"><el-icon><Plus /></el-icon>添加公众号</el-button>
      </div>
    </div>

    <template v-if="!embedded">
      <el-alert type="info" :closable="false" show-icon style="margin-bottom:14px"
        title="AppSecret 只在添加/修改时填写，保存后不回显；留空表示保留原密钥。后端服务器出口 IP 必须加入公众号的 API IP 白名单，否则发布会报 40164。" >
        <template #default>
          <div class="alert-text">
            AppID / AppSecret 的获取路径与白名单配置步骤见右上角「配置说明」。
            <el-button link type="primary" @click="helpOpen = true">立即查看</el-button>
          </div>
        </template>
      </el-alert>
    </template>
    <div :class="{ 'standalone-table': !embedded }">
      <el-table :data="accounts" v-loading="loading" empty-text="暂无公众号" :border="!embedded">
        <el-table-column v-if="isPlatformView && !embedded" prop="tenant_name" label="所属平台" width="120">
          <template #default="{ row }"><el-tag size="small" type="warning" effect="plain">{{ row.tenant_name }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="name" label="公众号名称" min-width="160" show-overflow-tooltip />
        <el-table-column prop="app_id" label="AppID" min-width="200" show-overflow-tooltip />
        <el-table-column label="密钥" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.secret_set ? 'success' : 'danger'">{{ row.secret_set ? '已配置' : '缺失' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip />
        <el-table-column label="状态" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 1 ? 'success' : 'info'">{{ row.status === 1 ? '启用' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="添加时间" width="150">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column v-if="canEdit" label="操作" width="190" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" :loading="checking === row.id" :disabled="row.status !== 1" @click="check(row)">检查</el-button>
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button v-if="canManageAccounts" link type="danger" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="editOpen" :title="editingId ? '编辑公众号' : '添加公众号'" width="560px"
      @opened="clearAutofill">
      <el-form label-position="top" autocomplete="off">
        <el-form-item label="公众号名称（发布时供选择，便于识别）">
          <el-input v-model="form.name" name="wx_account_name" autocomplete="off"
            placeholder="例如：陇八味品牌官方" />
        </el-form-item>
        <el-form-item label="AppID">
          <el-input v-model="form.app_id" name="wx_app_id_field" autocomplete="off"
            placeholder="微信公众号 AppID，例如 wx 开头的 18 位字符" />
        </el-form-item>
        <el-form-item label="AppSecret">
          <el-input v-model="form.app_secret" name="wx_app_secret_field" type="password" show-password
            autocomplete="new-password"
            :placeholder="editingId ? '留空表示保留原密钥' : '请输入 AppSecret'" />
          <div class="field-help">
            不知道在哪里找？<el-button link type="primary" @click="helpOpen = true">查看获取 Key 与白名单说明</el-button>
          </div>
        </el-form-item>
        <el-form-item label="备注（选填）">
          <el-input v-model="form.remark" placeholder="例如：品牌主号 / 门店号" />
        </el-form-item>
        <el-form-item label="状态">
          <el-switch v-model="form.status" :active-value="1" :inactive-value="0" active-text="启用" inactive-text="停用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="editLoading" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="helpOpen" title="公众号 Key 获取与 IP 白名单配置说明" width="680px">
      <div class="help-body">
        <h3>一、获取 AppID / AppSecret</h3>
        <ol>
          <li>访问微信开发者平台 <a href="https://developers.weixin.qq.com/platform/" target="_blank" rel="noopener">https://developers.weixin.qq.com/platform/</a>，用管理员微信扫码登录，进入 <b>我的业务 → 公众号/服务号</b>（旧版入口：微信公众平台 → 设置与开发 → 基本配置）。</li>
          <li>在 <b>基础信息 → 开发信息</b> 中直接复制 <b>开发者 ID（AppID）</b>。</li>
          <li>点击 <b>开发者密码（AppSecret）→ 重置 / 启用</b>，管理员扫码确认后立刻复制保存。<b>新密钥只显示一次</b>，忘记只能重置；重置后旧密钥约 10 分钟失效。</li>
          <li>把两个值粘贴进本页的添加表单，名称自定义即可（发布时用来区分公众号）。AppSecret 加密入库、不回显；编辑时留空表示保留原密钥。</li>
        </ol>
        <el-alert type="warning" :closable="false" show-icon class="help-alert"
          title="若 AppSecret 被冻结，获取 token 会返回 40243，需先在平台解冻；未认证账号的接口权限也可能不足。" />

        <h3>二、API IP 白名单（必须配置）</h3>
        <p>白名单填的是<strong>运行本系统后端的服务器出口公网 IP</strong>，不是浏览器电脑的 IP。微信要求调用 access_token 及服务端接口时，来源 IP 都必须在白名单内。</p>
        <ol>
          <li>在同一页面的 <b>开发信息 → API IP 白名单</b> 添加（旧版：微信公众平台 → 开发管理 → 开发设置 → 开发者 ID → IP 白名单）。</li>
          <li>本机开发填本机宽带出口 IP；部署到云上填服务器弹性公网 IP（EIP）或 NAT 网关出口 IP。有多个出口就逐条添加。</li>
          <li>在<strong>后端服务器</strong>执行 <code>curl ifconfig.me</code> 查看出口 IP；也可以在云控制台查 EIP。</li>
          <li>保存后等待数分钟生效（最长约 10 分钟）。支持具体 IP 与 CIDR 段（如 <code>1.2.3.4/24</code>），不支持 <code>172.0.0.*</code> 和 <code>IP:端口</code> 形式。</li>
          <li>验证：发布失败若返回 <code>errcode=40164</code>，错误文案里的 IP 就是真实出口 IP，把它加进白名单即可；<code>61004</code> 表示 token 接口调用来源未加白。</li>
        </ol>
        <el-alert type="info" :closable="false" show-icon class="help-alert"
          title="白名单是公众号级配置：每个要发布的公众号都要单独添加。A 公众号调用、B 公众号加白会一直报 40164。出口 IP 会变的环境请绑定固定 EIP / NAT 网关。" />

        <h3>三、密钥安全</h3>
        <ul>
          <li>AppSecret 不要发到聊天群、代码库或文档里；泄露后立即在平台重置，并回到本页更新密钥（保存后会自动清除旧 token 缓存）。</li>
          <li>本系统只保存密文，列表不再展示密钥明文；同一平台内公众号名称与 AppID 不能重复。</li>
        </ul>
        <div class="help-links">
          官方文档：
          <a href="https://developers.weixin.qq.com/platform/" target="_blank" rel="noopener">微信开发者平台</a>
          · <a href="https://developers.weixin.qq.com/doc/subscription/guide/dev/api/README.html" target="_blank" rel="noopener">服务端 API 调用说明</a>
          · <a href="https://developers.weixin.qq.com/doc/oplatform/developers/basic_func/ip_whitelist" target="_blank" rel="noopener">API IP 白名单</a>
        </div>
      </div>
      <template #footer><el-button type="primary" @click="helpOpen = false">知道了</el-button></template>
    </el-dialog>
  </div>
</template>

<style scoped>
.standalone-table { background: white; padding: 16px; }
.toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; gap: 16px; }
.toolbar-actions { display: flex; gap: 8px; }
.toolbar h2 { margin: 0; font-size: 20px; }
.subtitle { margin: 4px 0 0; color: #94a3b8; font-size: 13px; }
.alert-text { font-size: 12px; line-height: 1.6; }
.field-help { margin-top: 4px; font-size: 12px; color: #94a3b8; }
.help-body { max-height: 62vh; overflow-y: auto; padding-right: 6px; font-size: 13px; line-height: 1.8; color: #475569; }
.help-body h3 { margin: 4px 0 8px; font-size: 14px; color: #1e293b; }
.help-body h3:not(:first-child) { margin-top: 20px; }
.help-body ol, .help-body ul { margin: 0; padding-left: 20px; }
.help-body li { margin-bottom: 6px; }
.help-body p { margin: 0 0 8px; }
.help-body code { padding: 1px 5px; border-radius: 3px; background: #f1f5f9; font-size: 12px; }
.help-body a { color: var(--el-color-primary); text-decoration: none; }
.help-body a:hover { text-decoration: underline; }
.help-alert { margin: 10px 0; }
.help-links { margin-top: 16px; font-size: 12px; }
.help-links a { color: var(--el-color-primary); text-decoration: none; }
.help-links a:hover { text-decoration: underline; }
</style>

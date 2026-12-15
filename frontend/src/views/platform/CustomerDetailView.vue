<script setup lang="ts">
import { deployLabel } from '../../utils/site'
import { roleLabels } from '../../store/session'
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { authApi, platformApi } from '../../api'
import { enterTenantView } from '../../store/session'

const route = useRoute()
const router = useRouter()
const tenantId = Number(route.params.id)

const loading = ref(false)
const config = ref<any>(null)

const brandEdit = reactive({ platform_name: '', logo_url: '', primary_color: '#2563eb' })
const memberDialog = ref(false)
const memberEditing = ref<number | null>(null)
const memberForm = reactive({ account: '', password: '', display_name: '', role: 'viewer' })

async function load() {
  loading.value = true
  try {
    config.value = await platformApi.tenantConfig(tenantId)
    const b = config.value?.site?.brand_json || {}
    brandEdit.platform_name = b.platform_name || b.brand_name || ''
    brandEdit.logo_url = b.logo_url || ''
    brandEdit.primary_color = b.primary_color || '#2563eb'
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '加载客户详情失败')
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function saveBranding() {
  try {
    await platformApi.updateBranding(tenantId, { ...brandEdit })
    ElMessage.success('客户后台品牌已保存')
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  }
}

function openMemberCreate() {
  memberEditing.value = null
  Object.assign(memberForm, { account: '', password: '', display_name: '', role: 'viewer' })
  memberDialog.value = true
}
function openMemberEdit(row: any) {
  memberEditing.value = row.id
  Object.assign(memberForm, { account: row.account, password: '', display_name: row.display_name || '', role: row.role })
  memberDialog.value = true
}

async function saveMember() {
  if (!memberForm.account.trim()) return ElMessage.warning('请输入账号')
  try {
    if (memberEditing.value) {
      await platformApi.updateTenantMemberRole(tenantId, memberEditing.value, memberForm.role)
    } else {
      if (!memberForm.password) return ElMessage.warning('请输入初始密码')
      await platformApi.createTenantMember(tenantId, { ...memberForm })
    }
    ElMessage.success('保存成功')
    memberDialog.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  }
}

async function removeMember(row: any) {
  try {
    await ElMessageBox.confirm(`确认移除成员「${row.account}」？`, '提示', { type: 'warning' })
    await platformApi.removeTenantMember(tenantId, row.id)
    ElMessage.success('已移除')
    await load()
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error(e.response?.data?.detail || '操作失败')
  }
}

async function enterTenant() {
  try {
    const res: any = await authApi.switchTenant(tenantId)
    enterTenantView(tenantId, config.value?.tenant_name || '客户', res)
    ElMessage.success('已进入客户系统')
    router.push('/dashboard')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '进入失败')
  }
}

const members = () => (config.value?.members || []).map((m: any) => ({ ...m, id: m.user_id }))
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h2>客户详情 · {{ config?.tenant_name || '客户' }}</h2>
        <p>客户的官网配置、后台品牌与成员，密码均不回显</p>
      </div>
      <div class="head-actions">
        <el-button @click="router.push('/platform/customers')"><el-icon><Back /></el-icon>返回列表</el-button>
        <el-button type="primary" @click="enterTenant"><el-icon><Login /></el-icon>进入客户系统</el-button>
      </div>
    </div>

    <template v-if="config">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-card>
            <template #header>官网配置</template>
            <el-descriptions :column="1" border size="small">
              <el-descriptions-item label="站点名称">{{ config.site?.site_name || '-' }}</el-descriptions-item>
              <el-descriptions-item label="域名">{{ config.site?.domain || '-' }}</el-descriptions-item>
              <el-descriptions-item label="官网工作目录">{{ config.site?.source_path || '-' }}</el-descriptions-item>
            </el-descriptions>
          </el-card>
        </el-col>
        <el-col :span="12">
          <el-card v-if="config.site?.deploy_driver === 'ftp'">
            <template #header>FTPS 配置</template>
            <el-descriptions :column="1" border size="small">
              <el-descriptions-item label="主机">{{ config.ftp?.host || '未配置' }}</el-descriptions-item>
              <el-descriptions-item label="端口">{{ config.ftp?.port || '-' }}</el-descriptions-item>
              <el-descriptions-item label="用户名">{{ config.ftp?.username || '-' }}</el-descriptions-item>
              <el-descriptions-item label="远程路径">{{ config.ftp?.remote_path || '-' }}</el-descriptions-item>
              <el-descriptions-item label="密码">
                {{ config.ftp?.password_set ? '已加密保存（不回显）' : '未设置' }}
              </el-descriptions-item>
            </el-descriptions>
          </el-card>
          <el-card v-else>
            <template #header>官网发布</template>
            <el-descriptions :column="1" border size="small">
              <el-descriptions-item label="发布状态">{{ deployLabel(config.site?.deploy_state) }}</el-descriptions-item>
              <el-descriptions-item label="官网文件">{{ config.site?.source_ready ? '已就绪' : '待接入' }}</el-descriptions-item>
              <el-descriptions-item label="输出目录">{{ config.site?.destination || '—' }}</el-descriptions-item>
            </el-descriptions>
          </el-card>
        </el-col>
      </el-row>

      <el-card style="margin-top:16px">
        <template #header>客户后台品牌</template>
        <el-form label-position="top" inline>
          <el-form-item label="后台名称"><el-input v-model="brandEdit.platform_name" style="width:220px" /></el-form-item>
          <el-form-item label="Logo 地址"><el-input v-model="brandEdit.logo_url" style="width:260px" /></el-form-item>
          <el-form-item label="主题色"><el-color-picker v-model="brandEdit.primary_color" /></el-form-item>
          <el-form-item label=" "><el-button type="primary" @click="saveBranding">保存品牌</el-button></el-form-item>
        </el-form>
      </el-card>

      <el-card style="margin-top:16px">
        <template #header>
          <div class="card-head">
            <span>客户成员（此处管理客户自己的用户）</span>
            <el-button type="primary" size="small" @click="openMemberCreate"><el-icon><Plus /></el-icon>新建成员</el-button>
          </div>
        </template>
        <el-table :data="members()" size="small" border>
          <el-table-column prop="account" label="账号" min-width="160" />
          <el-table-column prop="display_name" label="姓名" min-width="140" />
          <el-table-column label="租户角色" min-width="130">
            <template #default="{ row }">{{ roleLabels[row.role] || row.role }}</template>
          </el-table-column>
          <el-table-column label="操作" width="160" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openMemberEdit(row)">改角色</el-button>
              <el-button link type="danger" @click="removeMember(row)">移除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </template>

    <el-dialog v-model="memberDialog" :title="memberEditing ? '修改成员角色' : '新建客户成员'" width="460px">
      <el-form label-position="top">
        <el-form-item label="账号">
          <el-input v-model="memberForm.account" :disabled="!!memberEditing" placeholder="登录账号" />
        </el-form-item>
        <el-form-item v-if="!memberEditing" label="初始密码">
          <el-input v-model="memberForm.password" placeholder="密码至少 8 位" type="password" show-password />
        </el-form-item>
        <el-form-item label="姓名"><el-input v-model="memberForm.display_name" /></el-form-item>
        <el-form-item label="角色">
          <el-select v-model="memberForm.role" style="width:100%">
            <el-option label="租户负责人" value="owner" />
            <el-option label="租户管理员" value="admin" />
            <el-option label="编辑" value="editor" />
            <el-option label="只读成员" value="viewer" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="memberDialog = false">取消</el-button>
        <el-button type="primary" @click="saveMember">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.page-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; color: #94a3b8; font-size: 13px; }
.head-actions { display: flex; gap: 8px; }
.card-head { display: flex; justify-content: space-between; align-items: center; }
</style>

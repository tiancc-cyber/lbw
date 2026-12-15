<script setup lang="ts">
import { computed, onActivated, onDeactivated, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { tenantUserApi } from '../api'

import { canManageAccounts, isSuperAdmin, tenantRole, roleLabels } from '../store/session'

const rows = ref<any[]>([])
const loading = ref(false)
const dialogOpen = ref(false)
const form = reactive({ account: '', password: '', display_name: '', role: 'viewer' })

const choices = computed(() => Object.entries(roleLabels).filter(([role]) =>
  isSuperAdmin.value || ['editor', 'viewer'].includes(role) || (tenantRole.value === 'owner' && role === 'admin')))
const resetTarget = ref<{id: number, account: string} | null>(null)
const password = ref('')
const saving = ref(false)

function closeReset() {
  resetTarget.value = null
  password.value = ''
}
onDeactivated(() => {
  closeReset()
  form.password = ''
  dialogOpen.value = false
})

async function resetPassword() {
  if (!resetTarget.value || saving.value) return
  if (Array.from(password.value.trim()).length < 8) return ElMessage.warning('密码至少 8 位')
  saving.value = true
  try {
    await tenantUserApi.resetPassword(resetTarget.value.id, password.value)
    ElMessage.success('密码已重置，请通知成员使用新密码登录')
    closeReset()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '密码重置失败')
  } finally {
    saving.value = false
  }
}

async function load() {
  loading.value = true
  try { rows.value = await tenantUserApi.list() as any[] }
  finally { loading.value = false }
}
onActivated(load)

async function create() {
  if (!form.account || !form.password) return ElMessage.warning('请填写账号和密码')
  try {
    await tenantUserApi.create({ ...form })
    ElMessage.success('成员已创建')
    dialogOpen.value = false
    form.account = ''; form.password = ''; form.display_name = ''
    load()
  } catch (e: any) { ElMessage.error(e.response?.data?.detail || '创建失败') }
}

async function changeRole(row: any, role: string) {
  try {
    await tenantUserApi.updateRole(row.id, role)
    ElMessage.success('角色已更新')
    load()
  } catch (e: any) { ElMessage.error(e.response?.data?.detail || '更新失败') }
}

async function remove(row: any) {
  const ok = await ElMessageBox.confirm('确认从本租户移除「' + row.account + '」？', '移除成员', {
    type: 'warning', confirmButtonText: '移除', cancelButtonText: '取消',
  }).then(() => true, () => false)
  if (!ok) return
  try {
    await tenantUserApi.remove(row.id)
    ElMessage.success('已移除')
    load()
  } catch (e: any) { ElMessage.error(e.response?.data?.detail || '移除失败') }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div><h2>成员管理</h2><p>查看本租户成员及角色，在自己的账号行可修改密码。</p></div>
      <el-button v-if="canManageAccounts" type="primary" @click="dialogOpen = true"><el-icon><Plus /></el-icon>新建成员</el-button>
    </div>
    <el-card shadow="never" v-loading="loading">
      <el-table :data="rows" row-key="id" empty-text="暂无成员">
        <el-table-column prop="account" label="账号" min-width="150" show-overflow-tooltip />
        <el-table-column prop="display_name" label="姓名" min-width="150" show-overflow-tooltip />
        <el-table-column label="租户角色" min-width="165">
          <template #default="{ row }">
            <el-select v-if="row.can_manage" style="max-width:170px" :model-value="row.role" @change="(v: string) => changeRole(row, v)">
              <el-option v-for="[key, label] in choices" :key="key" :label="label" :value="key" />
            </el-select>
            <span v-else>{{ roleLabels[row.role] || row.role }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" min-width="90">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">{{ row.status === 1 ? '正常' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="194" fixed="right">
          <template #default="{ row }">
            <el-button v-if="row.is_self" link type="primary" @click="$router.push('/profile')">修改我的密码</el-button>
            <template v-else-if="row.can_manage">
              <el-button v-if="row.can_reset" link type="primary" @click="resetTarget = row">重置密码</el-button>
              <el-tooltip v-else content="共用账号请由本人或平台管理员改密">
                <span class="hint">本人改密</span>
              </el-tooltip>
              <el-button link type="danger" @click="remove(row)">移除</el-button>
            </template>
            <span v-else class="hint">—</span>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
    <el-dialog :model-value="!!resetTarget" title="重置成员密码" width="min(440px, 92vw)" @close="closeReset" destroy-on-close>
      <el-form label-position="top" @submit.prevent="resetPassword">
        <el-form-item label="成员账号">{{ resetTarget?.account }}</el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="password" placeholder="密码至少 8 位" type="password" autocomplete="new-password" show-password />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="closeReset">取消</el-button>
        <el-button type="primary" :loading="saving" @click="resetPassword">确认重置</el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="dialogOpen" title="新建成员" width="min(440px, 92vw)" @closed="form.password = ''">
      <el-form label-position="top">
        <el-form-item label="账号"><el-input v-model="form.account" /></el-form-item>
        <el-form-item label="初始密码"><el-input v-model="form.password" placeholder="密码至少 8 位" type="password" show-password /></el-form-item>
        <el-form-item label="姓名"><el-input v-model="form.display_name" /></el-form-item>
        <el-form-item label="角色">
          <el-select v-model="form.role" style="width:100%">
            <el-option v-for="[key, label] in choices" :key="key" :label="label" :value="key" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer><el-button @click="dialogOpen = false">取消</el-button><el-button type="primary" @click="create">确定</el-button></template>
    </el-dialog>
  </div>
</template>

<style scoped>
.hint { color: #64748b; margin-right: 12px; }
.page-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 16px; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; color: #94a3b8; font-size: 13px; }
</style>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { platformApi } from '../../api'

const rows = ref<any[]>([])
const tenants = ref<any[]>([])
const loading = ref(false)
const dialogOpen = ref(false)
const editing = ref<number | null>(null)

// 默认只看平台自有用户；客户自己的成员在「客户管理 → 详情」里维护
const scope = ref('platform')
const keyword = ref('')
const tenantFilter = ref<number | undefined>(undefined)

const form = reactive({
  account: '', password: '', display_name: '', platform_role: 'user',
  tenant_id: undefined as number | undefined, tenant_role: 'viewer',
})

async function load() {
  loading.value = true
  try {
    const [u, t] = await Promise.all([
      platformApi.users({ scope: scope.value, keyword: keyword.value, tenant_id: tenantFilter.value }),
      platformApi.tenants(),
    ])
    rows.value = u as any[]
    tenants.value = t as any[]
  } finally {
    loading.value = false
  }
}
onMounted(load)
watch([scope, keyword, tenantFilter], load)

function openCreate() {
  editing.value = null
  Object.assign(form, {
    account: '', password: '', display_name: '', platform_role: 'user',
    tenant_id: undefined, tenant_role: 'viewer',
  })
  dialogOpen.value = true
}
function openEdit(row: any) {
  editing.value = row.id
  Object.assign(form, {
    account: row.account, password: '', display_name: row.display_name || '',
    platform_role: row.platform_role, tenant_id: undefined, tenant_role: 'viewer',
  })
  dialogOpen.value = true
}

async function save() {
  if (!form.account.trim()) return ElMessage.warning('请输入账号')
  try {
    if (editing.value) {
      await platformApi.updateUser(editing.value, {
        display_name: form.display_name,
        platform_role: form.platform_role,
        ...(form.password ? { password: form.password } : {}),
      })
    } else {
      if (!form.password) return ElMessage.warning('请输入初始密码')
      await platformApi.createUser({ ...form })
    }
    ElMessage.success('保存成功')
    dialogOpen.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  }
}

async function toggleStatus(row: any) {
  try {
    await platformApi.updateUser(row.id, { status: row.status === 1 ? 2 : 1 })
    ElMessage.success('状态已更新')
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '操作失败')
  }
}

async function unbind(row: any, tenantId: number) {
  try {
    await platformApi.removeTenant(row.id, tenantId)
    ElMessage.success('已移除租户')
    await load()
  } catch {
    ElMessage.error('操作失败')
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div><h2>用户管理</h2><p>平台自有账号。客户自己的成员请到「客户管理 → 详情」中维护</p></div>
      <el-button type="primary" @click="openCreate"><el-icon><Plus /></el-icon>新建用户</el-button>
    </div>

    <el-card v-loading="loading">
      <div class="filters">
        <el-select v-model="scope" style="width:140px">
          <el-option label="平台自有用户" value="platform" />
          <el-option label="全部用户" value="all" />
        </el-select>
        <el-select v-model="tenantFilter" clearable placeholder="全部租户" style="width:160px" :disabled="scope !== 'all'">
          <el-option v-for="t in tenants" :key="t.id" :label="t.name" :value="t.id" />
        </el-select>
        <el-input v-model="keyword" placeholder="搜索账号 / 姓名" clearable style="width:200px" />
      </div>

      <el-table :data="rows" size="small">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column prop="account" label="账号" width="140" />
        <el-table-column prop="display_name" label="姓名" width="130" />
        <el-table-column label="平台角色" width="120">
          <template #default="{ row }">
            <el-tag :type="row.platform_role === 'super_admin' ? 'danger' : 'info'" size="small">
              {{ row.platform_role === 'super_admin' ? '平台管理员' : '普通用户' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column v-if="scope === 'all'" label="所属客户 / 角色" min-width="240">
          <template #default="{ row }">
            <div v-if="!row.tenants?.length" class="muted">平台账号（未归属客户）</div>
            <div v-for="t in row.tenants" :key="t.tenant_id" class="tenant-tag">
              <el-tag size="small">{{ t.tenant_name || `租户 ${t.tenant_id}` }}</el-tag>
              <span class="role-name">{{ t.role }}</span>
              <el-button link size="small" type="danger" @click="unbind(row, t.tenant_id)">移除</el-button>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">{{ row.status === 1 ? '正常' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="170" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button link type="primary" @click="toggleStatus(row)">{{ row.status === 1 ? '停用' : '启用' }}</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!rows.length" class="empty">没有符合条件的用户</div>
    </el-card>

    <el-dialog v-model="dialogOpen" :title="editing ? '编辑用户' : '新建用户'" width="480px">
      <el-form label-position="top">
        <el-form-item label="账号">
          <el-input v-model="form.account" :disabled="!!editing" placeholder="登录账号" />
        </el-form-item>
        <el-form-item :label="editing ? '重置密码（留空不改）' : '初始密码'">
          <el-input v-model="form.password" type="password" show-password />
        </el-form-item>
        <el-form-item label="姓名"><el-input v-model="form.display_name" /></el-form-item>
        <el-form-item label="平台角色">
          <el-select v-model="form.platform_role" style="width:100%">
            <el-option label="普通用户" value="user" />
            <el-option label="平台管理员" value="super_admin" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogOpen = false">取消</el-button>
        <el-button type="primary" @click="save">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.page-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; color: #94a3b8; font-size: 13px; }
.filters { display: flex; gap: 10px; margin-bottom: 14px; }
.muted { color: #94a3b8; font-size: 12px; }
.tenant-tag { display: flex; align-items: center; gap: 6px; }
.role-name { color: #64748b; font-size: 12px; }
.empty { text-align: center; color: #94a3b8; padding: 24px 0; font-size: 13px; }
</style>

<script setup lang="ts">
import { deployLabel } from '../../utils/site'
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useRouter } from 'vue-router'
import { authApi, platformApi } from '../../api'
import { enterTenantView } from '../../store/session'

const router = useRouter()
const rows = ref<any[]>([])
const loading = ref(false)
const keyword = ref('')

const dialogOpen = ref(false)
const editing = ref<number | null>(null)
const form = reactive({ name: '', status: 1 })

async function load() {
  loading.value = true
  try {
    rows.value = await platformApi.customers() as any[]
  } finally {
    loading.value = false
  }
}
onMounted(load)

const filtered = () => {
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return rows.value
  return rows.value.filter((r) =>
    (r.name || '').toLowerCase().includes(kw) || (r.domain || '').toLowerCase().includes(kw)
  )
}

function openCreate() {
  editing.value = null
  form.name = ''
  form.status = 1
  dialogOpen.value = true
}
function openEdit(row: any) {
  editing.value = row.tenant_id
  form.name = row.name
  form.status = row.status
  dialogOpen.value = true
}

async function save() {
  if (!form.name.trim()) return ElMessage.warning('请输入客户名称')
  try {
    if (editing.value) {
      await platformApi.updateTenant(editing.value, { name: form.name, status: form.status })
    } else {
      await platformApi.createTenant({ name: form.name })
    }
    ElMessage.success('保存成功')
    dialogOpen.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  }
}

async function toggleStatus(row: any) {
  const next = row.status === 1 ? 2 : 1
  try {
    await platformApi.updateTenant(row.tenant_id, { status: next })
    ElMessage.success(next === 1 ? '已启用' : '已停用')
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '操作失败')
  }
}

function viewDetail(row: any) {
  router.push(`/platform/customers/${row.tenant_id}`)
}

async function enterTenant(row: any) {
  try {
    const res: any = await authApi.switchTenant(row.tenant_id)
    enterTenantView(row.tenant_id, row.name, res)
    ElMessage.success(`已进入「${row.name}」的系统`)
    router.push('/dashboard')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '进入失败')
  }
}

function fmt(dt: string | null) {
  return dt ? dt.slice(0, 16).replace('T', ' ') : '-'
}
</script>

<template>
  <div>
    <div class="page-head">
      <div><h2>客户管理</h2><p>一个客户一行：查看数据与配置详情、进入客户的专属系统</p></div>
      <div class="head-actions">
        <el-input v-model="keyword" placeholder="搜索客户 / 域名" clearable style="width:200px" />
        <el-button @click="load"><el-icon><Refresh /></el-icon>刷新</el-button>
        <el-button type="primary" @click="openCreate"><el-icon><Plus /></el-icon>新建客户</el-button>
      </div>
    </div>

    <el-row :gutter="16" class="summary-row">
      <el-col :span="6"><el-card><div class="sum-label">客户总数</div><div class="sum-value">{{ rows.length }}</div></el-card></el-col>
      <el-col :span="6"><el-card><div class="sum-label">资讯总数</div><div class="sum-value">{{ rows.reduce((s, r) => s + r.article_count, 0) }}</div></el-card></el-col>
      <el-col :span="6"><el-card><div class="sum-label">已上线</div><div class="sum-value">{{ rows.reduce((s, r) => s + r.online_count, 0) }}</div></el-card></el-col>
      <el-col :span="6"><el-card><div class="sum-label">同步成功</div><div class="sum-value">{{ rows.reduce((s, r) => s + r.success_deploy_count, 0) }}</div></el-card></el-col>
    </el-row>

    <el-card v-loading="loading">
      <el-table :data="filtered()" size="small" border>
        <el-table-column prop="name" label="客户名称" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <el-button link type="primary" @click="viewDetail(row)">{{ row.name }}</el-button>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">{{ row.status === 1 ? '正常' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="domain" label="官网域名" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.domain || '未配置' }}</template>
        </el-table-column>
        <el-table-column label="官网发布" width="140">
          <template #default="{ row }">
            <el-tag :type="['mounted','ftp'].includes(row.deploy_state) ? 'success' : 'warning'" size="small" effect="plain">
              {{ deployLabel(row.deploy_state) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="user_count" label="成员" width="70" />
        <el-table-column prop="article_count" label="资讯" width="70" />
        <el-table-column prop="online_count" label="已上线" width="80" />
        <el-table-column label="最近更新" width="150">
          <template #default="{ row }">{{ fmt(row.last_article_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="230" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="viewDetail(row)">查看详情</el-button>
            <el-button link type="primary" @click="enterTenant(row)">进入系统</el-button>
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button link :type="row.status === 1 ? 'warning' : 'success'" @click="toggleStatus(row)">
              {{ row.status === 1 ? '停用' : '启用' }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!rows.length" class="empty">暂无客户，点击「新建客户」添加</div>
    </el-card>

    <el-dialog v-model="dialogOpen" :title="editing ? '编辑客户' : '新建客户'" width="440px">
      <el-form label-position="top">
        <el-form-item label="客户名称"><el-input v-model="form.name" placeholder="请输入客户名称" /></el-form-item>
        <el-form-item v-if="editing" label="状态">
          <el-select v-model="form.status" style="width:100%">
            <el-option label="正常" :value="1" />
            <el-option label="停用" :value="2" />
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
.head-actions { display: flex; align-items: center; gap: 8px; }
.summary-row { margin-bottom: 16px; }
.sum-label { color: #64748b; font-size: 12px; }
.sum-value { font-size: 24px; font-weight: 600; color: #0f172a; }
.empty { text-align: center; color: #94a3b8; padding: 30px 0; font-size: 13px; }
</style>

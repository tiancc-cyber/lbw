<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { platformApi } from '../../api'

const rows = ref<any[]>([])
const loading = ref(false)
const dialogOpen = ref(false)
const editing = ref<number | null>(null)
const form = reactive({ name: '' })

async function load() {
  loading.value = true
  try {
    rows.value = await platformApi.tenants() as any[]
  } finally {
    loading.value = false
  }
}
onMounted(load)

function openCreate() {
  editing.value = null
  form.name = ''
  dialogOpen.value = true
}
function openEdit(row: any) {
  editing.value = row.id
  form.name = row.name
  dialogOpen.value = true
}

async function save() {
  if (!form.name.trim()) return ElMessage.warning('请输入公司名称')
  try {
    if (editing.value) await platformApi.updateTenant(editing.value, { name: form.name })
    else await platformApi.createTenant({ name: form.name })
    ElMessage.success('保存成功')
    dialogOpen.value = false
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  }
}

async function toggleStatus(row: any) {
  const next = row.status === 1 ? 2 : 1
  try {
    await platformApi.updateTenant(row.id, { status: next })
    ElMessage.success(next === 1 ? '已启用' : '已停用')
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '操作失败')
  }
}

</script>

<template>
  <div>
    <div class="page-head">
      <div><h2>租户管理</h2><p>平台下所有公司（租户）及其使用情况</p></div>
      <el-button type="primary" @click="openCreate"><el-icon><Plus /></el-icon>新建租户</el-button>
    </div>
    <el-card v-loading="loading">
      <el-table :data="rows" size="small">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column prop="name" label="公司名称" min-width="180" />
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">{{ row.status === 1 ? '正常' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="user_count" label="成员数" width="90" />
        <el-table-column prop="article_count" label="资讯数" width="90" />
        <el-table-column prop="deploy_count" label="同步次数" width="100" />
        <el-table-column label="创建时间" width="160">
          <template #default="{ row }">{{ row.created_at?.slice(0, 16)?.replace('T', ' ') }}</template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button link type="primary" @click="toggleStatus(row)">{{ row.status === 1 ? '停用' : '启用' }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogOpen" :title="editing ? '编辑租户' : '新建租户'" width="440px">
      <el-form label-position="top">
        <el-form-item label="公司名称"><el-input v-model="form.name" placeholder="请输入公司名称" /></el-form-item>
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
</style>

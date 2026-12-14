<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { tenantUserApi } from '../api'

const rows = ref<any[]>([])
const loading = ref(false)
const dialogOpen = ref(false)
const form = reactive({ account: '', password: '', display_name: '', role: 'viewer' })

const roleLabels: Record<string, string> = {
  owner: '负责人', admin: '管理员', editor: '编辑', viewer: '只读',
}

async function load() {
  loading.value = true
  try { rows.value = await tenantUserApi.list() as any[] }
  finally { loading.value = false }
}
onMounted(load)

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
      <div><h2>成员管理</h2><p>管理本租户的用户，成员只能访问本租户数据</p></div>
      <el-button type="primary" @click="dialogOpen = true"><el-icon><Plus /></el-icon>新建成员</el-button>
    </div>
    <el-card v-loading="loading">
      <el-table :data="rows" size="small">
        <el-table-column prop="account" label="账号" width="160" />
        <el-table-column prop="display_name" label="姓名" width="140" />
        <el-table-column label="角色" width="130">
          <template #default="{ row }">
            <el-select :model-value="row.role" size="small" @change="(v: string) => changeRole(row, v)">
              <el-option v-for="(label, key) in roleLabels" :key="key" :label="label" :value="key" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">{{ row.status === 1 ? '正常' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }"><el-button link type="danger" @click="remove(row)">移除</el-button></template>
        </el-table-column>
      </el-table>
    </el-card>
    <el-dialog v-model="dialogOpen" title="新建成员" width="440px">
      <el-form label-position="top">
        <el-form-item label="账号"><el-input v-model="form.account" /></el-form-item>
        <el-form-item label="初始密码"><el-input v-model="form.password" type="password" show-password /></el-form-item>
        <el-form-item label="姓名"><el-input v-model="form.display_name" /></el-form-item>
        <el-form-item label="角色">
          <el-select v-model="form.role" style="width:100%">
            <el-option v-for="(label, key) in roleLabels" :key="key" :label="label" :value="key" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer><el-button @click="dialogOpen = false">取消</el-button><el-button type="primary" @click="create">确定</el-button></template>
    </el-dialog>
  </div>
</template>

<style scoped>
.page-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; color: #94a3b8; font-size: 13px; }
</style>

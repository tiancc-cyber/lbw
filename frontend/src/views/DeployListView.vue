<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { deployApi } from '../api'

const rows = ref<any[]>([])
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    rows.value = await deployApi.list() as any[]
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function retry(id: number) {
  try {
    await deployApi.retry(id)
    ElMessage.success('已重新加入同步队列')
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '重试失败')
  }
}

function typeOf(s: string) {
  return s === 'success' ? 'success' : s === 'failed' ? 'danger' : 'warning'
}
</script>

<template>
  <div>
    <div class="page-head">
      <div><h2>同步记录</h2><p>资讯发布到官网的执行记录</p></div>
      <el-button @click="load"><el-icon><Refresh /></el-icon>刷新</el-button>
    </div>
    <el-card v-loading="loading">
      <el-table :data="rows" size="small">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }"><el-tag :type="typeOf(row.status) as any" size="small">{{ row.status }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="file_count" label="文件数" width="90" />
        <el-table-column label="完成时间" width="160">
          <template #default="{ row }">{{ row.deployed_at?.slice(0, 16)?.replace('T', ' ') || '-' }}</template>
        </el-table-column>
        <el-table-column prop="error_msg" label="错误信息" min-width="200" show-overflow-tooltip />
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button v-if="row.status === 'failed'" link type="primary" @click="retry(row.id)">重试</el-button>
            <span v-else>-</span>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<style scoped>
.page-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; color: #94a3b8; font-size: 13px; }
</style>

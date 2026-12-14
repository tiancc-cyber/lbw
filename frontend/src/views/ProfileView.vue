<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import http from '../api'

const isSuperAdmin = localStorage.getItem('platformRole') === 'super_admin'
const info = reactive({
  account: localStorage.getItem('account') || '',
  display_name: localStorage.getItem('displayName') || '',
  platform_role: localStorage.getItem('platformRole') || 'user',
  tenant_id: localStorage.getItem('tenantId') || '',
})
const pwd = reactive({ old_password: '', new_password: '' })
const saving = ref(false)

async function changePassword() {
  if (!pwd.old_password || !pwd.new_password) return ElMessage.warning('请填写完整')
  saving.value = true
  try {
    await http.post('/auth/password', pwd)
    ElMessage.success('密码已修改，请重新登录')
    setTimeout(() => {
      localStorage.clear()
      window.location.href = '/login'
    }, 800)
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '修改失败')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div>
    <div class="page-head"><div><h2>个人中心</h2><p>账号信息与安全设置</p></div></div>
    <el-row :gutter="16">
      <el-col :span="12">
        <el-card>
          <template #header><span>账号信息</span></template>
          <el-descriptions :column="1" border>
            <el-descriptions-item label="登录账号">{{ info.account || '-' }}</el-descriptions-item>
            <el-descriptions-item label="姓名">{{ info.display_name || '-' }}</el-descriptions-item>
            <el-descriptions-item label="平台角色">
              <el-tag :type="isSuperAdmin ? 'danger' : 'info'" size="small">
                {{ isSuperAdmin ? '平台管理员' : '普通用户' }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="当前租户">{{ info.tenant_id || '-' }}</el-descriptions-item>
          </el-descriptions>
        </el-card>
      </el-col>
      <el-col :span="12">
        <el-card>
          <template #header><span>修改密码</span></template>
          <el-form label-position="top">
            <el-form-item label="当前密码"><el-input v-model="pwd.old_password" type="password" show-password /></el-form-item>
            <el-form-item label="新密码"><el-input v-model="pwd.new_password" placeholder="至少 12 个字符，最多 72 字节" type="password" show-password /></el-form-item>
            <el-button type="primary" :loading="saving" @click="changePassword">保存修改</el-button>
          </el-form>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<style scoped>
.page-head { margin-bottom: 16px; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; color: #94a3b8; font-size: 13px; }
</style>

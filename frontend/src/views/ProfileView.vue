<script setup lang="ts">
import { onDeactivated, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import http from '../api'

import { currentRoleLabel, isSuperAdmin, isPlatformView, session, tenantName } from '../store/session'

const pwd = reactive({ old_password: '', new_password: '' })
const saving = ref(false)
onDeactivated(() => { pwd.old_password = ''; pwd.new_password = '' })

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
    <el-row :gutter="16" style="row-gap:16px">
      <el-col :xs="24" :sm="12">
        <el-card>
          <template #header><span>账号信息</span></template>
          <el-descriptions :column="1" border>
            <el-descriptions-item label="登录账号">{{ session.account || '-' }}</el-descriptions-item>
            <el-descriptions-item label="姓名">{{ session.displayName || '-' }}</el-descriptions-item>
            <el-descriptions-item label="当前角色">
              <el-tag :type="isSuperAdmin ? 'danger' : 'info'" size="small">
                {{ currentRoleLabel }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="当前租户">{{ isPlatformView ? '平台视角' : tenantName || session.tenantId }}</el-descriptions-item>
          </el-descriptions>
        </el-card>
      </el-col>
      <el-col :xs="24" :sm="12">
        <el-card>
          <template #header><span>修改密码</span></template>
          <el-form label-position="top">
            <el-form-item label="当前密码"><el-input v-model="pwd.old_password" type="password" autocomplete="current-password" show-password /></el-form-item>
            <el-form-item label="新密码"><el-input v-model="pwd.new_password" placeholder="密码至少 8 位" type="password" autocomplete="new-password" show-password /></el-form-item>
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

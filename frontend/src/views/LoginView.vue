<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import http from '../api'
import { applyLoginResult } from '../store/session'

const router = useRouter()
const account = ref('')
const password = ref('')
const loading = ref(false)

async function login() {
  if (loading.value) return
  if (!account.value || !password.value) return ElMessage.warning('请输入账号和密码')
  loading.value = true
  try {
    const res: any = await http.post('/auth/login', {
      account: account.value,
      password: password.value,
    })
    applyLoginResult({ ...res, account: res.account || account.value })
    ElMessage.success('登录成功')
    router.push('/dashboard')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '登录失败')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-panel">
      <div class="brand-section">
        <div class="brand-mark">CO</div>
        <h1>内容运营平台</h1>
        <p>多租户内容管理与官网同步</p>
        <div class="feature-list">
          <div>✓ 品牌资讯一键发布</div>
          <div>✓ 官网内容自动同步</div>
          <div>✓ 多公司权限隔离</div>
        </div>
      </div>
      <div class="form-section">
        <h2>账号登录</h2>
        <p class="subtitle">请使用平台分配的账号登录</p>
        <el-form label-position="top" @submit.prevent="login">
          <el-form-item label="账号">
            <el-input v-model="account" autocomplete="username" size="large" placeholder="请输入账号" clearable />
          </el-form-item>
          <el-form-item label="密码">
            <el-input v-model="password" autocomplete="current-password" size="large" type="password" show-password placeholder="请输入密码" />
          </el-form-item>
          <el-button type="primary" size="large" style="width:100%" :loading="loading" native-type="submit">登 录</el-button>
        </el-form>
      </div>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, #eef2ff 0%, #f8fafc 50%, #eff6ff 100%);
}
.login-panel {
  width: 860px;
  max-width: 94vw;
  min-height: 480px;
  display: grid;
  grid-template-columns: 1fr 1fr;
  background: #fff;
  border-radius: 16px;
  overflow: hidden;
  box-shadow: 0 20px 60px rgba(15, 23, 42, 0.12);
}
.brand-section {
  background: linear-gradient(160deg, #111827, #1e3a8a);
  color: #fff;
  padding: 60px 44px;
  display: flex;
  flex-direction: column;
  justify-content: center;
}
.brand-mark {
  width: 46px;
  height: 46px;
  border-radius: 12px;
  background: #2563eb;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  font-weight: 700;
  margin-bottom: 24px;
}
.brand-section h1 { margin: 0 0 8px; font-size: 26px; }
.brand-section p { margin: 0; color: #94a3b8; font-size: 14px; }
.feature-list { margin-top: 36px; display: flex; flex-direction: column; gap: 12px; color: #cbd5e1; font-size: 13px; }
.form-section { padding: 60px 48px; display: flex; flex-direction: column; justify-content: center; }
.form-section h2 { margin: 0 0 6px; font-size: 22px; color: #0f172a; }
.subtitle { margin: 0 0 28px; color: #94a3b8; font-size: 13px; }
@media (max-width: 680px) {
  .login-panel { grid-template-columns: 1fr; min-height: 0; max-width: min(92vw, 420px); }
  .brand-section, .form-section { padding: 28px; }
  .feature-list { display: none; }
  .brand-mark { margin-bottom: 14px; }
}
</style>

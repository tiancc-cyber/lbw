<script setup lang="ts">
import { deployLabel } from '../utils/site'
import { canManageAccounts, isSuperAdmin } from '../store/session'
import { onActivated, ref } from 'vue'
import { ElMessage } from 'element-plus'
import http, { authApi, siteApi } from '../api'
import { applyPrimaryColor, setActiveBranding } from '../utils/theme'

const site = ref<any>({ site_name: '', domain: '', site_url: '', target_path: '', source_path: '', brand_json: {} })
const ftp = ref<any>({ host: '', port: 21, username: '', password: '', remote_path: '/', password_set: false })
const loading = ref(false)
const saving = ref(false)
const ready = ref(false)
const branding = ref<any>({ platform_name: '', logo_url: '', primary_color: '#2563eb' })

function toBrandText(brand: any) {
  branding.value = {
    platform_name: brand?.platform_name || '',
    logo_url: brand?.logo_url || '',
    primary_color: brand?.primary_color || '#2563eb',
  }
}

async function load() {
  loading.value = true
  ready.value = false
  try {
    const s: any = await siteApi.get()
    if (!s) return ElMessage.warning('当前租户尚未绑定官网')
    site.value = { ...s, site_url: s.site_url || s.domain || '' }
    toBrandText(s.brand_json)
    ready.value = true
    if (s.deploy_driver === 'ftp' && canManageAccounts.value) {
      const f: any = await siteApi.getFtp()
      if (f) ftp.value = { ...f, password: '' }
    }
  } catch (e: any) { ElMessage.error(e.response?.data?.detail || '读取配置失败') }
  finally { loading.value = false }
}

async function saveSite() {
  if (!site.value.site_name?.trim()) return ElMessage.warning('请填写品牌名称')
  saving.value = true
  try {
    const data: any = { site_name: site.value.site_name, site_url: site.value.site_url,
      brand_json: { ...site.value.brand_json, ...branding.value } }
    if (isSuperAdmin.value) data.source_path = site.value.source_path
    site.value = await http.put('/site', data)
    // 配置保存后立即应用新主题色，并通知布局刷新品牌名称
    applyPrimaryColor(branding.value.primary_color)
    try {
      const me: any = await authApi.me()
      if (me?.tenant_branding) setActiveBranding(me.tenant_branding)
    } catch { /* 忽略 */ }
    window.dispatchEvent(new CustomEvent('branding-changed'))
    ElMessage.success('配置已保存')
  } catch (e: any) { ElMessage.error(e.response?.data?.detail || '保存失败') }
  finally { saving.value = false }
}

async function saveFtp() {
  if (!ftp.value.host?.trim()) return ElMessage.warning('请填写服务器地址')
  if (!ftp.value.username?.trim()) return ElMessage.warning('请填写用户名')
  if (!ftp.value.password_set && !ftp.value.password) return ElMessage.warning('首次配置必须填写密码')
  try {
    await siteApi.saveFtp({
      host: ftp.value.host.trim(), port: ftp.value.port, username: ftp.value.username.trim(),
      password: ftp.value.password || undefined, remote_path: ftp.value.remote_path
    })
    ElMessage.success(`FTP 凭据已保存（用户：${ftp.value.username.trim()}；密码不会回显，留空即保留原密码）`)
    ftp.value.password = ''
    await load()
  } catch (e: any) { ElMessage.error(e.response?.data?.detail || '保存失败') }
}

onActivated(load)
</script>

<template>
  <div v-loading="loading">
    <div class="heading">
      <h2>官网配置</h2>
      <el-button :disabled="saving" @click="load">刷新</el-button>
      <el-button v-if="canManageAccounts" type="primary" :loading="saving" :disabled="!ready" @click="saveSite">保存配置</el-button>
    </div>
    <div v-if="ready" class="panels">
      <el-card shadow="never">
        <template #header>官网信息</template>
        <el-form label-position="top" :disabled="!canManageAccounts">
          <el-form-item label="品牌名称"><el-input v-model="site.site_name" maxlength="128" /></el-form-item>
          <el-form-item label="官网地址"><el-input v-model="site.site_url" maxlength="255" placeholder="https://example.com" /></el-form-item>
        </el-form>
      </el-card>
      <el-card shadow="never">
        <template #header>发布状态
          <el-tag class="badge" :type="['mounted', 'ftp'].includes(site.deploy_state) ? 'success' : 'warning'">{{ deployLabel(site.deploy_state) }}</el-tag>
        </template>
        <dl>
          <dt>发布方式</dt><dd>{{ site.deploy_driver === 'ftp' ? '远程 FTPS' : '本机目录' }}</dd>
          <dt>官网文件</dt><dd>{{ site.source_ready ? '已就绪' : '待接入' }}</dd>
          <template v-if="isSuperAdmin">
            <dt>官网工作目录</dt><dd>{{ site.source_path || '未分配' }}</dd>
            <template v-if="site.destination"><dt>输出目录</dt><dd>{{ site.destination }}</dd></template>
          </template>
        </dl>
        <el-alert v-if="site.deploy_state === 'preview'" title="发布和下架仅同步到工作目录和预览区，公网官网不会更新。" type="warning" :closable="false" />
        <el-collapse v-if="isSuperAdmin" class="advanced">
          <el-collapse-item title="调整工作目录" name="directory"><el-input v-model="site.source_path" aria-label="官网文件根目录"/></el-collapse-item>
        </el-collapse>
      </el-card>
      <el-card shadow="never">
        <template #header>后台外观</template>
        <el-form label-position="top" :disabled="!canManageAccounts">
          <el-form-item label="平台名称"><el-input v-model="branding.platform_name" :placeholder="site.site_name" /></el-form-item>
          <el-form-item label="Logo 地址"><el-input v-model="branding.logo_url" placeholder="https://" /></el-form-item>
          <el-form-item label="主题色"><el-color-picker v-model="branding.primary_color" /></el-form-item>
        </el-form>
      </el-card>
      <el-card v-if="site.deploy_driver === 'ftp' && canManageAccounts" shadow="never">
        <template #header>FTPS 凭据</template>
        <el-form label-position="top" autocomplete="off">
          <el-form-item label="服务器地址"><el-input v-model="ftp.host" /></el-form-item>
          <el-form-item label="端口"><el-input-number v-model="ftp.port" :min="1" :max="65535" /></el-form-item>
          <el-form-item label="用户名"><el-input v-model="ftp.username" autocomplete="off" /></el-form-item>
          <el-form-item label="密码"><el-input v-model="ftp.password" type="password" autocomplete="new-password" :placeholder="ftp.password_set ? '留空保留原密码' : ''" /></el-form-item>
          <el-form-item label="远程目录"><el-input v-model="ftp.remote_path" /></el-form-item>
          <el-button type="primary" @click="saveFtp">保存凭据</el-button>
        </el-form>
      </el-card>
    </div>
  </div>
</template>

<style scoped>
.heading { display:flex; align-items:center; margin-bottom:18px }
h2 { margin:0 auto 0 0; font-size:20px }
.panels { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:16px }
.el-card { border-radius:10px }
:deep(.el-card__header) { font-weight:600; font-size:15px }
.badge { float:right }
dl { display:grid; grid-template-columns:96px 1fr; gap:14px; margin:0 0 18px; font-size:14px; line-height:1.5 }
dt { color:var(--el-text-color-secondary) }
dd { margin:0; overflow-wrap:anywhere }
.advanced { margin-top:14px; border-bottom:none }
@media(max-width:1000px){ .panels { grid-template-columns:minmax(0,1fr) } }
</style>

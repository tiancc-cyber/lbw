<script setup lang="ts">
import { isSuperAdmin } from '../store/session'
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import http, { authApi, siteApi } from '../api'
import { applyPrimaryColor, setActiveBranding } from '../utils/theme'

const site = ref<any>({ site_name: '', domain: '', site_url: '', target_path: '', source_path: '', brand_json: {} })
const ftp = ref<any>({ host: '', port: 21, username: '', password: '', remote_path: '/', password_set: false })
const brandText = ref('')
const branding = ref<any>({ platform_name: '', logo_url: '', primary_color: '#2563eb' })

function toBrandText(brand: any) {
  brandText.value = JSON.stringify(brand || {}, null, 2)
  branding.value = {
    platform_name: brand?.platform_name || brand?.brand_name || '',
    logo_url: brand?.logo_url || '',
    primary_color: brand?.primary_color || '#2563eb',
  }
}

async function load() {
  const s: any = await http.get('/site')
  if (s) { site.value = s; toBrandText(s.brand_json) }
  const f: any = await siteApi.getFtp()
  if (f) ftp.value = { ...f, password: '' }
}

async function saveSite() {
  try {
    site.value.brand_json = {
      ...JSON.parse(brandText.value || '{}'),
      platform_name: branding.value.platform_name,
      logo_url: branding.value.logo_url,
      primary_color: branding.value.primary_color,
    }
  } catch { ElMessage.error('品牌配置不是合法 JSON'); return }
  try {
    await http.put('/site', {
      site_name: site.value.site_name, domain: site.value.domain,
      site_url: site.value.site_url, target_path: site.value.target_path,
      source_path: site.value.source_path, brand_json: site.value.brand_json
    })
    // 配置保存后立即应用新主题色，并通知布局刷新品牌名称
    applyPrimaryColor(branding.value.primary_color)
    try {
      const me: any = await authApi.me()
      if (me?.tenant_branding) setActiveBranding(me.tenant_branding)
    } catch { /* 忽略 */ }
    window.dispatchEvent(new CustomEvent('branding-changed'))
    ElMessage.success('官网配置已保存，主题色已更新')
  } catch (e: any) { ElMessage.error(e.response?.data?.detail || '保存失败') }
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

onMounted(load)
</script>

<template>
  <div>
    <h2>官网配置</h2>
    <el-card style="margin-bottom:20px">
      <template #header>平台外观（本租户专属，仅影响自己看到的后台）</template>
      <el-form label-position="top" inline>
        <el-form-item label="平台名称">
          <el-input v-model="branding.platform_name" placeholder="例如：陇八味内容中心" style="width:260px" />
        </el-form-item>
        <el-form-item label="Logo 图片地址">
          <el-input v-model="branding.logo_url" placeholder="https://... 留空用默认图标" style="width:300px" />
        </el-form-item>
        <el-form-item label="主题色">
          <el-color-picker v-model="branding.primary_color" />
        </el-form-item>
        <el-form-item label=" ">
          <el-button type="primary" @click="saveSite">保存外观</el-button>
        </el-form-item>
      </el-form>
    </el-card>
    <el-row :gutter="20">
      <el-col :span="12">
        <el-card>
          <template #header>品牌与部署信息</template>
          <el-form label-position="top">
            <el-form-item label="品牌名"><el-input v-model="site.site_name" /></el-form-item>
            <el-form-item label="官网域名"><el-input v-model="site.domain" placeholder="https://example.com" /></el-form-item>
            <el-form-item label="官网访问地址（发布后详情页链接）"><el-input v-model="site.site_url" placeholder="https://example.com" /></el-form-item>
            <el-form-item v-if="isSuperAdmin" label="官网文件根目录（导入资讯/文件管理读取）">
              <el-input v-model="site.source_path" placeholder="服务器绝对路径，或相对 backend 目录的路径" />
              <div class="field-hint">本机示例：../../陇八味官网-新版/陇八味官网-新版；每个平台填自己的目录，避免串台。</div>
            </el-form-item>
            <el-form-item v-else label="官网目录">
              {{ site.source_path ? '已配置' : '未配置，请联系平台管理员分配独立的官网目录。' }}
            </el-form-item>
            <el-form-item v-if="isSuperAdmin" label="部署目标路径"><el-input v-model="site.target_path" placeholder="site" /></el-form-item>
            <el-form-item label="品牌配置 JSON（品牌名/域名/电话等）">
              <el-input v-model="brandText" type="textarea" :rows="12" />
            </el-form-item>
            <el-button type="primary" @click="saveSite">保存官网配置</el-button>
          </el-form>
        </el-card>
      </el-col>
      <el-col :span="12">
        <el-card>
          <template #header>
            FTP 凭据 <el-tag v-if="ftp.password_set" type="success" size="small" style="margin-left:8px">已配置</el-tag>
          </template>
          <el-alert v-if="ftp.password_set" type="info" :closable="false" show-icon
                    title="密码只写不回显。留空表示保留原密码。" style="margin-bottom:16px" />
          <el-alert v-else type="warning" :closable="false" show-icon
                    title="尚未配置 FTP 凭据：填写服务器地址、用户名、密码后点击「保存 FTP 凭据」。" style="margin-bottom:16px" />
          <el-form label-position="top">
            <el-form-item label="服务器地址"><el-input v-model="ftp.host" placeholder="例如：ftp.example.com" /></el-form-item>
            <el-form-item label="端口">
              <el-input-number v-model="ftp.port" :min="1" :max="65535" />
              <span class="field-hint" style="margin-left:12px">生产环境使用显式 FTPS，默认端口 21，请按服务器配置填写</span>
            </el-form-item>
            <el-form-item label="用户名"><el-input v-model="ftp.username" /></el-form-item>
            <el-form-item label="密码">
              <el-input v-model="ftp.password" type="password" show-password
                        :placeholder="ftp.password_set ? '留空保留原密码（修改密码时填写新密码即可）' : '请输入密码'" />
            </el-form-item>
            <el-form-item label="目标目录"><el-input v-model="ftp.remote_path" /></el-form-item>
            <el-button type="primary" @click="saveFtp">保存 FTP 凭据</el-button>
          </el-form>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<style scoped>
.field-hint { color: #94a3b8; font-size: 12px; line-height: 1.5; margin-top: 4px; }
</style>

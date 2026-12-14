<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { platformApi } from '../../api'
import { applyPrimaryColor, setActiveBranding } from '../../utils/theme'

const loading = ref(false)
const saving = ref(false)
const form = reactive({ platform_name: '内容运营平台', logo_url: '', primary_color: '#2563eb' })

async function load() {
  loading.value = true
  try {
    const data: any = await platformApi.getPlatformBranding()
    Object.assign(form, data)
    applyPrimaryColor(form.primary_color)
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '加载平台设置失败')
  } finally {
    loading.value = false
  }
}

async function save() {
  if (!form.platform_name.trim()) return ElMessage.warning('请输入平台名称')
  saving.value = true
  try {
    const data: any = await platformApi.savePlatformBranding({ ...form })
    Object.assign(form, data)
    // 平台设置改动立即影响平台视角的左上角品牌与主题色
    setActiveBranding({ platform_name: data.platform_name, logo_url: data.logo_url, primary_color: data.primary_color })
    window.dispatchEvent(new CustomEvent('branding-changed'))
    ElMessage.success('平台设置已保存')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div><h2>平台设置</h2><p>平台级品牌，仅在平台视角展示，不影响各客户专属系统</p></div>
    </div>
    <el-card style="max-width:720px">
      <el-form label-position="top">
        <el-form-item label="平台名称">
          <el-input v-model="form.platform_name" placeholder="左上角展示的平台名称" />
        </el-form-item>
        <el-form-item label="Logo 图片地址">
          <el-input v-model="form.logo_url" placeholder="留空则用名称首字作为图标" />
        </el-form-item>
        <el-form-item label="主题色">
          <div class="color-row">
            <el-color-picker v-model="form.primary_color" />
            <span class="color-hint">{{ form.primary_color }}</span>
            <el-button size="small" @click="applyPrimaryColor(form.primary_color)">预览</el-button>
          </div>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="saving" @click="save">保存平台设置</el-button>
        </el-form-item>
      </el-form>
    </el-card>
  </div>
</template>

<style scoped>
.page-head { margin-bottom: 16px; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; color: #94a3b8; font-size: 13px; }
.color-row { display: flex; align-items: center; gap: 10px; }
.color-hint { font-family: monospace; color: #64748b; font-size: 13px; }
</style>

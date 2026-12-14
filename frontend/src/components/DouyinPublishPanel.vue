<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { socialApi } from '../api'

const props = defineProps<{ scopedTenant?: number | undefined }>()

const MAX_IMAGES = 35
const TITLE_LIMIT = 20

const accounts = ref<any[]>([])
const loading = ref(false)
const publishForm = ref<any>({ account_id: null, title: '', note: '', tags: '' })
const images = ref<{ key: string; url: string; name: string }[]>([])
const publishing = ref(false)

const historyOpen = ref(false)
const logs = ref<any[]>([])
const logsLoading = ref(false)

async function load() {
  loading.value = true
  try {
    accounts.value = (await socialApi.accounts({ all: false, tenant_id: props.scopedTenant }) as any[])
      .filter((a) => a.status === 1)
    if (!publishForm.value.account_id && accounts.value.length) {
      publishForm.value.account_id = accounts.value[0].id
    }
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '抖音账号加载失败')
    accounts.value = []
  } finally { loading.value = false }
}

async function loadLogs() {
  logsLoading.value = true
  try {
    logs.value = await socialApi.publishLogs({ all: false, tenant_id: props.scopedTenant }) as any[]
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '发布历史加载失败')
    logs.value = []
  } finally { logsLoading.value = false }
}

onMounted(load)
watch(() => props.scopedTenant, () => { publishForm.value.account_id = null; load() })

async function uploadImageRequest(options: any) {
  if (images.value.length >= MAX_IMAGES) {
    options.onError(new Error('超过 35 张'))
    return ElMessage.warning(`抖音图文最多 ${MAX_IMAGES} 张图片`)
  }
  try {
    const res: any = await socialApi.uploadImage(options.file)
    images.value.push({ key: res.key, url: res.url, name: options.file.name })
    options.onSuccess(res)
  } catch (e: any) {
    options.onError(e)
    ElMessage.error(e.response?.data?.detail || '图片上传失败')
  }
}

function removeImage(index: number) { images.value.splice(index, 1) }

async function doPublish() {
  if (!publishForm.value.account_id) return ElMessage.warning('请选择抖音账号')
  const title = (publishForm.value.title || '').trim()
  if (!title) return ElMessage.warning('请填写标题')
  if (title.length > TITLE_LIMIT) return ElMessage.warning(`抖音图文标题最多 ${TITLE_LIMIT} 字`)
  if (!images.value.length) return ElMessage.warning('请至少上传一张图片')
  const tags = (publishForm.value.tags || '')
    .split(/[,，\s]+/).map((t: string) => t.replace(/^#/, '').trim()).filter(Boolean).slice(0, 5)
  publishing.value = true
  try {
    const res: any = await socialApi.publish({
      account_id: publishForm.value.account_id,
      title,
      note: publishForm.value.note || '',
      image_keys: images.value.map((item) => item.key),
      tags,
    }, props.scopedTenant)
    if (res.success) {
      ElMessage.success('已提交发布')
      publishForm.value.title = ''
      publishForm.value.note = ''
      publishForm.value.tags = ''
      images.value = []
    } else {
      ElMessage.warning(res.error || '发布失败，请在发布历史中查看原因')
    }
    if (historyOpen.value) await loadLogs()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '发布失败')
  } finally { publishing.value = false }
}

function openHistory() { historyOpen.value = true; loadLogs() }
function formatTime(v: string) { return v ? v.replace('T', ' ').slice(0, 16) : '-' }
</script>

<template>
  <div>
    <el-alert type="info" :closable="false" show-icon style="margin-bottom:14px"
      title="从已选择的资讯中选择图片、填写标题正文，一键发布为抖音图文；登录态在「抖音配置」中扫码获取（最多 35 张图、标题 20 字）" />

    <el-card>
      <div class="panel-head">
        <div class="panel-title">发布抖音图文</div>
        <div class="panel-actions">
          <el-button @click="openHistory"><el-icon><Clock /></el-icon>发布历史</el-button>
          <el-button @click="load"><el-icon><Refresh /></el-icon>刷新账号</el-button>
        </div>
      </div>
      <el-form label-width="90px" style="max-width:760px">
        <el-form-item label="抖音账号" required>
          <el-select v-model="publishForm.account_id" style="width:280px" placeholder="选择抖音账号" :loading="loading">
            <el-option v-for="a in accounts" :key="a.id" :label="a.name" :value="a.id" />
          </el-select>
          <span class="hint" style="margin-left:10px">账号需在「抖音配置」中扫码登录</span>
        </el-form-item>
        <el-form-item label="标题" required>
          <el-input v-model="publishForm.title" :maxlength="TITLE_LIMIT" show-word-limit placeholder="最多 20 字" />
        </el-form-item>
        <el-form-item label="正文">
          <el-input v-model="publishForm.note" type="textarea" :rows="4" maxlength="2000" show-word-limit />
        </el-form-item>
        <el-form-item label="话题">
          <el-input v-model="publishForm.tags" placeholder="多个话题用逗号分隔，最多 5 个" />
        </el-form-item>
        <el-form-item label="图片" required>
          <el-upload :http-request="uploadImageRequest" :show-file-list="false" multiple accept=".jpg,.jpeg,.png,.webp,.bmp">
            <el-button size="small">选择图片</el-button>
          </el-upload>
          <div class="hint" style="margin-top:6px">已选 {{ images.length }} / {{ MAX_IMAGES }} 张，单张不超过 10MB</div>
          <div class="image-grid">
            <div v-for="(item, index) in images" :key="item.key" class="image-item">
              <el-image :src="item.url" fit="cover" :preview-src-list="images.map((i) => i.url)" />
              <el-button class="remove" link type="danger" @click="removeImage(index)">移除</el-button>
            </div>
          </div>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="publishing" @click="doPublish"><el-icon><Promotion /></el-icon>发布到抖音</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-dialog v-model="historyOpen" title="抖音图文发布历史" width="900px">
      <el-table :data="logs" v-loading="logsLoading" border max-height="520">
        <el-table-column label="时间" width="160">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column prop="account_name" label="账号" width="140" />
        <el-table-column prop="title" label="标题" min-width="160" show-overflow-tooltip />
        <el-table-column label="图片" width="70">
          <template #default="{ row }">{{ row.image_count }} 张</template>
        </el-table-column>
        <el-table-column label="结果" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.success ? 'success' : 'danger'">{{ row.success ? '成功' : '失败' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="error" label="错误原因" min-width="220" show-overflow-tooltip />
      </el-table>
    </el-dialog>
  </div>
</template>

<style scoped>
.panel-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.panel-title { font-size: 16px; font-weight: 600; }
.panel-actions { display: flex; gap: 8px; }
.hint { color: #64748b; font-size: 13px; }
.image-grid { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
.image-item { position: relative; width: 88px; }
.image-item .el-image { width: 88px; height: 88px; border: 1px solid #e2e8f0; border-radius: 6px; }
.image-item .remove { position: absolute; right: 0; bottom: 0; background: rgba(255,255,255,.85); padding: 2px 4px; }
</style>

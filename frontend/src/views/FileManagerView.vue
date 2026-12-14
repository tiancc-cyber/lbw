<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { fileApi, platformApi } from '../api'
import { isPlatformView } from '../store/session'

const route = useRoute()
const path = ref('')
const items = ref<any[]>([])
const driver = ref('local')
const rootLabel = ref('站点根目录')
const tenantName = ref('')
const tenants = ref<any[]>([])
const scopeTenantId = ref<number | null>(route.query.tenantId ? Number(route.query.tenantId) : null)
const loading = ref(false)
const editorOpen = ref(false)
const editPath = ref('')
const content = ref('')
const saving = ref(false)

const previewOpen = ref(false)
const previewPath = ref('')
const previewName = ref('')
const previewUrl = ref('')
const IMAGE_EXT = ['png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp', 'ico', 'svg']
const isImage = (name: string) => IMAGE_EXT.includes((name.split('.').pop() || '').toLowerCase())
const scopedTenant = () => isPlatformView.value ? (scopeTenantId.value ?? undefined) : undefined

async function loadTenants() {
  if (!isPlatformView.value) return
  tenants.value = await platformApi.tenants() as any[]
  if (!scopeTenantId.value && tenants.value.length) scopeTenantId.value = tenants.value[0].id
}

async function load() {
  loading.value = true
  try {
    const res: any = await fileApi.list(path.value, scopedTenant())
    items.value = res.items || []
    driver.value = res.driver || 'local'
    rootLabel.value = res.root_label || '站点根目录'
    tenantName.value = res.tenant_name || ''
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '加载失败')
    items.value = []
  } finally {
    loading.value = false
  }
}

/** 从资讯列表点「源文件」跳过来时，自动进入所在目录并打开文件。 */
async function applyQuery() {
  const requested = String(route.query.path || '')
  const openFile = String(route.query.open || '')
  const target = openFile || requested
  if (!target) return
  const parts = target.split('/').filter(Boolean)
  path.value = parts.slice(0, -1).join('/')
  await load()
  if (openFile) {
    const name = parts[parts.length - 1]
    const item = items.value.find((i) => i.name === name)
    if (item) await openItem(item)
  }
}

onMounted(async () => {
  await loadTenants()
  await load()
  await applyQuery()
})
watch(scopeTenantId, async () => { path.value = ''; await load() })
watch(() => route.query.open, async () => { await applyQuery() })

function enter(item: any) {
  if (item.type === 'dir') {
    path.value = item.path
    load()
  } else {
    openItem(item)
  }
}

function goUp() {
  const parts = path.value.split('/').filter(Boolean)
  parts.pop()
  path.value = parts.join('/')
  load()
}

// 面包屑：跳到站点根或某一级目录
function goTo(index: number) {
  const parts = path.value.split('/').filter(Boolean)
  path.value = parts.slice(0, index).join('/')
  load()
}

const pathSegments = () => path.value.split('/').filter(Boolean)

async function openPreview(item: any) {
  try {
    const blob: any = await fileApi.preview(item.path, scopedTenant())
    if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
    previewUrl.value = URL.createObjectURL(blob)
    previewPath.value = item.path
    previewName.value = item.name
    previewOpen.value = true
  } catch {
    ElMessage.error('图片预览失败')
  }
}

async function openItem(item: any) {
  if (isImage(item.name)) {
    await openPreview(item)
    return
  }
  try {
    const res: any = await fileApi.read(item.path, scopedTenant())
    editPath.value = item.path
    content.value = res.content
    editorOpen.value = true
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '无法查看该文件（仅支持文本类）')
  }
}

async function save() {
  saving.value = true
  try {
    await fileApi.write(editPath.value, content.value, scopedTenant())
    ElMessage.success('文件已保存到' + (driver.value === 'ftp' ? '服务器' : '官网源文件'))
    editorOpen.value = false
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div><h2>官网文件管理</h2><p>浏览所选平台的官网源文件与图片，路径从站点根目录开始</p></div>
      <div class="head-actions">
        <el-select v-if="isPlatformView" v-model="scopeTenantId" size="small" style="width:150px" placeholder="选择平台">
          <el-option v-for="t in tenants" :key="t.id" :label="t.name" :value="t.id" />
        </el-select>
        <el-tag size="small" :type="driver === 'ftp' ? 'success' : 'warning'" effect="plain">
          {{ driver === 'ftp' ? '已连接服务器' : '本机官网目录' }}
        </el-tag>
        <el-button size="small" @click="load"><el-icon><Refresh /></el-icon>刷新</el-button>
      </div>
    </div>

    <el-card v-loading="loading">
      <div class="path-bar">
        <el-button size="small" :disabled="!path" @click="goUp"><el-icon><Top /></el-icon>上一级</el-button>
        <el-breadcrumb separator="/" class="path-crumb">
          <el-breadcrumb-item>
            <a @click.prevent="goTo(0)">{{ tenantName ? `${tenantName} · ` : '' }}{{ rootLabel }}</a>
          </el-breadcrumb-item>
          <el-breadcrumb-item v-for="(seg, i) in pathSegments()" :key="i">
            <a v-if="i < pathSegments().length - 1" @click.prevent="goTo(i + 1)">{{ seg }}</a>
            <span v-else>{{ seg }}</span>
          </el-breadcrumb-item>
        </el-breadcrumb>
      </div>
      <el-table :data="items" size="small">
        <el-table-column label="文件名" min-width="260">
          <template #default="{ row }">
            <div class="file-name" @click="enter(row)">
              <el-icon><component :is="row.type === 'dir' ? 'Folder' : (isImage(row.name) ? 'Picture' : 'Document')" /></el-icon>
              <span>{{ row.name }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="90">
          <template #default="{ row }">{{ row.type === 'dir' ? '目录' : '文件' }}</template>
        </el-table-column>
        <el-table-column label="大小" width="110">
          <template #default="{ row }">{{ row.type === 'file' ? `${(row.size / 1024).toFixed(1)} KB` : '-' }}</template>
        </el-table-column>
        <el-table-column label="修改时间" width="180">
          <template #default="{ row }">{{ row.modified?.slice(0, 16)?.replace('T', ' ') || '-' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="120">
          <template #default="{ row }">
            <el-button v-if="row.type === 'file'" link type="primary" @click="openItem(row)">
              {{ isImage(row.name) ? '预览' : '查看' }}
            </el-button>
            <el-button v-else link type="primary" @click="enter(row)">打开</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!items.length" class="empty">当前目录为空</div>
    </el-card>

    <el-dialog v-model="editorOpen" :title="`查看文件：${editPath}`" width="80%" top="5vh">
      <el-alert type="warning" :closable="false" show-icon style="margin-bottom:12px"
                title="此处保存会直接修改所选平台的官网源文件；资讯发布写入的是预览包，不会覆盖这里的其他文件。" />
      <el-input v-model="content" type="textarea" :rows="22" spellcheck="false" class="code-editor" />
      <template #footer>
        <el-button @click="editorOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存文件</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="previewOpen" :title="`图片预览：${previewName}`" width="72%" top="5vh">
      <div class="preview-wrap">
        <img v-if="previewUrl" :src="previewUrl" :alt="previewName" />
      </div>
      <template #footer>
        <span class="preview-path">{{ previewPath }}</span>
        <el-button @click="previewOpen = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.page-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; gap: 16px; }
.head-actions { display: flex; align-items: center; gap: 8px; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; color: #94a3b8; font-size: 13px; }
.path-bar { display: flex; align-items: center; gap: 16px; margin-bottom: 12px; }
.path-crumb { font-size: 13px; }
.path-crumb a { cursor: pointer; color: #2563eb; }
.path-crumb a:hover { text-decoration: underline; }
.file-name { display: flex; align-items: center; gap: 8px; cursor: pointer; color: #2563eb; }
.file-name:hover { text-decoration: underline; }
.empty { text-align: center; color: #94a3b8; padding: 30px 0; font-size: 13px; }
.code-editor :deep(textarea) { font-family: 'Courier New', Consolas, monospace; font-size: 12px; line-height: 1.5; }
.preview-wrap { display: flex; justify-content: center; align-items: center; min-height: 200px; background: #f8fafc; border-radius: 6px; padding: 12px; }
.preview-wrap img { max-width: 100%; max-height: 68vh; object-fit: contain; }
.preview-path { font-family: monospace; font-size: 12px; color: #94a3b8; margin-right: 16px; }
</style>

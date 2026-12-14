<script setup lang="ts">
import { onActivated, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { articleApi, platformApi, siteApi } from '../api'
import { isPlatformView, isSuperAdmin, canManageAccounts, canWriteContent } from '../store/session'

const router = useRouter()
const rows = ref<any[]>([])
const loading = ref(false)
const statusText: Record<number, string> = { 1: '草稿', 2: '待同步', 3: '已上线', 4: '已下架' }
const statusTagType: Record<number, string> = { 1: 'info', 2: 'warning', 3: 'success', 4: 'danger' }
const tenants = ref<any[]>([])
// 平台视角下新建/导入必须明确落到哪个平台，避免又默认写进某一个客户
const scopeTenantId = ref<number | null>(null)
const statusFilter = ref<number | undefined>(undefined)

const importOpen = ref(false)
const importTenantId = ref<number | null>(null)
const importForce = ref(false)

const AUTO_KEY = 'siteArticlesAutoImported'
const autoDone = ref<string[]>((() => {
  try { return JSON.parse(localStorage.getItem(AUTO_KEY) || '[]') } catch { return [] }
})())

async function loadTenants() {
  if (!isPlatformView.value) return
  tenants.value = await platformApi.tenants() as any[]
  if (!scopeTenantId.value && tenants.value.length) scopeTenantId.value = tenants.value[0].id
}

async function load() {
  loading.value = true
  try {
    const status = statusFilter.value || undefined
    rows.value = await articleApi.list(
      isPlatformView.value ? { all: true, status } : { status }
    ) as any[]
  } finally {
    loading.value = false
  }
}

/** 各平台资讯默认从自己的官网加载：有官网文件地址且库里为空时自动导入一次。 */
async function autoLoadFromSites() {
  try {
    if (isPlatformView.value) {
      await loadTenants()
      for (const tenant of tenants.value) {
        const key = `tenant:${tenant.id}`
        if (autoDone.value.includes(key)) continue
        const config: any = await platformApi.tenantConfig(tenant.id)
        if (!config?.site?.source_path) continue
        const existing = await articleApi.list({ all: true, tenant_id: tenant.id })
        if (existing.length) { markAuto(key); continue }
        await articleApi.importSite(tenant.id)
        markAuto(key)
      }
    } else {
      const site: any = await siteApi.get()
      if (site?.source_path && !rows.value.length) {
        await articleApi.importSite()
        markAuto(`tenant:${site.tenant_id || 'current'}`)
      }
    }
    await load()
  } catch { /* 自动导入失败不阻断页面 */ }
}

function markAuto(key: string) {
  if (!autoDone.value.includes(key)) autoDone.value.push(key)
  localStorage.setItem(AUTO_KEY, JSON.stringify(autoDone.value))
}

let initialized = false
onActivated(() => {
  if (initialized) load()
})

onMounted(async () => {
  await loadTenants()
  await load()
  if (canWriteContent.value) await autoLoadFromSites()
  initialized = true
})

function openCreate() {
  if (isPlatformView.value && !scopeTenantId.value) return ElMessage.warning('请先选择目标平台')
  const query = isPlatformView.value && scopeTenantId.value ? { tenantId: String(scopeTenantId.value) } : undefined
  router.push({ path: '/articles/new', query })
}
function openEdit(row: any) {
  const query = isPlatformView.value && row.tenant_id ? { tenantId: String(row.tenant_id) } : undefined
  router.push({ path: `/articles/${row.id}`, query })
}

function openImport() {
  importTenantId.value = isPlatformView.value ? scopeTenantId.value : null
  importForce.value = false
  importOpen.value = true
}
async function importSite() {
  if (isPlatformView.value && !importTenantId.value) {
    return ElMessage.warning('请先选择要导入的平台')
  }
  try {
    const res: any = await articleApi.importSite(
      isPlatformView.value ? importTenantId.value! : undefined, importForce.value
    )
    ElMessage.success(`${res.tenant_name || '该平台'}：新增 ${res.created} 篇，跳过 ${res.skipped} 篇`)
    importOpen.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '导入失败，请检查官网文件地址')
  }
}

const busyId = ref<number | null>(null)

async function syncArticle(row: any, offline = false) {
  if (busyId.value !== null) return
  if (offline) {
    const confirmed = await ElMessageBox.confirm(
      `下架《${row.title}》后，官网将移除详情页、首页及列表入口和站点地图记录。原稿将移至后台归档，可继续编辑或重新上架。`,
      '确认下架', { type: 'warning', confirmButtonText: '下架', cancelButtonText: '取消' }
    ).then(() => true, () => false)
    if (!confirmed) return
  }
  busyId.value = row.id
  try {
    const action = offline ? articleApi.offline : articleApi.publish
    const result = await action(row.id, isPlatformView.value ? row.tenant_id : undefined)
    ElMessage.success(result.sync_message || (offline ? '已下架' : '已发布'))
  } catch (error: any) {
    ElMessage.error(error.response?.data?.detail || '同步失败，请检查部署记录')
  } finally {
    busyId.value = null
    await load()
  }
}
async function remove(row: any) {
  await ElMessageBox.confirm('确认删除这条草稿？删除后不可恢复。', '提示', { type: 'warning' })
  await articleApi.remove(row.id, isPlatformView.value ? row.tenant_id : undefined)
  ElMessage.success('已删除')
  await load()
}
function openSourceFile(row: any) {
  router.push({
    path: '/site-files',
    query: {
      tenantId: String(row.tenant_id),
      path: row.source_file || '',
      open: row.source_file || '',
    },
  })
}
</script>

<template>
  <div>
    <div class="toolbar">
      <div>
        <h2>资讯管理</h2>
        <p class="subtitle">
          {{ isPlatformView
            ? '平台视角：汇总所有平台的资讯；导入与新建需先选择目标平台'
            : '可新建资讯，也可从本平台官网 news 目录导入已有文章' }}

        </p>
      </div>
      <div class="toolbar-actions">
        <el-select v-if="isPlatformView" v-model="scopeTenantId" placeholder="目标平台" size="default" style="width:150px">
          <el-option v-for="t in tenants" :key="t.id" :label="t.name" :value="t.id" />
        </el-select>
        <el-select v-model="statusFilter" placeholder="全部状态" clearable size="default" style="width:120px" @change="load">
          <el-option :value="1" label="草稿" />
          <el-option :value="2" label="待同步" />
          <el-option :value="3" label="已上线" />
          <el-option :value="4" label="已下架" />
        </el-select>
        <el-button v-if="canWriteContent" @click="openImport"><el-icon><Download /></el-icon>导入官网资讯</el-button>
        <el-button v-if="canWriteContent" type="primary" @click="openCreate"><el-icon><Plus /></el-icon>新建资讯</el-button>
      </div>
    </div>

    <el-table :data="rows" v-loading="loading || busyId !== null" border>
      <el-table-column v-if="isPlatformView" prop="tenant_name" label="所属平台" width="130">
        <template #default="{ row }"><el-tag size="small" type="warning" effect="plain">{{ row.tenant_name }}</el-tag></template>
      </el-table-column>
      <el-table-column prop="title" label="标题" min-width="240" show-overflow-tooltip />
      <el-table-column prop="category" label="分类" width="110" />
      <el-table-column label="状态" width="100">
        <template #default="{ row }"><el-tag :type="statusTagType[row.status] || 'info'">{{ statusText[row.status] || '未知' }}</el-tag></template>
      </el-table-column>
      <el-table-column label="源文件" min-width="180">
        <template #default="{ row }">
          <span v-if="row.status === 4" class="muted">已归档，可在后台编辑</span>
          <el-button v-else-if="row.source_file && isSuperAdmin" link type="primary" @click="openSourceFile(row)">{{ row.source_file }}</el-button>
          <span v-else class="muted">{{ row.source_file || '未记录' }}</span>
        </template>
      </el-table-column>
      <el-table-column label="发布日期" width="125">
        <template #default="{ row }">{{ row.publish_date?.slice(0, 10) }}</template>
      </el-table-column>
      <el-table-column v-if="canWriteContent" label="操作" width="240" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
          <el-button v-if="row.status !== 3" link type="success"  :disabled="busyId !== null" @click="syncArticle(row)">{{ row.status === 4 ? '重新上架' : row.status === 2 ? '重试同步' : '发布' }}</el-button>
          <el-button v-if="row.status === 3" link type="warning"  :disabled="busyId !== null" @click="syncArticle(row, true)">下架</el-button>
          <el-button v-if="row.status === 1 && canManageAccounts" link type="danger" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
    <div v-if="!rows.length && !loading" class="empty-hint">该平台暂无资讯，可点「导入官网资讯」从官网文件地址加载。</div>

    <el-dialog v-model="importOpen" title="从官网导入资讯" width="480px">
      <el-alert type="info" :closable="false" show-icon style="margin-bottom:16px"
                title="读取该平台「官网文件根目录」下的 news/index.html；可先在官网配置里填写地址。" />
      <el-form label-position="top">
        <el-form-item v-if="isPlatformView" label="目标平台">
          <el-select v-model="importTenantId" style="width:100%">
            <el-option v-for="t in tenants" :key="t.id" :label="t.name" :value="t.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="覆盖已有同文件资讯">
          <el-switch v-model="importForce" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="importOpen = false">取消</el-button>
        <el-button type="primary" @click="importSite">开始导入</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; gap: 16px; }
.toolbar-actions { display: flex; gap: 8px; align-items: center; }
.toolbar h2 { margin: 0; font-size: 20px; }
.subtitle { margin: 4px 0 0; color: #94a3b8; font-size: 13px; }
.muted { color: #94a3b8; font-size: 12px; }
.empty-hint { text-align: center; padding: 24px; color: #94a3b8; font-size: 13px; }
</style>

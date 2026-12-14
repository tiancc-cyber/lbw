<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { authApi, platformApi, wechatApi } from '../api'
import { isPlatformView, isSuperAdmin } from '../store/session'
import DouyinPublishPanel from '../components/DouyinPublishPanel.vue'

const activePlatform = ref<'wechat' | 'douyin'>('wechat')

const me = ref<any>({ tenant_role: 'viewer' })
const articles = ref<any[]>([])
const accounts = ref<any[]>([])
const tenants = ref<any[]>([])
const scopeTenantId = ref<number | null>(null)
const loading = ref(false)
const selectedRows = ref<any[]>([])

const editOpen = ref(false)
const editLoading = ref(false)
const editingId = ref<number | null>(null)
const form = ref<any>({
  title: '', author: '', digest: '', content_html: '', cover_key: '', cover_url: '', status: 1,
})

const previewOpen = ref(false)
const previewHtml = ref('')
const previewDoc = computed(() => {
  const body = previewHtml.value || '<p style="color:#94a3b8">暂无内容</p>'
  if (/<html[\s>]/i.test(body)) return body
  return `<!doctype html><html><head><meta charset="utf-8"><style>
    body{margin:16px;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;line-height:1.75;color:#333}
    img{max-width:100%;height:auto}table{border-collapse:collapse}p{ margin:0 0 12px }
  </style></head><body>${body}</body></html>`
})

const publishOpen = ref(false)
const publishing = ref(false)
const selectedAccountIds = ref<number[]>([])
const publishArticles = ref<any[]>([])  // 打开发布弹窗时的文章快照，删除后结果页仍可看
const publishResult = ref<any>(null)

const historyOpen = ref(false)
const logs = ref<any[]>([])
const logsLoading = ref(false)

const statusMeta: Record<string, { label: string; type: string }> = {
  pending: { label: '待发布', type: 'info' },
  published: { label: '已发布', type: 'success' },
  partial: { label: '部分发布', type: 'warning' },
  failed: { label: '发布失败', type: 'danger' },
}
function statusOf(value: string) { return statusMeta[value] || statusMeta.pending }

const canEdit = computed(() =>
  isPlatformView.value || ['owner', 'admin', 'editor'].includes(me.value.tenant_role))

function scopedTenant() { return isPlatformView.value ? (scopeTenantId.value ?? undefined) : undefined }

async function loadBase() {
  try { me.value = await authApi.me() } catch { /* 忽略 */ }
  if (isPlatformView.value) {
    try {
      tenants.value = await platformApi.tenants() as any[]
      if (!scopeTenantId.value && tenants.value.length) scopeTenantId.value = tenants.value[0].id
    } catch { /* 忽略 */ }
  }
}

async function load() {
  loading.value = true
  try {
    const params = { all: isPlatformView.value, tenant_id: scopedTenant() }
    const [a, b] = await Promise.all([
      wechatApi.articles(params) as Promise<any[]>,
      wechatApi.accounts(params) as Promise<any[]>,
    ])
    articles.value = a
    accounts.value = b
    selectedRows.value = []
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '数据加载失败')
    articles.value = []
    accounts.value = []
  } finally { loading.value = false }
}

async function loadLogs() {
  logsLoading.value = true
  try {
    logs.value = await wechatApi.publishLogs({
      all: isPlatformView.value,
      tenant_id: scopedTenant(),
    }) as any[]
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '发布历史加载失败')
    logs.value = []
  } finally { logsLoading.value = false }
}

function openHistory() { historyOpen.value = true; loadLogs() }

onMounted(async () => { await loadBase(); await load() })
watch(scopeTenantId, () => { load(); if (historyOpen.value) loadLogs() })

function openCreate() {
  editingId.value = null
  form.value = { title: '', author: '', digest: '', content_html: '', cover_key: '', cover_url: '', status: 1 }
  editOpen.value = true
}

function openEdit(row: any) {
  editingId.value = row.id
  form.value = {
    title: row.title, author: row.author || '', digest: row.digest || '',
    content_html: row.content_html, cover_key: row.cover_key || '',
    cover_url: row.cover_url || '', status: row.status,
  }
  editOpen.value = true
}

async function handleCoverUpload(options: any) {
  try {
    const res: any = await wechatApi.uploadCover(options.file, scopedTenant())
    form.value.cover_key = res.key
    form.value.cover_url = res.url
    ElMessage.success('封面已上传，发布时将优先使用')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '封面上传失败')
  }
}

async function saveArticle() {
  if (!form.value.title.trim()) return ElMessage.warning('请填写文章标题')
  if (!form.value.content_html.trim()) return ElMessage.warning('请粘贴或填写 HTML 正文')
  editLoading.value = true
  try {
    const data = {
      title: form.value.title.trim(), author: form.value.author || null,
      digest: form.value.digest || null, content_html: form.value.content_html,
      cover_key: form.value.cover_key || null, status: form.value.status,
    }
    if (editingId.value) await wechatApi.updateArticle(editingId.value, data, scopedTenant())
    else await wechatApi.createArticle(data, scopedTenant())
    ElMessage.success(editingId.value ? '文章已更新' : '文章已保存')
    editOpen.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  } finally { editLoading.value = false }
}

function openPreview(html: string) { previewHtml.value = html; previewOpen.value = true }

async function removeArticle(row: any) {
  await ElMessageBox.confirm(`确认删除文章「${row.title}」？`, '提示', { type: 'warning' })
  try {
    await wechatApi.removeArticle(row.id, scopedTenant())
    ElMessage.success('已删除')
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '删除失败')
  }
}

function openPublish() {
  if (!selectedRows.value.length) return ElMessage.warning('请先勾选要发布的一篇或多篇文章')
  if (!accounts.value.length) return ElMessage.warning('请先在「公众号配置」添加公众号')
  publishArticles.value = [...selectedRows.value]
  selectedAccountIds.value = []
  publishResult.value = null
  publishOpen.value = true
}

async function doPublish() {
  if (!selectedAccountIds.value.length) return ElMessage.warning('请至少选择一个公众号')
  publishing.value = true
  try {
    const result = await wechatApi.publish({
      article_ids: publishArticles.value.map((r) => r.id),
      account_ids: selectedAccountIds.value,
    }, scopedTenant()) as any
    publishResult.value = result
    if (result.failed === 0) ElMessage.success('已全部发送到草稿箱')
    else ElMessage.warning(`成功 ${result.succeeded} 条，失败 ${result.failed} 条`)

    // 成功发布后询问是否物理删除：删文章但保留发布历史
    const successIds = publishArticles.value
      .filter((row) => result.results.some((r: any) => r.article_id === row.id && r.success))
      .map((row) => row.id)
    if (!successIds.length) return
    try {
      await ElMessageBox.confirm(
        `已成功发布 ${successIds.length} 篇文章。是否物理删除这些文章？删除后不可恢复，发布历史仍会保留。`,
        '清理已发布文章',
        { type: 'info', confirmButtonText: '物理删除', cancelButtonText: '保留文章' },
      )
      let deleted = 0
      for (const id of successIds) {
        try {
          await wechatApi.removeArticle(id, scopedTenant(), true)
          deleted += 1
        } catch { /* 单篇失败不影响其他 */ }
      }
      if (deleted) {
        ElMessage.success(`已物理删除 ${deleted} 篇文章，发布历史保留`)
        await load()
        if (historyOpen.value) await loadLogs()
      }
    } catch { /* 用户选择保留 */ }
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '发布失败')
  } finally { publishing.value = false }
}

function formatTime(v: string) { return v ? v.replace('T', ' ').slice(0, 16) : '-' }
</script>

<template>
  <div>
    <div class="toolbar">
      <div>
        <h2>一键发布</h2>
        <p class="subtitle">同一入口切换平台：公众号把文章发到草稿箱，抖音把多张图片发为图文</p>
      </div>
      <div class="toolbar-actions">
        <el-select v-if="isPlatformView" v-model="scopeTenantId" size="default" style="width:150px" placeholder="选择平台">
          <el-option v-for="t in tenants" :key="t.id" :label="t.name" :value="t.id" />
        </el-select>
      </div>
    </div>

    <el-tabs v-model="activePlatform" style="margin-bottom:14px">
      <el-tab-pane label="微信公众号" name="wechat" />
      <el-tab-pane v-if="isSuperAdmin" label="抖音图文" name="douyin" />
    </el-tabs>

    <template v-if="activePlatform === 'douyin'">
      <DouyinPublishPanel :scoped-tenant="scopedTenant()" />
    </template>

    <template v-else>
    <div class="toolbar" style="margin-top:-6px">
      <div class="toolbar-actions">
        <el-button @click="openHistory"><el-icon><Clock /></el-icon>发布历史</el-button>
        <el-button v-if="canEdit" @click="openCreate"><el-icon><Plus /></el-icon>新建文章</el-button>
        <el-button v-if="canEdit" type="primary" @click="openPublish"><el-icon><Promotion /></el-icon>一键发布</el-button>
      </div>
    </div>

    <el-card>
      <div class="filter-bar">
        <span class="tip">已选 {{ selectedRows.length }} 篇文章 · 已配置 {{ accounts.length }} 个公众号</span>
        <span class="count">共 {{ articles.length }} 篇</span>
      </div>
      <el-table :data="articles" v-loading="loading" border @selection-change="(rows: any[]) => selectedRows = rows">
        <el-table-column type="selection" width="46" />
        <el-table-column v-if="isPlatformView" prop="tenant_name" label="所属平台" width="110">
          <template #default="{ row }"><el-tag size="small" type="warning" effect="plain">{{ row.tenant_name }}</el-tag></template>
        </el-table-column>
        <el-table-column label="封面" width="72">
          <template #default="{ row }">
            <el-image v-if="row.cover_url" :src="row.cover_url" style="width:48px;height:36px" fit="cover" :preview-src-list="[row.cover_url]" />
            <span v-else class="hint">正文首图</span>
          </template>
        </el-table-column>
        <el-table-column prop="title" label="文章标题" min-width="200" show-overflow-tooltip />
        <el-table-column prop="author" label="作者" width="110" show-overflow-tooltip />
        <el-table-column label="摘要" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">{{ row.digest || (row.content_html || '').replace(/<[^>]+>/g, '').slice(0, 60) }}</template>
        </el-table-column>
        <el-table-column label="发布状态" width="140">
          <template #default="{ row }">
            <div class="status-cell">
              <el-tag size="small" :type="statusOf(row.publish_status).type">{{ statusOf(row.publish_status).label }}</el-tag>
              <span v-if="row.published_at" class="status-sub">{{ formatTime(row.published_at) }} · {{ row.publish_count }} 次</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="150">
          <template #default="{ row }">{{ formatTime(row.updated_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openPreview(row.content_html)">预览</el-button>
            <el-button v-if="canEdit" link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button v-if="canEdit" link type="danger" @click="removeArticle(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!articles.length && !loading" class="empty">还没有文章，点「新建文章」粘贴 HTML 内容</div>
    </el-card>

    <el-dialog v-model="editOpen" :title="editingId ? '编辑文章' : '新建文章'" width="800px" top="4vh">
      <el-form label-position="top">
        <el-row :gutter="16">
          <el-col :span="16"><el-form-item label="文章标题">
            <el-input v-model="form.title" placeholder="公众号文章标题" />
          </el-form-item></el-col>
          <el-col :span="8"><el-form-item label="作者（选填）">
            <el-input v-model="form.author" placeholder="微信最多显示 8 字" />
          </el-form-item></el-col>
        </el-row>
        <el-form-item label="摘要（选填，留空时微信自动截取）">
          <el-input v-model="form.digest" placeholder="微信最多显示 120 字" />
        </el-form-item>
        <el-form-item label="封面图片（选填；不上传时自动取正文第一张图）">
          <div class="cover-row">
            <el-upload :show-file-list="false" :http-request="handleCoverUpload" accept="image/*">
              <el-button size="small">{{ form.cover_key ? '更换封面' : '上传封面' }}</el-button>
            </el-upload>
            <el-image v-if="form.cover_url" :src="form.cover_url" style="width:96px;height:60px" fit="cover" />
            <el-button v-if="form.cover_key" link type="danger" size="small" @click="form.cover_key = ''; form.cover_url = ''">移除</el-button>
            <span class="hint">支持 jpg / png / gif / bmp，≤10MB</span>
          </div>
        </el-form-item>
        <el-form-item label="HTML 正文（可直接粘贴公众号排版后的完整 HTML）">
          <el-input v-model="form.content_html" type="textarea" :rows="14"
            placeholder="<section style='...'>粘贴带样式的 HTML 内容</section>" />
          <el-button link type="primary" size="small" style="margin-top:6px"
            @click="openPreview(form.content_html)">预览当前内容</el-button>
        </el-form-item>
        <el-form-item label="状态">
          <el-switch v-model="form.status" :active-value="1" :inactive-value="0" active-text="启用" inactive-text="停用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="editLoading" @click="saveArticle">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="previewOpen" title="文章预览" width="60%" top="4vh">
      <iframe :srcdoc="previewDoc" sandbox="" class="preview-frame" />
      <template #footer><el-button @click="previewOpen = false">关闭</el-button></template>
    </el-dialog>

    <el-dialog v-model="historyOpen" title="发布历史" width="880px" top="5vh">
      <el-alert type="info" :closable="false" show-icon style="margin-bottom:12px"
        title="按「文章 × 公众号」记录每次发布结果；即使文章已物理删除，这里仍保留标题与结果快照。" />
      <el-table :data="logs" v-loading="logsLoading" border size="small" max-height="60vh">
        <el-table-column v-if="isPlatformView" prop="tenant_name" label="所属平台" width="110">
          <template #default="{ row }"><el-tag size="small" type="warning" effect="plain">{{ row.tenant_name }}</el-tag></template>
        </el-table-column>
        <el-table-column label="发布时间" width="150">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column prop="article_title" label="文章" min-width="160" show-overflow-tooltip />
        <el-table-column prop="account_name" label="公众号" min-width="130" show-overflow-tooltip />
        <el-table-column label="结果" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.success ? 'success' : 'danger'">{{ row.success ? '成功' : '失败' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="draft_media_id" label="草稿 ID" min-width="120" show-overflow-tooltip />
        <el-table-column prop="error" label="说明" min-width="180" show-overflow-tooltip />
      </el-table>
      <div v-if="!logs.length && !logsLoading" class="empty">还没有发布记录</div>
      <template #footer><el-button @click="historyOpen = false">关闭</el-button></template>
    </el-dialog>

    <el-dialog v-model="publishOpen" title="发送到公众号草稿箱" width="760px" top="6vh">
      <div class="publish-section">
        <h4>1. 已选文章（{{ publishArticles.length }} 篇）</h4>
        <div class="selected-articles">
          <el-tag v-for="row in publishArticles" :key="row.id" size="small" effect="plain" style="margin:0 6px 6px 0">{{ row.title }}</el-tag>
        </div>
      </div>
      <div class="publish-section">
        <h4>2. 选择公众号（可多选，也可只选一个）</h4>
        <el-select v-model="selectedAccountIds" multiple filterable collapse-tags collapse-tags-tooltip
          placeholder="请选择公众号" style="width:100%">
          <el-option v-for="account in accounts" :key="account.id" :label="account.name" :value="account.id"
            :disabled="account.status !== 1">
            <span class="account-option">
              <span class="option-name">{{ account.name }}</span>
              <span class="option-id">{{ account.app_id }}</span>
            </span>
          </el-option>
        </el-select>
        <div v-if="!accounts.length" class="hint">暂无可用公众号，请先在「公众号配置」添加。</div>
        <div v-else class="hint">已停用的公众号不可选；下拉可搜索公众号名称。</div>
      </div>

      <div v-if="publishResult" class="publish-section">
        <h4>3. 发布结果：成功 {{ publishResult.succeeded }} / {{ publishResult.total }}</h4>
        <el-table :data="publishResult.results" border size="small" max-height="260">
          <el-table-column prop="account_name" label="公众号" width="140" />
          <el-table-column prop="article_title" label="文章" min-width="160" show-overflow-tooltip />
          <el-table-column label="结果" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="row.success ? 'success' : 'danger'">{{ row.success ? '成功' : '失败' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="error" label="说明" min-width="180" show-overflow-tooltip />
        </el-table>
      </div>
      <template #footer>
        <el-button @click="publishOpen = false">关闭</el-button>
        <el-button type="primary" :loading="publishing" @click="doPublish">发送到草稿箱</el-button>
      </template>
    </el-dialog>
    </template>
  </div>
</template>

<style scoped>
.toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; gap: 16px; }
.toolbar-actions { display: flex; gap: 8px; }
.toolbar h2 { margin: 0; font-size: 20px; }
.subtitle { margin: 4px 0 0; color: #94a3b8; font-size: 13px; }
.filter-bar { display: flex; align-items: center; margin-bottom: 12px; }
.status-cell { display: flex; flex-direction: column; align-items: flex-start; gap: 3px; }
.status-sub { color: #94a3b8; font-size: 11px; white-space: nowrap; }
.tip { color: #64748b; font-size: 13px; }
.count { color: #94a3b8; font-size: 12px; margin-left: auto; }
.hint { color: #94a3b8; font-size: 12px; }
.empty { text-align: center; color: #94a3b8; padding: 30px 0; font-size: 13px; }
.cover-row { display: flex; align-items: center; gap: 10px; }
.preview-frame { width: 100%; height: 62vh; border: 1px solid #e5e7eb; border-radius: 6px; background: #fff; }
.publish-section { margin-bottom: 16px; }
.publish-section h4 { margin: 0 0 8px; font-size: 14px; color: #334155; }
.selected-articles { max-height: 80px; overflow-y: auto; }
.account-option { display: flex; justify-content: space-between; gap: 12px; width: 100%; }
.option-name { font-weight: 600; }
.option-id { color: #94a3b8; font-size: 12px; }
</style>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { authApi, knowledgeApi, platformApi } from '../api'
import { isPlatformView } from '../store/session'

const me = ref<any>({ tenant_role: 'viewer' })
const docs = ref<any[]>([])
const tenants = ref<any[]>([])
const categories = ref<string[]>([])
const scopeTenantId = ref<number | null>(null)
const categoryFilter = ref('')
const keyword = ref('')
const loading = ref(false)

const editOpen = ref(false)
const editLoading = ref(false)
const editingId = ref<number | null>(null)
const form = ref<any>({ title: '', category: '其他', content_md: '', keywords: '', status: 1 })

const detailOpen = ref(false)
const detail = ref<any>(null)

const canEdit = computed(() => {
  if (isPlatformView.value) return true // 超管平台视角
  return ['owner', 'admin', 'editor'].includes(me.value.tenant_role)
})

async function loadBase() {
  try { me.value = await authApi.me() } catch { /* 忽略 */ }
  try {
    const res: any = await knowledgeApi.categories()
    categories.value = res.categories || []
  } catch { /* 忽略 */ }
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
    docs.value = await knowledgeApi.list({
      all: isPlatformView.value,
      tenant_id: isPlatformView.value ? (scopeTenantId.value ?? undefined) : undefined,
      category: categoryFilter.value || undefined,
      keyword: keyword.value || undefined,
    }) as any[]
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '知识库加载失败')
    docs.value = []
  } finally { loading.value = false }
}

onMounted(async () => { await loadBase(); await load() })
watch(scopeTenantId, load)
watch([categoryFilter], load)

let searchTimer: any = null
watch(keyword, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(load, 400)
})

function openCreate() {
  editingId.value = null
  form.value = { title: '', category: '其他', content_md: '', keywords: '', status: 1 }
  editOpen.value = true
}

function openEdit(row: any) {
  editingId.value = row.id
  form.value = {
    title: row.title, category: row.category, content_md: row.content_md,
    keywords: (row.keywords || []).join('、'), status: row.status,
  }
  editOpen.value = true
}

function scopedTenant() { return isPlatformView.value ? (scopeTenantId.value ?? undefined) : undefined }
function rowTenant(row: any) { return isPlatformView.value ? row.tenant_id : undefined }

async function saveDoc() {
  if (!form.value.title.trim()) return ElMessage.warning('请填写标题')
  if (!form.value.content_md.trim()) return ElMessage.warning('请填写内容')
  editLoading.value = true
  try {
    const data = {
      title: form.value.title,
      category: form.value.category,
      content_md: form.value.content_md,
      keywords: form.value.keywords.split(/[、,，;；\s]+/).filter(Boolean),
      status: form.value.status,
    }
    if (editingId.value) await knowledgeApi.update(editingId.value, data, rowTenantById(editingId.value))
    else await knowledgeApi.create(data, scopedTenant())
    ElMessage.success(editingId.value ? '知识条目已更新' : '知识条目已创建')
    editOpen.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  } finally { editLoading.value = false }
}

function rowTenantById(id: number) {
  const row = docs.value.find((d) => d.id === id)
  return row ? row.tenant_id : undefined
}

function openDetail(row: any) { detail.value = row; detailOpen.value = true }

async function removeDoc(row: any) {
  await ElMessageBox.confirm(`确认删除知识条目「${row.title}」？`, '提示', { type: 'warning' })
  try {
    await knowledgeApi.remove(row.id, rowTenant(row))
    ElMessage.success('已删除')
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '删除失败')
  }
}

const categoryTagType: Record<string, string> = {
  公司简介: 'primary', 菜品信息: 'success', 荣誉资质: 'warning',
  产品工艺: 'danger', 新闻动态: 'info', 品牌人物: 'primary', 其他: 'info',
}
function formatTime(v: string) { return v ? v.replace('T', ' ').slice(0, 16) : '-' }
</script>

<template>
  <div>
    <div class="toolbar">
      <div>
        <h2>企业知识库</h2>
        <p class="subtitle">沉淀品牌事实与标准信息，供内容生成与 AI 检索引用（GEO）；企业只能看自己的，超管可查看全部平台</p>
      </div>
      <div class="toolbar-actions">
        <el-select v-if="isPlatformView" v-model="scopeTenantId" size="default" style="width:150px" placeholder="选择平台">
          <el-option v-for="t in tenants" :key="t.id" :label="t.name" :value="t.id" />
        </el-select>
        <el-button v-if="canEdit" type="primary" @click="openCreate"><el-icon><Plus /></el-icon>新建条目</el-button>
      </div>
    </div>

    <el-card>
      <div class="filter-bar">
        <el-select v-model="categoryFilter" clearable placeholder="全部分类" size="small" style="width:140px">
          <el-option v-for="c in categories" :key="c" :label="c" :value="c" />
        </el-select>
        <el-input v-model="keyword" placeholder="搜索标题 / 内容关键词" size="small" style="width:240px" clearable />
        <span class="count">共 {{ docs.length }} 条</span>
      </div>
      <el-table :data="docs" v-loading="loading" border>
        <el-table-column v-if="isPlatformView" prop="tenant_name" label="平台" width="120">
          <template #default="{ row }"><el-tag size="small" type="warning" effect="plain">{{ row.tenant_name }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="title" label="标题" min-width="220" show-overflow-tooltip />
        <el-table-column label="分类" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="categoryTagType[row.category] || 'info'">{{ row.category }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="关键词" min-width="160">
          <template #default="{ row }">
            <el-tag v-for="kw in (row.keywords || []).slice(0, 3)" :key="kw" size="small" effect="plain" style="margin-right:4px">{{ kw }}</el-tag>
            <span v-if="(row.keywords || []).length > 3" class="hint">+{{ row.keywords.length - 3 }}</span>
          </template>
        </el-table-column>
        <el-table-column label="来源" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.source === 'import' ? 'success' : 'info'">{{ row.source === 'import' ? '导入' : '手动' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 1 ? 'success' : 'info'">{{ row.status === 1 ? '启用' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="150">
          <template #default="{ row }">{{ formatTime(row.updated_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row)">查看</el-button>
            <el-button v-if="canEdit" link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button v-if="canEdit" link type="danger" @click="removeDoc(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!docs.length && !loading" class="empty">当前筛选下暂无知识条目</div>
    </el-card>

    <el-dialog v-model="editOpen" :title="editingId ? '编辑知识条目' : '新建知识条目'" width="720px" top="5vh">
      <el-form label-position="top">
        <el-row :gutter="16">
          <el-col :span="14"><el-form-item label="标题"><el-input v-model="form.title" placeholder="例如：公司简介" /></el-form-item></el-col>
          <el-col :span="10">
            <el-form-item label="分类">
              <el-select v-model="form.category" style="width:100%">
                <el-option v-for="c in categories" :key="c" :label="c" :value="c" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="关键词（用于 AI 检索命中，用、或逗号分隔）">
          <el-input v-model="form.keywords" placeholder="例如：陇八味、牛肉面、公司简介" />
        </el-form-item>
        <el-form-item label="内容（Markdown）">
          <el-input v-model="form.content_md" type="textarea" :rows="14" placeholder="填写品牌事实、标准信息等" />
        </el-form-item>
        <el-form-item label="状态">
          <el-switch v-model="form.status" :active-value="1" :inactive-value="0" active-text="启用" inactive-text="停用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="editLoading" @click="saveDoc">保存</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="detailOpen" :title="detail?.title || '知识条目'" size="50%">
      <div v-if="detail" class="detail">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="分类">{{ detail.category }}</el-descriptions-item>
          <el-descriptions-item label="状态">{{ detail.status === 1 ? '启用' : '停用' }}</el-descriptions-item>
          <el-descriptions-item label="关键词" :span="2">{{ (detail.keywords || []).join('、') || '-' }}</el-descriptions-item>
          <el-descriptions-item v-if="isPlatformView" label="平台">{{ detail.tenant_name }}</el-descriptions-item>
          <el-descriptions-item label="更新时间">{{ formatTime(detail.updated_at) }}</el-descriptions-item>
        </el-descriptions>
        <pre class="content-box">{{ detail.content_md }}</pre>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; gap: 16px; }
.toolbar-actions { display: flex; gap: 8px; }
.toolbar h2 { margin: 0; font-size: 20px; }
.subtitle { margin: 4px 0 0; color: #94a3b8; font-size: 13px; }
.filter-bar { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
.count { color: #94a3b8; font-size: 12px; margin-left: auto; }
.empty { text-align: center; color: #94a3b8; padding: 30px 0; font-size: 13px; }
.hint { color: #94a3b8; font-size: 12px; }
.detail .content-box { white-space: pre-wrap; background: #f8fafc; padding: 12px; border-radius: 6px; font-size: 13px; line-height: 1.6; margin-top: 14px; }
</style>

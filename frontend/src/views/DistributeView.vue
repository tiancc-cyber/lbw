<script setup lang="ts">
import { computed, onActivated, onDeactivated, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { distributeApi } from '../api'
import { prompts, showVerification, refreshSignal } from '../store/verification'
import { useRouter, useRoute } from 'vue-router'
import { useDistributionScope, platformLabel, SOCIAL_META, IMAGE_PLATFORMS, canSchedule, type Target, type Row } from './distribution'
import { isPlatformView, canWriteContent } from '../store/session'

const router = useRouter()
const route = useRoute()
const { tenants, scopeTenantId, wechatAccounts, socialAccounts, canSocial, scopedTenant, loadBase } =
  useDistributionScope(Number(route.query.tenantId))
const rows = ref<Row[]>([])
const checkedIds = ref<number[]>([])
const loading = ref(false)
const dispatching = ref(false)

let pollTimer: number | undefined
let active = false
let waitingIds: number[] = []
async function loadRows(quiet = false) {
  const tenant = scopedTenant()
  if (!quiet) loading.value = true
  try {
    const data = await distributeApi.items({ tenant_id: scopedTenant() }) as any[]
    if (tenant !== scopedTenant()) return
    rows.value = data.map((r) => ({
      id: r.id, title: r.title, body_html: r.body_html,
      body_format: r.body_format || 'md', digest: r.digest || '',
      cover_key: r.cover_key || null, cover_url: r.cover_url || null,
      image_keys: r.image_keys || [], image_urls: r.image_urls || [],
      tags: r.tags || [], targets: r.targets || [], status: r.status,
      last_result: r.last_result || null,
    }))
    window.clearTimeout(pollTimer)
    if (active && rows.value.some(r => inProgress(r))) {
      pollTimer = window.setTimeout(() => loadRows(true), 2500)
    }
    if (waitingIds.length && !rows.value.some(r => waitingIds.includes(r.id!) && inProgress(r))) {
      const results = rows.value.filter(r => waitingIds.includes(r.id!)).flatMap(r => r.last_result || [])
      waitingIds = []
      refreshSignal.value++
      if (results.length) {
        result.value = { total: results.length, succeeded: results.filter(r => r.success).length, results }
        detailOpen.value = false
        resultOpen.value = true
      }
    }
    checkedIds.value = []
  } catch (e: any) {
    if (active && quiet) pollTimer = window.setTimeout(() => loadRows(true), 10000)
    ElMessage.error(e.response?.data?.detail || '内容列表加载失败')
  } finally { loading.value = false }
}

async function refresh() {
  await loadBase()
  if (!isPlatformView.value || scopeTenantId.value) await loadRows()
}
onActivated(() => { active = true; refresh() })
function stopPolling() { active = false; window.clearTimeout(pollTimer) }
onDeactivated(stopPolling)
onBeforeUnmount(stopPolling)
watch(scopeTenantId, (_value, old) => {
  if (!old) return
  waitingIds = []
  checkedIds.value = []
  rows.value = []
  socialAccounts.value = {}
  wechatAccounts.value = []
  resultOpen.value = false
  detailOpen.value = false
  refresh()
})


function openEdit(row?: Row, only = false) {
  if (isPlatformView.value && !scopeTenantId.value) return ElMessage.warning('请先选择公司')
  const path = !row ? '/distribute/new' : '/distribute/' + row.id + (only ? '/targets' : '')
  router.push({ path, query: { tenantId: scopedTenant() } })
}

async function removeRow(row: Row) {
  if (!row.id) return
  await ElMessageBox.confirm(`删除「${row.title}」？`, '提示', { type: 'warning' })
  await distributeApi.removeItem(row.id, scopedTenant())
  ElMessage.success('已删除')
  await loadRows()
}

function targetSummary(row: Row) {
  if (!row.targets.length) return '未选平台'
  const counts: Record<string, number> = {}
  for (const t of row.targets) {
    const label = t.platform === 'tencent' && t.mode ? (t.mode === 'image' ? '视频号图文' : '视频号视频') :
      t.platform === 'wechat' ? '公众号' : SOCIAL_META[t.platform]?.label || t.platform
    counts[label] = (counts[label] || 0) + 1
  }
  return Object.entries(counts)
    .map(([p, n]) => `${p} ${n}`)
    .join(' · ')
}
function scheduleSummary(row: Row) {
  const dates = row.targets.filter(t => t.publish_at && canSchedule(t.platform))
    .map(t => SOCIAL_META[t.platform].label + ' ' + t.publish_at)
  return [...new Set(dates)].join(' · ')
}
function accountLabel(id: number, platform: string) {
  const list = platform === 'wechat' ? wechatAccounts.value : (socialAccounts.value[platform] || [])
  const a = list.find((x) => x.id === id)
  return a ? a.name : `${platform === 'wechat' ? '公众号' : SOCIAL_META[platform]?.label || platform}#${id}`
}

// ===== 一键发布 =====
function selectable(row: Row) {
  return !!row.id && !!row.targets.length && !inProgress(row) && row.status !== 'published'
    && row.targets.every(t => t.platform === 'wechat' || (canSocial() && (IMAGE_PLATFORMS.includes(t.platform) || (t.platform === 'toutiao' && t.mode === 'article') || (t.platform === 'tencent' && (t.mode === 'image' || t.mode === 'video')))))
}
const readyRows = computed(() => rows.value.filter(selectable))
const checkedRows = computed(() => readyRows.value.filter((r) => checkedIds.value.includes(r.id!)))

async function doDispatch() {
  if (!checkedRows.value.length) return ElMessage.warning('请先勾选已选平台的内容')
  const ids = checkedRows.value.map(r => r.id!)
  const tenant = scopedTenant()
  const summary = checkedRows.value.map(r => {
    const pending = r.targets.filter(t => !r.last_result?.some(x =>
      x.success && x.platform === t.platform && x.account_id === t.account_id))
    return '「' + r.title + '」' + pending.map(t => platformLabel(t.platform) + (t.platform === 'tencent' ? (t.mode === 'image' ? '图文' : '视频') : '') + ' · ' +
      accountLabel(t.account_id, t.platform) + (t.platform === 'wechat' ? '（存草稿）' : t.publish_at ? '（' + t.publish_at + '）' : '（立即提交）')).join('、')
  }).join('；')
  try {
    await ElMessageBox.confirm(summary + '。已成功的账号将跳过。若上次超时，请先核对平台记录，避免重复发布。', '确认分发',
      { confirmButtonText: '确认提交', cancelButtonText: '取消', type: 'warning' })
  } catch { return }
  dispatching.value = true
  try {
    await distributeApi.run(ids, tenant)
    if (tenant !== scopedTenant()) return
    waitingIds = ids
    refreshSignal.value++
    ElMessage.success('已开始分发，请按平台提示完成验证。结果会自动更新。')
    await loadRows()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '未能确认提交状态，请刷新列表核对')
  } finally { dispatching.value = false }
}

const result = ref<any>(null)
const resultOpen = ref(false)
function inProgress(row: Row) {
  return row.status === 'running' || row.status === 'waiting'
}
function waiting(row: Row) {
  return inProgress(row) && prompts.value.some(p => p.item_id === row.id)
}
function statusType(row: Row) {
  if (waiting(row) || row.status === 'waiting') return 'warning'
  if (!row.targets.length) return 'info'
  const s = row.status
  return s === 'published' ? 'success' : s === 'partial' ? 'warning' : s === 'failed' ? 'danger' : 'primary'
}
function statusLabel(row: Row) {
  if (!row.targets.length) return '未选平台'
  const s = row.status
  if (waiting(row) || row.status === 'waiting') return '等待验证'
  if (s === 'running') return '分发中'
  if (s === 'published' && row.targets.every(t => !!t.publish_at)) return '定时已提交'
  if (s === 'published' && row.targets.every(t => t.platform === 'wechat')) return '已存草稿'
  if (row.targets.some(t => SOCIAL_META[t.platform]?.kind !== 'image' && t.platform !== 'wechat' && !t.mode)) return '请补充发布设置'
  return s === 'published' ? '已提交' : s === 'partial' ? '部分成功' : s === 'failed' ? '失败' : '待分发'
}

function resultError(row: any): string {
  const message = String(row?.error || '').trim()
  if (row?.platform === 'douyin' && message === '平台未确认提交，请检查登录状态、素材及平台发布记录')
    return '上次未取得抖音发布回执，请先到作品管理核对，避免重复发布。'
  return message || '未返回具体错误，请查看对应平台发布历史'
}
function failureSummary(row: Row): string {
  const failures = (row.last_result || []).filter((r: any) => !r.success)
  if (!failures.length) return ''
  return failures
    .map((r: any) => `${r.account_name || platformLabel(r.platform)}：${resultError(r)}`)
    .join('；')
}
function openRowResult(row: Row) {
  const results = row.last_result || []
  result.value = {
    total: results.length,
    succeeded: results.filter((r: any) => r.success).length,
    results,
  }
  detailOpen.value = false
  resultOpen.value = true
}

const selectedResult = ref<any>(null)
const detailOpen = ref(false)
function showResultDetail(row: any) {
  selectedResult.value = row
  detailOpen.value = true
}
const resultAdvice = computed(() => {
  const row = selectedResult.value
  if (!row || row.success) return ''
  if (row.platform === 'toutiao') return '请在头条号「作品管理 → 文章」检查审核状态和草稿，确认没有提交后再重试。'
  if (row.platform === 'douyin') return '系统会自动点击发布，无需手动补点。如抖音要求短信验证，请按提示操作。'
  if (row.platform === 'tencent' && row.error?.includes('图文入口')) return '请在视频号助手的「内容管理 → 图文」中核对入口。这是上次分发记录，重新分发会使用当前版本。'
  return ''
})
const resultDetailText = computed(() => {
  if (!selectedResult.value) return ''
  const r = selectedResult.value
  return `${platformLabel(r.platform)} / ${r.account_name || '-'}\n${r.success ? (r.detail || "已提交") : resultError(r)}`
})
const allErrorsText = computed(() => {
  const failures = (result.value?.results || []).filter((r: any) => !r.success)
  if (!failures.length) return ''
  return failures.map((r: any) => [
    `内容：${r.item_title || '-'}`,
    `平台：${platformLabel(r.platform)} / ${r.account_name || '-'}`,
    `失败原因：${resultError(r)}`,
  ].join('\n')).join('\n\n' + '-'.repeat(40) + '\n\n')
})

async function copyText(text: string, label = '内容') {
  if (!text.trim()) return ElMessage.warning(`没有可复制的${label}`)
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      ta.remove()
    }
    ElMessage.success(`已复制${label}`)
  } catch {
    ElMessage.error('复制失败，请手动选中下方文本复制')
  }
}
</script>
<template>
  <div>
    <div class="toolbar">
      <div>
        <h2>一键分发到多平台</h2>
        <p class="subtitle">先上传内容（可选平台），再逐行选择平台与账号，勾选后一键分发</p>
      </div>
      <div class="toolbar-actions">
        <el-select v-if="isPlatformView" v-model="scopeTenantId" size="default" style="width:150px" placeholder="选择平台">
          <el-option v-for="t in tenants" :key="t.id" :label="t.name" :value="t.id" />
        </el-select>
        <el-button @click="refresh">刷新</el-button>
        <el-button v-if="canWriteContent" type="primary" @click="openEdit()"><el-icon><Plus /></el-icon>添加内容</el-button>
        <el-button v-if="canWriteContent" type="success" :loading="dispatching" :disabled="!checkedRows.length" @click="doDispatch">
          <el-icon><Promotion /></el-icon>一键分发（{{ checkedRows.length }} 条内容）
        </el-button>
      </div>
    </div>

    <el-alert v-if="canWriteContent && !loading && !wechatAccounts.length && !Object.values(socialAccounts).flat().some(a => a.cookie_set && a.cookie_status !== 'invalid')"
      type="warning" :closable="false" show-icon style="margin-bottom:12px" title="当前还没有可用账号">
      可先保存内容。请到 <el-button link type="primary" @click="$router.push('/platform-config')">平台配置</el-button> 添加账号、完成登录并检查凭证，再回来选择目标。
    </el-alert>
    <el-alert type="info" :closable="false" show-icon style="margin-bottom:12px"
      :title="`共 ${rows.length} 条内容，${readyRows.length} 条可分发。公众号仅写入草稿箱，今日头条文章立即提交。抖音、小红书图文和视频号图文或视频均可定时。平台审核结果请在对应平台查看。`" />

    <el-table :data="rows" border v-loading="loading" @selection-change="(v:any)=>checkedIds=v.filter((r:any)=>r.targets.length).map((r:any)=>r.id)">
      <el-table-column v-if="canWriteContent" type="selection" width="46" :selectable="selectable" />
      <el-table-column label="内容" min-width="220">
        <template #default="{ row }">
          <div class="cell-title">{{ row.title }}</div>
          <div class="cell-sub">{{ (row.body_html || '').replace(/<[^>]+>/g, '').slice(0, 40) }}</div>
        </template>
      </el-table-column>
      <el-table-column label="格式" width="80">
        <template #default="{ row }"><el-tag size="small" type="info">{{ (row.body_format || 'md').toUpperCase() }}</el-tag></template>
      </el-table-column>
      <el-table-column label="素材" width="90">
        <template #default="{ row }">{{ row.image_keys.length }} 张图<span v-if="row.targets.some((t:Target) => t.video_key)"> · 视频</span></template>
      </el-table-column>
      <el-table-column label="发布平台/账号" min-width="200">
        <template #default="{ row }">
          <el-tag size="small" :type="row.targets.length ? 'primary' : 'info'">{{ targetSummary(row) }}</el-tag>
          <div v-if="row.targets.length" class="cell-sub">
            {{ row.targets.map((t:Target)=> accountLabel(t.account_id, t.platform)).join('、') }}
          </div>
          <div v-if="scheduleSummary(row)" class="cell-sub">定时 {{ scheduleSummary(row) }}</div>
        </template>
      </el-table-column>
      <el-table-column label="状态 / 失败原因" min-width="260">
        <template #default="{ row }">
          <el-tag size="small" :type="statusType(row)">{{ statusLabel(row) }}</el-tag>
          <el-button v-if="waiting(row)" link type="primary" style="margin-left:8px" @click="showVerification(row.id)">立即验证</el-button>
          <div v-if="inProgress(row)" class="cell-sub">已返回 {{ row.last_result?.length || 0 }} / {{ row.targets.length }} 个账号结果</div>
          <div v-if="failureSummary(row)" class="failure-reason" :title="failureSummary(row)" @click="openRowResult(row)">{{ failureSummary(row) }}</div>
          <el-button v-if="row.last_result && row.last_result.length" link type="primary" class="result-link" @click="openRowResult(row)">
            查看结果
          </el-button>
        </template>
      </el-table-column>
      <el-table-column v-if="canWriteContent" label="操作" width="240" fixed="right">
        <template #default="{ row }">
          <span v-if="inProgress(row)" class="cell-sub">分发结束后可修改</span>
          <template v-else>
          <el-button link type="primary" @click="openEdit(row, true)">选择平台</el-button>
          <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
          <el-button link type="danger" @click="removeRow(row)">删除</el-button>
          </template>
        </template>
      </el-table-column>
    </el-table>

    <!-- 分发结果 -->
    <el-dialog v-model="resultOpen" title="分发结果" width="960px" top="4vh">
      <div v-if="result" class="result-summary">
        <span>共 {{ result.total }} 个账号，成功 {{ result.succeeded }} 个<span v-if="result.skipped">，跳过 {{ result.skipped }} 条未选平台</span></span>
        <el-button v-if="allErrorsText" size="small" type="danger" plain @click="copyText(allErrorsText, '全部错误')">复制全部错误</el-button>
      </div>
      <el-table v-if="result" :data="result.results" border max-height="360"
        class="results-table" @row-click="showResultDetail">
        <el-table-column label="内容" min-width="140">
          <template #default="{ row }">{{ row.item_title || '-' }}</template>
        </el-table-column>
        <el-table-column label="平台" width="120">
          <template #default="{ row }">{{ platformLabel(row.platform) }}</template>
        </el-table-column>
        <el-table-column prop="account_name" label="账号" min-width="140" />
        <el-table-column v-if="result?.results?.some((r:any) => r.publish_at)" label="定时" width="150">
          <template #default="{ row }"><span>{{ row.publish_at || '-' }}</span></template>
        </el-table-column>
        <el-table-column label="结果" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.success ? 'success' : 'danger'">{{ row.success ? '成功' : '失败' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="detail" label="说明" min-width="140" show-overflow-tooltip />
        <el-table-column v-if="allErrorsText" label="失败原因" min-width="200">
          <template #default="{ row }">
            <span v-if="!row.success" class="result-error">{{ resultError(row) }}</span>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column v-if="canWriteContent" label="操作" width="80" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click.stop="showResultDetail(row)">详情</el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer><el-button @click="resultOpen = false">关闭</el-button></template>
    </el-dialog>
    <el-dialog v-model="detailOpen" append-to-body title="分发详情" width="min(540px, 92vw)">
      <template v-if="selectedResult">
        <div class="detail-head">
          <strong>{{ platformLabel(selectedResult.platform) }} · {{ selectedResult.account_name }}</strong>
          <el-tag :type="selectedResult.success ? 'success' : 'danger'">{{ selectedResult.success ? '成功' : '失败' }}</el-tag>
        </div>
        <p v-if="selectedResult.item_title">{{ selectedResult.item_title }}</p>
        <p v-if="selectedResult.publish_at">定时发布 {{ selectedResult.publish_at }}</p>
        <pre class="error-pre">{{ selectedResult.success ? (selectedResult.detail || '已提交') : resultError(selectedResult) }}</pre>
        <p v-if="resultAdvice" class="advice">{{ resultAdvice }}</p>
      </template>
      <template #footer>
        <el-button @click="copyText(resultDetailText, '结果')">复制结果</el-button>
        <el-button type="primary" @click="detailOpen = false">返回分发结果</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.toolbar { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 16px; }
.toolbar h2 { margin: 0 0 6px; font-size: 20px; font-weight: 600; }
.subtitle, .hint { margin: 0; color: #64748b; font-size: 13px; }
.toolbar-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.cell-title { font-weight: 600; }
.cell-sub { color: #94a3b8; font-size: 12px; margin-top: 2px; }
.result-summary { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 12px; font-size: 14px; font-weight: 600; }
.failure-reason { margin-top: 4px; color: #dc2626; font-size: 12px; line-height: 1.45; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; word-break: break-all; cursor: pointer; }
.failure-reason:hover { color: #b91c1c; text-decoration: underline; }
.result-link { margin-top: 2px; padding: 0; height: auto; }
.result-error { color: #dc2626; white-space: pre-wrap; word-break: break-word; }
.result-detail { margin-top: 12px; border: 1px solid #e2e8f0; border-radius: 8px; background: #f8fafc; overflow: hidden; }
.detail-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 8px 12px; border-bottom: 1px solid #e2e8f0; font-size: 13px; }
.error-pre { margin: 0; padding: 12px; max-height: 260px; overflow: auto; white-space: pre-wrap; word-break: break-word; user-select: text; font-family: Consolas, Monaco, monospace; font-size: 12px; line-height: 1.6; color: #334155; }
.results-table :deep(.el-table__row) { cursor: pointer; }
.advice { color:#556781; line-height:1.7; }
</style>

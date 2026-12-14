<script setup lang="ts">
import { computed, ref, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { MdEditor } from 'md-editor-v3'
import 'md-editor-v3/lib/style.css'
import { channels, isChannel } from '../channels'
import { distributeApi, socialApi, wechatApi } from '../api'
import { ChatDotRound, Headset, VideoCamera, Document, Reading, Check, ArrowLeft, Plus, Picture, Upload } from '@element-plus/icons-vue'
import { useRouter, useRoute } from 'vue-router'
import { useDistributionScope, platformLabel, SOCIAL_META, IMAGE_PLATFORMS, canSchedule, type Target, type Row } from './distribution'
import { isPlatformView } from '../store/session'

const router = useRouter()
const route = useRoute()
const { tenants, scopeTenantId, wechatAccounts, socialAccounts, canSocial, scopedTenant, loadBase } =
  useDistributionScope(Number(route.query.tenantId))
const MAX_IMAGES = 35
const TITLE_LIMIT: Record<string, number> = { wechat: 64, douyin: 20, xiaohongshu: 20 }
const DOUYIN_MAX_TAGS = 5
const XHS_MAX_TAGS = 10
const SCHEDULE_MIN_MS = 2 * 60 * 60 * 1000
const SCHEDULE_MAX_MS = 14 * 24 * 60 * 60 * 1000

const imagePlatformLabel = (p: string) => `${SOCIAL_META[p]?.label || p}图文`

const videoKey = ref('')
const uploading = ref(0)
const targetsOnly = ref(false)
function disabledScheduleDate(date: Date, platform: string) {
  const t = platform === 'tencent'
    ? Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) - 8 * 60 * 60 * 1000
    : date.getTime()
  const now = Date.now()
  return t + 24 * 60 * 60 * 1000 < now + SCHEDULE_MIN_MS || t > now + SCHEDULE_MAX_MS
}


const icons = { wechat: ChatDotRound, douyin: Headset, tencent: VideoCamera, xiaohongshu: Reading, toutiao: Document }
const saving = ref(false)
const ready = ref(false)
const channelsMode = ref<'image' | 'video'>('image')
const videoName = ref('')
const imageLimit = computed(() => editPlatforms.value.includes('tencent') && channelsMode.value === 'image' ? 18 : MAX_IMAGES)
const pageTitle = route.meta.title
const itemId = Number(route.params.id)
const selectedAccounts = ref<Record<string, number[]>>({})
const schedules = ref<Record<string, string | null>>({})
const accounts = (key: string) => key === 'wechat' ? wechatAccounts.value : socialAccounts.value[key] || []
const selectedCount = computed(() => editPlatforms.value.reduce((n, k) => n + (selectedAccounts.value[k]?.length || 0), 0))
const company = computed(() => tenants.value.find(t => t.id === scopeTenantId.value)?.name)
const accountOptions = computed(() => Object.fromEntries(channels.map(({ key }) => {
  const selected = new Set(selectedAccounts.value[key] || [])
  const choices = accounts(key).map(a => {
    const expired = key !== 'wechat' && (!a.cookie_set || a.cookie_status === 'invalid')
    const chosen = selected.delete(a.id)
    return { value: a.id, label: a.name + (expired ? '（请登录）' : ''), disabled: expired && !chosen }
  })
  // 已停用或删除的历史目标仍可移除，不能再次选入。
  for (const id of selected) choices.unshift({ value: id, label: '不可用账号 #' + id, disabled: false })
  return [key, choices]
})))
const imageConsumers = computed(() => channels.filter(p => editPlatforms.value.includes(p.key) &&
  (p.kind === 'image' || p.key === 'toutiao' || (p.key === 'tencent' && channelsMode.value === 'image'))))
const imageHint = computed(() => {
  const labels = imageConsumers.value.map(p => p.label)
  if (!labels.length) return '抖音、视频号图文、小红书和今日头条可共用这组配图。'
  return labels.join('、') + (labels.length > 1 ? '共用这组配图。' : '使用这组配图。')
})
function togglePlatform(key: string) {
  if (editPlatforms.value.includes(key)) {
    editPlatforms.value = editPlatforms.value.filter(p => p !== key)
    delete selectedAccounts.value[key]
    delete schedules.value[key]
  } else {
    selectedAccounts.value[key] = []
    editPlatforms.value.push(key)
  }
}
function back() {
  router.push({ path: '/distribute', query: { tenantId: scopedTenant() } })
}
onMounted(async () => {
  await loadBase()
  if (isPlatformView.value && !scopeTenantId.value) return back()
  if (route.params.id) {
    try {
      const items = await distributeApi.items({ tenant_id: scopedTenant() }) as Row[]
      const row = items.find(i => i.id === itemId)
      if (!row || ['running','waiting'].includes(row.status)) throw new Error()
      if (row.targets.some(t => !isChannel(t.platform))) {
        try {
          await ElMessageBox.confirm('保存后将移除已隐藏平台的分发目标，历史记录仍会保留。', '重新选择平台')
        } catch { return back() }
      }
      populate(row)
    } catch { ElMessage.error('内容不存在或正在分发'); return back() }
  }
  ready.value = true
})
const editing = ref<Row | null>(null)
const editForm = ref<any>({ title: '', digest: '', body_html: '', body_format: 'md', tags: '' })
const editCover = ref<{ key: string; url: string } | null>(null)
const editImages = ref<{ key: string; url: string; name: string }[]>([])
const editPlatforms = ref<string[]>([])
const previewOpen = ref(false)
const previewHtml = ref('')
const previewLoading = ref(false)
async function openPreview() {
  previewOpen.value = true
  previewLoading.value = true
  try {
    const res: any = await distributeApi.preview({
      body_html: editForm.value.body_html || '', body_format: editForm.value.body_format,
    })
    previewHtml.value = res.html
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '预览生成失败')
  } finally { previewLoading.value = false }
}

function populate(row: Row) {
  targetsOnly.value = route.path.endsWith('/targets')
  channelsMode.value = row.targets.find(t => t.platform === 'tencent')?.mode === 'video' ? 'video' : 'image'
  videoKey.value = row.targets.find(t => t.platform === 'tencent' && t.video_key)?.video_key || ''
  editing.value = row
  editForm.value = {
    title: row.title, digest: row.digest, body_html: row.body_html,
    body_format: row.body_format || 'md', tags: (row.tags || []).join(', '),
  }
  editCover.value = row.cover_key ? { key: row.cover_key, url: row.cover_url || '' } : null
  editImages.value = (row.image_keys || []).map((k, i) => ({
    key: k, url: row.image_urls[i] || '', name: k.split('/').pop() || `图${i + 1}`,
  }))
  for (const target of row.targets) {
    const key = target.platform
    if (!isChannel(key)) continue
    const ids = selectedAccounts.value[key] ??= []
    ids.push(target.account_id)
    if (canSchedule(key) && target.publish_at) schedules.value[key] = target.publish_at
  }
  editPlatforms.value = Object.keys(selectedAccounts.value)
}

function collectEditTargets(): Target[] {
  const targets: Target[] = []
  for (const platform of editPlatforms.value) {
    const schedule = schedules.value[platform]
    for (const account_id of selectedAccounts.value[platform]) {
      const target: Target = { platform, account_id }
      if (platform === 'toutiao') target.mode = 'article'
      if (platform === 'tencent') {
        target.mode = channelsMode.value
        if (target.mode === 'video') target.video_key = videoKey.value
      }
      if (schedule) target.publish_at = schedule
      targets.push(target)
    }
  }
  return targets
}

// 选平台后按平台规则校验，返回错误文案或 null
function validateEdit(targets: Target[], title: string, tags: string[]): string | null {
  const platforms = new Set(targets.map((t) => t.platform))
  if (editImages.value.length > MAX_IMAGES) return '图片总数不能超过 35 张'
  if (tags.length > 10) return '话题最多 10 个'
  for (const p of editPlatforms.value) {
    if (!platforms.has(p)) return '请选择' + platformLabel(p) + '账号，或取消选择此平台'
    if (p === 'tencent') {
      if (channelsMode.value === 'video' && !videoKey.value) return '请上传 MP4 视频'
      if (channelsMode.value === 'image' && Array.from(title).length > 22) return '视频号图文标题最多 22 字'
      if (channelsMode.value === 'image' && (!editImages.value.length || editImages.value.length > 18))
        return '视频号图文请选择 1 至 18 张配图'
    }

  }
  for (const t of targets) {
    const account = accounts(t.platform).find(a => a.id === t.account_id)
    if (!account || (t.platform !== 'wechat' && (!account.cookie_set || account.cookie_status === 'invalid')))
      return platformLabel(t.platform) + '账号不可用，请先在平台配置中登录，或移除此账号'
  }
  if (platforms.has('wechat') && title.length > TITLE_LIMIT.wechat)
    return `微信公众号标题最多 ${TITLE_LIMIT.wechat} 字，当前 ${title.length} 字`
  for (const p of IMAGE_PLATFORMS) {
    if (!platforms.has(p)) continue
    const label = imagePlatformLabel(p)
    if (title.length > TITLE_LIMIT[p])
      return `${label}标题最多 ${TITLE_LIMIT[p]} 字，当前 ${title.length} 字（请缩短，或取消该平台）`
    if (!editImages.value.length) return `${label}至少需要一张图片（请上传图片，或取消该平台）`
    const maxTags = p === 'douyin' ? DOUYIN_MAX_TAGS : XHS_MAX_TAGS
    if (tags.length > maxTags) return `${label}话题最多 ${maxTags} 个`
  }
  for (const p of platforms) {
    if (!canSchedule(p)) continue
    const label = platformLabel(p)
    const schedule = schedules.value[p]
    if (schedule) {
      const t = new Date(schedule.replace(' ', 'T') + (p === 'tencent' ? '+08:00' : '')).getTime()
      const now = Date.now()
      if (Number.isNaN(t)) return '定时时间格式应为 YYYY-MM-DD HH:mm'
      if (t <= now + SCHEDULE_MIN_MS) return `${label}定时发布至少需要提前 2 小时`
      if (t > now + SCHEDULE_MAX_MS) return `${label}定时发布最多提前 14 天`
    }
  }
  return null
}

async function uploadVideo(options: any) {
  if (options.file.size > 100 * 1024 * 1024) return ElMessage.warning('视频不能超过 100 MB')
  uploading.value++
  try {
    const res = await socialApi.uploadVideo(options.file, scopedTenant())
    videoKey.value = res.key
    videoName.value = options.file.name
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '视频上传失败')
  } finally { uploading.value-- }
}

async function uploadEditorImages(files: File[], insert: (urls: string[]) => void) {
  uploading.value++
  try {
    if (canSocial() && editImages.value.length + files.length > imageLimit.value) return ElMessage.warning("最多上传 " + imageLimit.value + " 张图片")
    const urls: string[] = []
    for (const file of files) {
      const res = canSocial() ? await socialApi.uploadImage(file, scopedTenant()) : await wechatApi.uploadCover(file, scopedTenant())
      if (canSocial()) editImages.value.push({ key: res.key, url: res.url, name: file.name })
      urls.push(res.url)
    }
    insert(urls)
  } catch { ElMessage.error('正文图片上传失败') }
  finally { uploading.value-- }
}

async function uploadCoverRequest(options: any) {
  uploading.value++
  try {
    const res: any = await wechatApi.uploadCover(options.file, scopedTenant())
    editCover.value = { key: res.key, url: res.url }
    options.onSuccess(res)
    ElMessage.success('封面已上传')
  } catch (e: any) {
    options.onError(e)
    ElMessage.error(e.response?.data?.detail || '封面上传失败')
  } finally { uploading.value-- }
}

// 同一次选择的多张图片按照选择顺序入列，避免网络耗时改变首图。
let imageQueue: Promise<unknown> = Promise.resolve()
function uploadImageRequest(options: any) {
  uploading.value++
  const request = imageQueue.then(async () => {
    if (editImages.value.length >= imageLimit.value) {
      ElMessage.warning('最多上传 ' + imageLimit.value + ' 张图片')
      throw new Error('超过图片上限')
    }
    const res = await socialApi.uploadImage(options.file, scopedTenant())
    editImages.value.push({ key: res.key, url: res.url, name: options.file.name })
    return res
  }).finally(() => { uploading.value-- })
  imageQueue = request.catch((e: any) => {
    if (e.message !== '超过图片上限') ElMessage.error(e.response?.data?.detail || '图片上传失败')
  })
  return request
}
function removeEditImage(index: number) { editImages.value.splice(index, 1) }

async function uploadBodyFile(options: any) {
  const file: File = options.file
  try {
    const text = await file.text()
    const ext = (file.name.split('.').pop() || '').toLowerCase()
    editForm.value.body_format = ext === 'html' || ext === 'htm' ? 'html' : 'md'
    editForm.value.body_html = text
    options.onSuccess({})
    ElMessage.success(`已导入 ${file.name}，格式识别为 ${editForm.value.body_format.toUpperCase()}`)
  } catch (e: any) {
    options.onError(e)
    ElMessage.error('文件读取失败')
  }
}

async function saveContent() {
  if (!editForm.value.title.trim()) return ElMessage.warning('请填写标题')
  if (!editForm.value.body_html.trim()) return ElMessage.warning('请填写正文')
  const tags = (editForm.value.tags || '').split(/[,，\s]+/)
    .map((t: string) => t.replace(/^[#＃]+|[#＃]+$/g, '').trim()).filter(Boolean)
  const targets = collectEditTargets()
  const err = validateEdit(targets, editForm.value.title.trim(), tags)
  if (err) return ElMessage.warning(err)
  const payload = {
    title: editForm.value.title.trim(),
    body_html: editForm.value.body_html,
    body_format: editForm.value.body_format,
    digest: editForm.value.digest || null,
    cover_key: editCover.value?.key || null,
    image_keys: editImages.value.map((i) => i.key),
    tags,
    targets,
  }
  saving.value = true
  try {
    if (editing.value?.id) {
      await distributeApi.updateItem(editing.value.id, payload, scopedTenant())
      ElMessage.success('已保存')
    } else {
      await distributeApi.createItem(payload, scopedTenant())
      ElMessage.success(targets.length ? '内容已添加并选好平台' : '内容已添加，可稍后选择平台')
    }
    back()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  } finally { saving.value = false }
}

const limitTip = () =>
  `微信公众号标题 ≤${TITLE_LIMIT.wechat} 字；抖音标题 ≤${TITLE_LIMIT.douyin} 字且需至少 1 张图片、话题 ≤${DOUYIN_MAX_TAGS} 个。选择平台后按对应规则校验。`
</script>

<template>
  <div class="compose" v-loading="!ready">
    <header class="compose-header">
      <el-button circle :icon="ArrowLeft" aria-label="返回分发列表" @click="back" />
      <h2>{{ pageTitle }}</h2>
      <span v-if="company" class="company">{{ company }}</span>
      <div class="actions">
        <el-button @click="back">取消</el-button>
        <el-button type="primary" :disabled="!ready" :loading="saving || uploading > 0" @click="saveContent">保存内容</el-button>
      </div>
    </header>
    <el-alert v-if="editing?.last_result?.length" type="warning" :closable="false"
      title="修改后将生成待分发版本，已成功的账号也会重新参与分发。请核对目标账号。" />
    <div v-if="ready" class="compose-grid">
      <main class="sheet">
        <div class="section-heading">
          <h3>{{ targetsOnly ? '内容概览' : '内容编辑' }}</h3>
          <el-button v-if="targetsOnly" link type="primary" @click="targetsOnly = false">编辑正文</el-button>
        </div>
        <div v-if="targetsOnly" class="summary">
          <strong>{{ editForm.title }}</strong>
          <p v-if="editForm.digest">{{ editForm.digest }}</p>
          <el-button link type="primary" @click="openPreview">预览正文</el-button>
        </div>
        <el-form v-else label-position="top">
        <el-form-item label="标题" required>
          <el-input v-model="editForm.title" maxlength="200" show-word-limit placeholder="请输入标题">
            <template #suffix>
              <el-tooltip :content="limitTip()" placement="top" effect="dark">
                <el-icon class="tip-icon"><QuestionFilled /></el-icon>
              </el-tooltip>
            </template>
          </el-input>
        </el-form-item>
        <el-form-item label="摘要">
          <el-input v-model="editForm.digest" maxlength="120" show-word-limit placeholder="选填，用于公众号文章" />
        </el-form-item>
        <el-form-item label="正文" required>
          <div class="editor-wrap">
            <div class="editor-toolbar">
              <el-radio-group v-model="editForm.body_format" size="small">
                <el-radio-button value="md">Markdown</el-radio-button>
                <el-radio-button value="html">HTML</el-radio-button>
              </el-radio-group>
              <el-upload :http-request="uploadBodyFile" :show-file-list="false" accept=".md,.markdown,.html,.htm,.txt">
                <el-button size="small">上传文件</el-button>
              </el-upload>
              <el-button size="small" @click="openPreview">在线预览</el-button>
              <span class="hint">支持导入 .md / .html / .txt，按扩展名自动识别格式</span>
            </div>
            <MdEditor no-mermaid no-katex @onUploadImg="uploadEditorImages" v-if="editForm.body_format === 'md'" v-model="editForm.body_html" style="height: clamp(320px, 41vh, 520px)"
              :toolbars="['bold','italic','strikeThrough','title','-','quote','unorderedList','orderedList','link','image','table','-','revoke','next','=','preview','fullscreen']" />
            <el-input v-else v-model="editForm.body_html" type="textarea" :rows="16" placeholder="粘贴 HTML 正文" />
          </div>
        </el-form-item>

        </el-form>
        <template v-if="canSocial()">
          <div class="section-heading media-heading"><h3>共用配图</h3><span>{{ editImages.length }} / {{ imageLimit }}</span></div>
          <div class="image-grid">
            <div v-for="(item, index) in editImages" :key="item.key" class="image-item">
              <el-image :src="item.url" fit="cover" :preview-src-list="editImages.map(i => i.url)" :initial-index="index" preview-teleported />
              <button class="remove" type="button" aria-label="移除图片" @click="removeEditImage(index)">×</button>
            </div>
            <el-upload :http-request="uploadImageRequest" :show-file-list="false" multiple accept=".jpg,.jpeg,.png,.webp,.bmp">
              <div class="add-picture"><el-icon :size="21"><Plus /></el-icon>上传图片</div>
            </el-upload>
          </div>
          <p class="hint">{{ imageHint }}正文中上传的图片会自动加入。</p>
          <label class="field-label">话题</label>
          <el-input v-model="editForm.tags" placeholder="用逗号或空格分隔多个话题" />
        </template>
      </main>
      <aside class="sheet destinations">
        <div class="section-heading">
          <h3>选择平台</h3>
          <span>已选 {{ editPlatforms.length }} 个平台 · {{ selectedCount }} 个账号</span>
        </div>
        <section v-for="opt in channels" :key="opt.key" class="channel" :class="{ chosen: editPlatforms.includes(opt.key) }">
          <button type="button" class="channel-button" :aria-pressed="editPlatforms.includes(opt.key)"
            :disabled="opt.key !== 'wechat' && !canSocial()" @click="togglePlatform(opt.key)">
            <el-icon class="mark" :class="opt.key" :size="19"><component :is="icons[opt.key]" /></el-icon>
            <span class="channel-name">{{ opt.label }}<small>{{ imageConsumers.includes(opt) ? '共用配图 · ' + editImages.length + ' 张' : opt.desc }}</small></span>
            <span class="check"><el-icon v-if="editPlatforms.includes(opt.key)"><Check /></el-icon></span>
          </button>
          <div v-if="editPlatforms.includes(opt.key)" class="channel-settings">
            <div v-if="opt.key === 'tencent'" class="mode-switch">
              <button type="button" :aria-pressed="channelsMode === 'image'" @click="channelsMode = 'image'"><el-icon><Picture /></el-icon>图文</button>
              <button type="button" :aria-pressed="channelsMode === 'video'" @click="channelsMode = 'video'"><el-icon><VideoCamera /></el-icon>视频</button>
            </div>
            <div class="setting-row">
              <label :for="'account-' + opt.key">目标账号</label>
              <el-select-v2 :id="'account-' + opt.key" v-model="selectedAccounts[opt.key]"
                :options="accountOptions[opt.key]" multiple filterable clearable :reserve-keyword="false"
                collapse-tags collapse-tags-tooltip :max-collapse-tags="1" :height="238"
                placeholder="搜索并选择账号" no-match-text="没有匹配的账号" no-data-text="请先在平台配置添加账号" />
            </div>
            <p v-if="opt.key === 'toutiao'" class="article-hint">正文插图保留原位，其他配图和话题自动加到文末。已有话题不会重复添加。</p>
            <div v-if="canSchedule(opt.key)" class="setting-row">
              <el-tooltip content="可选 2 小时至 14 天后，同一平台的账号共用此时间。留空立即发布。" placement="top">
                <label :for="'schedule-' + opt.key">定时发布</label>
              </el-tooltip>
              <el-date-picker :id="'schedule-' + opt.key" v-model="schedules[opt.key]" type="datetime" clearable
                 :placeholder="opt.key === 'tencent' ? '北京时间，留空立即发布' : '留空则立即发布'" format="YYYY-MM-DD HH:mm" value-format="YYYY-MM-DD HH:mm"
                :disabled-date="(day: Date) => disabledScheduleDate(day, opt.key)" />
            </div>
            <div v-if="opt.key === 'tencent' && channelsMode === 'video'" class="media-row">
              <el-upload :http-request="uploadVideo" :show-file-list="false" accept=".mp4">
                <el-button :icon="Upload" size="small">{{ videoKey ? '更换视频' : '上传视频' }}</el-button>
              </el-upload>
              <span>{{ videoName || (videoKey ? '已上传 MP4' : 'MP4，最大 100 MB') }}</span>
            </div>
            <div v-if="opt.key === 'wechat'" class="media-row">
              <el-upload :http-request="uploadCoverRequest" :show-file-list="false" accept=".jpg,.jpeg,.png,.bmp">
                <el-button size="small">{{ editCover ? '更换封面' : '上传封面' }}</el-button>
              </el-upload>
              <template v-if="editCover">
                <el-image :src="editCover.url" fit="cover" style="width:48px;height:48px" />
                <el-button link type="danger" @click="editCover = null">移除</el-button>
              </template>
              <span v-else>留空时使用首图</span>
            </div>
          </div>
        </section>
        <p class="hint save-note">可以先保存内容，稍后回到列表选择账号并分发。</p>
      </aside>
    </div>
    <!-- 正文预览 -->
    <el-dialog v-model="previewOpen" title="正文预览（渲染后样式）" width="860px" top="4vh">
      <iframe sandbox="" v-loading="previewLoading" :srcdoc="previewHtml" class="preview-frame" />
      <template #footer><el-button @click="previewOpen = false">关闭</el-button></template>
    </el-dialog>


  </div>
</template>
<style scoped>
.compose { max-width: 1560px; margin: 0 auto; color: #17263e; min-height: 200px; }
.compose-header, .section-heading, .media-row, .editor-toolbar, .image-grid { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
.compose-header { position:sticky; top:-16px; z-index:9; margin:-10px 0 8px; padding:10px 0; background:#f5f7fa; }
h2, h3 { margin: 0; font-size:20px; font-weight:600; }
h3 { font-size:16px; }
.company { padding-left:12px; border-left:1px solid #dae1ec; color:#63738b; font-size:14px; }
.actions { margin-left:auto; }
.compose-grid { display:grid; grid-template-columns:minmax(0,1fr) clamp(340px,32%,440px); gap:18px; align-items:start; margin-top:14px; }
.sheet { padding:22px; background:#fff; border:1px solid #e2e8f0; border-radius:12px; min-width:0; }
.section-heading { justify-content:space-between; margin-bottom:20px; font-size:12px; color:#64748b; }
.section-heading h3 { color:#152338; }
.editor-wrap { width:100%; min-width:0; }
.editor-toolbar { margin-bottom:10px; gap:8px; }
.editor-toolbar .hint { display:none; }
.hint, .media-row { font-size:12px; line-height:1.65; color:#687990; margin:10px 0 0; overflow-wrap:anywhere; }
.tip-icon { cursor:help; }
.summary { overflow-wrap:anywhere; padding:16px; background:#f7f9fc; border-radius:8px; line-height:1.7; }
.summary strong { display:block; margin-bottom:6px; }
.media-heading { margin:20px 0 12px; }
.image-item { position:relative; }
.image-item .el-image, .add-picture { display:flex; width:86px; height:86px; border-radius:8px; box-sizing:border-box; }
.add-picture { flex-direction:column; align-items:center; justify-content:center; gap:6px; font-size:12px; border:1px dashed #b5c3d7; background:#f8fafe; color:#526782; }
:where(button:not(.el-button)) { font:inherit; color:inherit; background:none; border:none; cursor:pointer; }
button:not(.el-button):disabled { opacity:.55; cursor:not-allowed; }
.remove { position:absolute; top:3px; right:3px; background:#132035b3; color:white; height:20px; width:20px; border-radius:50%; }
.field-label { font-size:13px; color:#42536c; display:block; margin:18px 0 9px; }
.channel { border:1px solid #e1e7ef; border-radius:10px; margin-bottom:12px; }
.channel:hover { border-color:#9eb9ef; }
.channel.chosen { border-color:#5888ed; background:#f6f9ff; }
.channel-button { display:flex; align-items:center; text-align:left; width:100%; gap:12px; padding:14px; font-size:14px; font-weight:600; }
.channel-name small { display:block; font-size:12px; color:#6c7c94; margin-top:5px; font-weight:400; }
.mark { width:36px; height:36px; border-radius:10px; }
.wechat { color:#079b5b; background:#e4f8ef; }
.douyin { color:#202c40; background:#edf0f5; }
.tencent { color:#db7117; background:#fff1e3; }
.toutiao { color: #cb3926; background: #fff0eb; }
.xiaohongshu { color:#e52f4c; background:#ffebef; }
.check { margin-left:auto; display:grid; place-items:center; width:17px; height:17px; border:1px solid #c2cede; border-radius:5px; background:white; }
.chosen .check { background:#2864ea; border-color:#2864ea; color:white; }
.article-hint { margin: 10px 0 0; color: #53647a; font-size: 12px; line-height: 1.65; }
.channel-settings { padding:0 14px 15px; }
.mode-switch { display:flex; gap:4px; background:#e9eff9; border-radius:7px; padding:3px; margin-bottom:14px; }
.mode-switch button { display:inline-flex; align-items:center; justify-content:center; gap:6px; border-radius:6px; padding:7px 10px; font-size:13px; }
.mode-switch button { flex:1; color:#54637b; }
.mode-switch [aria-pressed=true] { background:white; color:#225edc; font-weight:600; box-shadow:0 1px 4px #12244812; }
.setting-row { display:grid; grid-template-columns: auto minmax(0, 1fr); gap:12px; align-items:center; }
.setting-row + .setting-row { margin-top:10px; }
.setting-row label { color:#42536c; font-size:13px; }
.setting-row :deep(.el-date-editor.el-input), .setting-row :deep(.el-select-v2) { width:100%; min-width:0; }
.setting-row :deep(.el-select-v2__wrapper) { min-width:0; }
.save-note { margin-top:18px; }
.preview-frame { width:100%; height:68vh; border:1px solid #e5e7eb; background:white; }
@media(max-width:1060px) { .compose-grid { grid-template-columns:minmax(0,1fr); } .sheet { padding:16px; } }
</style>
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import Vditor from 'vditor'
import 'vditor/dist/index.css'
import http, { articleApi } from '../api'

const props = defineProps<{ articleId?: string; scopeTenantId?: number | null }>()
const emit = defineEmits<{ done: []; cancel: [] }>()
const tenantId = props.scopeTenantId || undefined
const id = ref(Number(props.articleId) || undefined)
const now = new Date()
const localTime = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 19)
const form = ref({
  title: '', category: '品牌动态', summary: '', cover_key: '', layout_key: 'standard',
  publish_date: localTime, slug: '', status: 1,
})
const layouts = [
  { value: 'standard', label: '标准资讯', text: '## 导语\n\n## 正文\n\n## 要点\n' },
  { value: 'brand-update', label: '品牌动态', text: '## 背景\n\n## 事实陈述\n\n## 数据与门店信息\n\n## 引述\n' },
  { value: 'event-notice', label: '活动通知', text: '## 时间地点\n\n## 活动内容\n\n## 参与方式\n\n## 注意事项\n' },
]
const host = ref<HTMLElement>()
const frame = ref<HTMLIFrameElement>()
const viewport = ref<HTMLElement>()
const scale = ref(1)
const frameStyle = computed(() => mode.value === '正文' ? {} : {
  width: '1280px', height: (100 / scale.value) + '%', transform: 'scale(' + scale.value + ')',
})
let observer: ResizeObserver | undefined
const preview = ref('')
const editMode = ref('wysiwyg')

// 复用 Vditor 的源码编辑模式和选区处理，右栏始终显示官网渲染结果。
function changeMode(next: string | number | boolean | undefined) {
  if (!editor || !ready.value || (next !== 'sv' && next !== 'wysiwyg')) return
  const button = host.value?.querySelector<HTMLButtonElement>(`button[data-mode="${next}"]`)
  if (!button) return
  button.dispatchEvent(new Event(navigator.userAgent.includes('iPhone') ? 'touchstart' : 'click', { cancelable: true }))
  editMode.value = editor.getCurrentMode()
  body.value = value()
}

const mode = ref('正文')
const loading = ref(true)
const saving = ref(false)
const uploads = ref(0)
const failed = ref('')
const previewError = ref('')
const ready = computed(() => !loading.value && !failed.value && !uploads.value && !saving.value)
const cover = ref('')
const body = ref('')
const pending = ref(false)
const uploadedImages = new Map<string, string>()
const automaticCover = ref(!id.value)

function removeCover() {
  automaticCover.value = false
  form.value.cover_key = ''
  cover.value = ''
}

// 只从本次上传的正文图片中选择，手动更换或移除后不再自动覆盖。
watch(body, md => {
  if (!automaticCover.value) return
  const first = Array.from(md.matchAll(/!\[[^\]]*\]\(<?([^\s)>]+)/g), match => match[1])
    .find(url => uploadedImages.has(url))
  form.value.cover_key = first ? uploadedImages.get(first)! : ''
  cover.value = first || ''
}, { flush: 'sync' })

const imageMap = new Map<string, string>()
let editor: Vditor | null = null
let timer: ReturnType<typeof setTimeout>
let sequence = 0
let scrollTop = 0
let initial = ''
let initialBody = ''
let disposed = false

function value() {
  let md = editor?.getValue().trim() ?? ''
  for (const [url, src] of imageMap) md = md.replaceAll(url, src)
  return md
}

function snapshot() {
  return JSON.stringify([form.value, value()])
}

onBeforeRouteLeave(async () => {
  if (saving.value || uploads.value) return false
  if (!initial || snapshot() === initial) return true
  return ElMessageBox.confirm('离开后将丢失未保存的修改。', '离开编辑页', {
    confirmButtonText: '离开', cancelButtonText: '继续编辑',
  }).then(() => true, () => false)
})

function applyLayout(key: string) {
  const current = value()
  if (!current || layouts.some(item => item.text.trim() === current)) {
    editor?.setValue(layouts.find(item => item.value === key)!.text)
    body.value = value()
  }
  form.value.layout_key = key
}

const accept = 'image/jpeg,image/png,image/webp,image/gif'
async function upload(file: File) {
  if (!accept.split(',').includes(file.type) || file.size > 8 * 1024 * 1024) {
    throw new Error('请选择 8 MB 以内的 JPG、PNG、WebP 或 GIF 图片')
  }
  const data = new FormData()
  data.append('file', file)
  return http.post<any, { key: string; url: string }>('/site/upload', data, { params: { tenant_id: tenantId } })
}

function errorText(error: any) {
  const detail = error.response?.data?.detail
  return typeof detail === 'string' ? detail : error.message || '请求失败，请重试'
}

async function uploadCover({ file }: { file: File }) {
  uploads.value++
  try {
    const result = await upload(file)
    automaticCover.value = false
    form.value.cover_key = result.key
    cover.value = result.url
  } catch (error) { ElMessage.error(errorText(error)) }
  finally { uploads.value-- }
}

async function insertImages(files: File[], fragment?: HTMLElement) {
  if (!editor || !files.length || uploads.value) return
  if (files.some(file => !file)) return ElMessage.warning('没有读取到图片，请重新选择')
  const selection = window.getSelection()
  const range = selection?.rangeCount ? selection.getRangeAt(0).cloneRange() : null
  uploads.value++
  editor.disabled()
  try {
    const results = await Promise.all(files.map(upload))
    if (!editor) return
    editor.enable()
    editor.focus()
    if (selection && range && host.value?.contains(range.startContainer)) {
      selection.removeAllRanges()
      selection.addRange(range)
    }
    for (const image of results) uploadedImages.set(image.url, image.key)
    let markdown = results.map(({ url }) => '![](' + url + ')').join('\n\n')
    if (fragment) {
      const images = fragment.querySelectorAll('img[data-paste-index]')
      images.forEach(img => img.setAttribute('src', results[Number(img.getAttribute('data-paste-index'))].url))
      markdown = editor.html2md(fragment.innerHTML)
    }
    editor.insertMD(markdown)
    body.value = value()
  } catch (error) { ElMessage.error(errorText(error)) }
  finally {
    editor?.enable()
    uploads.value--
  }
}

// 富文本剪贴板可能同时带有 HTML 和本地文件。先上传本地图，再交给 Vditor 转换排版。
function paste(event: ClipboardEvent) {
  const data = event.clipboardData
  // 源码模式用原生文本粘贴，避免剪贴板里的 HTML 把 Markdown 再转换一次。
  if (editor?.getCurrentMode() === 'sv' && data?.getData('text/plain') && !data.files.length) {
    event.stopPropagation()
    return
  }
  const html = data?.getData('text/html')
  if (!data || !html) return
  const fragment = new DOMParser().parseFromString(html, 'text/html').body
  const files = Array.from(data.files).filter(file => file.type.startsWith('image/'))
  const images = Array.from(fragment.querySelectorAll('img'))
  const local = images.filter(img => /^(data:|file:|blob:|cid:|$)/i.test(img.getAttribute('src') || ''))
  if (!local.length && !(files.length && images.length === 1)) return
  event.preventDefault()
  event.stopPropagation()
  const targets = local.length ? local : images
  const sources = targets.map(async (img, i) => {
    img.setAttribute('data-paste-index', String(i))
    if (files[i]) return files[i]
    if (!img.src.startsWith('data:image/')) throw new Error('无法读取本地图片，请粘贴截图或使用上传按钮')
    const blob = await (await fetch(img.src)).blob()
    return new File([blob], 'paste', { type: blob.type })
  })
  Promise.all(sources).then(items => insertImages(items, fragment)).catch(error => ElMessage.error(errorText(error)))
}

onMounted(async () => {
  try {
    observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width) scale.value = Math.min(1, entry.contentRect.width / 1280)
    })
    if (viewport.value) observer.observe(viewport.value)
    let md = ''
    if (id.value) {
      const item = await articleApi.get(id.value, tenantId)
      for (const key of Object.keys(form.value) as (keyof typeof form.value)[]) {
        Object.assign(form.value, { [key]: item[key] ?? form.value[key] })
      }
      automaticCover.value = item.status === 1 && item.cover_key == null
      cover.value = item.cover_url || ''
      md = item.body_md || ''
      for (const [src, url] of Object.entries<string>(item.editor_images || {})) {
        imageMap.set(url, src)
        md = md.replaceAll('](' + src + ')', '](' + url + ')')
      }
      if (item.source === 'site' && !md) throw new Error('官网正文读取失败，请检查源文件')
    }
    if (disposed || !host.value) return
    editor = new Vditor(host.value, {
      mode: 'wysiwyg', preview: { mode: 'editor' }, height: '100%', minHeight: 0, lang: 'zh_CN', cdn: '/vditor',
      placeholder: '在这里撰写正文，或粘贴文字和图片…', cache: { enable: false }, value: md,
      toolbar: ['undo', 'redo', '|', 'headings', 'bold', 'italic', 'strike', '|',
        'list', 'ordered-list', 'quote', '|', 'link', 'table', 'upload', 'fullscreen', 'edit-mode'],
      upload: { accept, multiple: true, handler: (files): Promise<null> => insertImages(files).then(() => null) },
      after: () => {
        if (disposed) return
        initialBody = body.value = value()
        initial = snapshot()
        loading.value = false
        schedule()
      },
      input: () => { if (editor) editMode.value = editor.getCurrentMode(); body.value = value() },
    })
  } catch (error) {
    failed.value = errorText(error)
    loading.value = false
  }
})

function schedule() {
  clearTimeout(timer)
  sequence++
  pending.value = false
  previewError.value = ''
  if (!body.value) {
    preview.value = ''
    return
  }
  timer = setTimeout(refresh, 320)
}
watch([form, body], schedule, { deep: true })

function fields() {
  const { title, category, publish_date, cover_key, summary, layout_key } = form.value
  return { title: title.trim(), category: category.trim() || '品牌动态', publish_date,
    cover_key: cover_key || (automaticCover.value ? null : ''), summary: summary.trim() || '', layout_key }
}

async function refresh() {
  clearTimeout(timer)
  if (!body.value) return
  const seq = ++sequence
  pending.value = true
  try {
    const result = await articleApi.preview({
      ...fields(), title: fields().title || '未命名资讯', body_md: body.value, slug: form.value.slug,
      ...((id.value && initialBody === body.value) ? { article_id: id.value } : {}),
    }, tenantId)
    if (seq !== sequence) return
    scrollTop = frame.value?.contentWindow?.scrollY || 0
    preview.value = result.html
    previewError.value = ''
  } catch (error) {
    if (seq === sequence) previewError.value = errorText(error)
  } finally { if (seq === sequence) pending.value = false }
}

function displayPreview(reset = false) {
  const doc = frame.value?.contentDocument
  if (!doc?.body) return
  doc.body.classList.toggle('body-preview', mode.value === '正文')
  doc.querySelectorAll('a').forEach(link => link.removeAttribute('href'))
  frame.value?.contentWindow?.scrollTo(0, reset ? 0 : scrollTop)
}

async function save(publish: boolean) {
  if (!ready.value) return
  body.value = value()
  if (!fields().title || !body.value) return ElMessage.warning('请填写标题和正文')
  saving.value = true
  editor?.disabled()
  try {
    const data = { ...fields(), body_md: body.value }
    if (id.value) {
      const unchanged = form.value.status !== 1 && initialBody === body.value
      await articleApi.update(id.value, unchanged ? fields() : data, tenantId)
    } else {
      const created = await articleApi.create(data, tenantId)
      id.value = created.id
      form.value.slug = created.slug
    }
    initial = snapshot()
    initialBody = body.value
    if (publish && id.value) {
      const result = await articleApi.publish(id.value, tenantId)
      ElMessage.success(result.sync_message || '发布成功')
    } else ElMessage.success(form.value.status === 1 ? '草稿已保存' : form.value.status === 4 ? '已保存至后台归档' : '已保存至官网源文件')
    saving.value = false
    emit('done')
  } catch (error) { ElMessage.error(errorText(error)) }
  finally {
    saving.value = false
    editor?.enable()
  }
}

onBeforeUnmount(() => {
  disposed = true
  observer?.disconnect()
  clearTimeout(timer)
  sequence++
  if (!loading.value) editor?.destroy()
  editor = null
})
</script>

<template>
  <section class="studio" v-loading="loading">
    <header class="actions">
      <el-button text :disabled="saving" @click="emit('cancel')"><el-icon><ArrowLeft /></el-icon>列表</el-button>
      <h2>{{ id ? '编辑资讯' : '新建资讯' }}</h2>
      <span v-if="uploads" class="status">正在上传图片…</span>
      <div class="buttons">
        <el-button :disabled="!ready" @click="save(false)">{{ form.status === 1 ? '存草稿' : form.status === 4 ? '保存归档' : '保存源文件' }}</el-button>
        <el-button type="primary" :disabled="!ready" :loading="saving" @click="save(true)">
          {{ form.status === 4 ? '重新上架' : form.status === 3 ? '更新并同步' : '发布并同步' }}
        </el-button>
      </div>
    </header>
    <el-alert v-if="failed" :title="failed" type="error" :closable="false" />
    <el-form class="details" :disabled="saving" label-position="left">
      <el-input v-model="form.title" class="headline" placeholder="请输入资讯标题" aria-label="资讯标题" maxlength="255" />
      <el-input v-model="form.category" aria-label="分类" placeholder="分类" maxlength="32" />
      <el-date-picker v-model="form.publish_date" type="datetime" :clearable="false" value-format="YYYY-MM-DDTHH:mm:ss" format="YYYY-MM-DD HH:mm" aria-label="发布日期" />
      <el-input v-model="form.summary" placeholder="摘要（选填，默认从正文提取）" aria-label="摘要" maxlength="500" />
      <el-select :model-value="form.layout_key" aria-label="排版模板" @change="applyLayout">
        <el-option v-for="item in layouts" :key="item.value" :label="item.label" :value="item.value" />
      </el-select>
      <div class="cover">
        <img v-if="cover" :src="cover" alt="列表封面" :title="automaticCover ? '已用正文首图作为列表封面' : '列表封面'" />
        <el-upload :show-file-list="false" :http-request="uploadCover" :accept="accept" :disabled="!ready">
          <el-button link type="primary">{{ form.cover_key ? '更换封面' : '上传列表封面' }}</el-button>
        </el-upload>
        <el-button v-if="form.cover_key" link @click="removeCover">移除</el-button>
      </div>
    </el-form>
    <div class="split">
      <section class="pane">
        <header>
          <el-radio-group :model-value="editMode" :disabled="!ready" size="small" aria-label="正文编辑模式" @change="changeMode">
            <el-radio-button value="wysiwyg">富文本</el-radio-button>
            <el-radio-button value="sv">Markdown</el-radio-button>
          </el-radio-group>
          <el-popover trigger="click" placement="bottom-end" :width="302">
            <template #reference>
              <el-button link type="primary" size="small">自动排版示例</el-button>
            </template>
            <div class="format-guide">
              <strong>章节标题</strong>
              <div>## 01 换届盛会<br>## 02 渠道共建，战略签约<br>### 现场互动</div>
              <strong>有序列表</strong>
              <div>1. 先尝一口原汤<br>2. 拌匀辣子再吃面</div>
              <strong>常见问题</strong>
              <div>## 常见问题<br><br>Q：可以不加辣吗？<br>A：可以，点单时告诉店员即可。</div>
              <small>粘贴 Markdown 原文请先切换到 Markdown。问答分行写，也可用“问：”和“答：”。本地图片请直接粘贴或上传。</small>
            </div>
          </el-popover>
        </header>
        <div class="writing" @paste.capture="paste"><div ref="host"></div></div>
      </section>
      <section class="pane">
        <header>官网预览
          <div class="modes">
            <el-radio-group v-model="mode" size="small" @change="displayPreview(true)">
              <el-radio-button value="正文">正文</el-radio-button>
              <el-radio-button value="整页">整页</el-radio-button>
            </el-radio-group>
            <el-button link :loading="pending" aria-label="刷新预览" @click="refresh"><el-icon><Refresh /></el-icon></el-button>
          </div>
        </header>
        <div ref="viewport" class="viewport">
          <el-alert v-if="previewError" :title="previewError" type="error" :closable="false" />
          <iframe v-else-if="preview" ref="frame" :style="frameStyle" :srcdoc="preview" sandbox="allow-same-origin" referrerpolicy="no-referrer"
          title="官网样式预览" @load="displayPreview()" />
          <div v-else class="empty">输入正文后，官网预览会自动更新</div>
        </div>
      </section>
    </div>
  </section>
</template>

<style scoped>
.studio { height: 100%; min-height: 510px; display: flex; flex-direction: column; gap: 12px; color: #233249; }
.actions, .buttons, .cover, .pane > header, .modes { display: flex; align-items: center; gap: 10px; }
.actions h2 { font-size: 19px; margin: 0; }
.buttons { margin-left: auto; }
.buttons .el-button { margin: 0; }
.details { display: grid; grid-template-columns: minmax(0,1fr) 145px 195px; gap: 10px 12px; padding: 14px; }
.details, .pane { border: 1px solid #dfe5ee; background: white; border-radius: 8px; }
.details :deep(.el-date-editor) { width: 100%; }
.headline :deep(input) { font-size: 16px; font-weight: 600; }
.cover img { width: 44px; height: 30px; object-fit: cover; border-radius: 4px; }
.split { flex: 1; min-height: 0; display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); grid-template-rows: minmax(0,1fr); gap: 14px; }
.pane { min-width: 0; min-height: 0; overflow: hidden; display: flex; flex-direction: column; }
.pane > header { flex: 0 0 44px; justify-content: space-between; padding: 0 15px; background: #fafbfd; border-bottom: 1px solid #e5eaf1; font-size: 14px; font-weight: 600; }
.format-guide { line-height: 1.65; color: #526077; }
.format-guide strong { color: #233249; }
.format-guide div { padding: 5px 10px; margin: 4px 0 10px; background: #f5f7fa; border-radius: 4px; }
.format-guide small { display: block; color: #63718a; }
.status, .empty { font-size: 13px; font-weight: 400; color: #738196; }
.viewport { position: relative; overflow: hidden; }
.empty { display: grid; place-items: center; height: 100%; }
iframe { position: absolute; inset: 0; border: none; width: 100%; height: 100%; transform-origin: top left; }
.writing, .viewport { min-height: 0; flex: 1; width: 100%; border: none; }
.writing :deep(.vditor) { border: 0; }
.writing :deep(.vditor-toolbar) { padding: 0 6px !important; flex-wrap: wrap; }
.writing :deep(.vditor-toolbar__item:has([data-type="edit-mode"])) { display:none }
.writing :deep(textarea.vditor-sv) { padding: 16px 20px !important; font: 15px/1.8 ui-monospace, monospace; }
.writing :deep(.vditor-content) { min-height: 0; }
.writing :deep(.vditor-wysiwyg > pre.vditor-reset) { padding: 18px 30px !important; }
.writing :deep(.vditor-reset img) { max-width: 100%; height: auto; }
@media (max-width: 850px) {
  .studio { height: auto; }
  .details { grid-template-columns: 1fr 1fr; }
  .headline { grid-column: 1 / -1; }
  .split { grid-template-columns: 1fr; grid-template-rows: repeat(2, 65vh); }
  .actions { flex-wrap: wrap; }
  .status { display: none; }
}
</style>

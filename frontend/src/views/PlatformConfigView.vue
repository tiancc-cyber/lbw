<script setup lang="ts">
import { useRoute } from 'vue-router'
import { computed, onMounted, ref, watch } from 'vue'
import { platformApi } from '../api'
import { isPlatformView } from '../store/session'
import WechatAccountView from './WechatAccountView.vue'
import DouyinAccountView from './DouyinAccountView.vue'
import SocialAccountView from './SocialAccountView.vue'

import { channels, isChannel } from '../channels'
import { ChatDotRound, Headset, VideoCamera, Document, Reading } from '@element-plus/icons-vue'

const icons = { wechat: ChatDotRound, douyin: Headset, tencent: VideoCamera, xiaohongshu: Reading, toutiao: Document }
const route = useRoute()
const active = ref<string>('wechat')
const tenants = ref<any[]>([])
const loadingTenants = ref(isPlatformView.value)
const scopeTenantId = ref<number | null>(null)

const activePlat = computed(() => channels.find(p => p.key === active.value))

function selectNotice() {
  if (route.path !== '/platform-config') return
  const tenant = Number(route.query.tenantId)
  if (isPlatformView.value && tenants.value.some(t => t.id === tenant)) scopeTenantId.value = tenant
  const platform = String(route.query.platform || '')
  if (platform) active.value = isChannel(platform) ? platform : 'wechat'
}
watch(() => route.fullPath, selectNotice)
onMounted(async () => {
  selectNotice()
  if (!isPlatformView.value) return
  try {
    tenants.value = await platformApi.tenants() as any[]
    selectNotice()
    if (!scopeTenantId.value && tenants.value.length) scopeTenantId.value = tenants.value[0].id
  } catch {
    tenants.value = []
  } finally { loadingTenants.value = false }
})
</script>

<template>
  <div class="platform-config">
    <header class="config-header">
      <h2>平台配置</h2>
      <el-select v-if="isPlatformView" v-model="scopeTenantId" style="width:150px" placeholder="选择平台">
        <el-option v-for="t in tenants" :key="t.id" :label="t.name" :value="t.id" />
      </el-select>
    </header>
    <section class="account-panel">
      <el-tabs v-model="active" class="channel-tabs">
        <el-tab-pane v-for="p in channels" :key="p.key" :name="p.key">
          <template #label>
            <el-icon class="mark" :class="p.key" :size="17" aria-hidden="true"><component :is="icons[p.key]" /></el-icon>
            {{ p.label }}
          </template>
        </el-tab-pane>
      </el-tabs>
      <div class="account-body">
        <el-skeleton v-if="loadingTenants" :rows="2" animated />
        <el-alert v-else-if="isPlatformView && !scopeTenantId" type="warning" :closable="false" title="暂无可选平台，请检查平台配置或刷新页面。" />
        <WechatAccountView v-else-if="active === 'wechat'" :key="scopeTenantId || 0" :embedded="true" :scoped-tenant-id="scopeTenantId" />
        <DouyinAccountView
          v-else-if="active === 'douyin'"
          :key="scopeTenantId || 0"
          :embedded="true"
          :scoped-tenant-id="scopeTenantId"
        />
        <SocialAccountView
          v-else-if="activePlat && activePlat.kind !== 'draft'"
          :key="active + String(scopeTenantId)"
          :platform="activePlat.key"
          :platform-label="activePlat.label"
          :kind="activePlat.kind"
          :embedded="true"
          :scoped-tenant-id="scopeTenantId"
        />
        <el-alert v-else type="warning" :closable="false" show-icon title="当前账号无权配置该平台，请联系平台管理员" />
      </div>
    </section>
  </div>
</template>

<style scoped>
.config-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.config-header h2 { font-size: 20px; font-weight: 600; margin: 0; color: #152238; }
.account-panel { border-radius: 10px; background: white; border: 1px solid #e3e8f0; overflow: hidden; }
.channel-tabs { padding: 0 22px; border-bottom: 1px solid #e8edf3; }
.channel-tabs :deep(.el-tabs__header) { margin: 0; }
.channel-tabs :deep(.el-tabs__nav-wrap::after), .channel-tabs :deep(.el-tabs__content) { display: none; }
.channel-tabs :deep(.el-tabs__item) { height: 60px; font-weight: 500; gap: 9px; }
.channel-tabs :deep(.el-tabs__item.is-active) { font-weight: 600; }
.channel-tabs :deep(.el-tabs__active-bar) { height: 3px; border-radius: 3px; }
.mark { width: 28px; height: 28px; border-radius: 8px; }
.wechat { color: #079b5b; background: #e4f8ef; }
.douyin { color: #202c40; background: #edf0f5; }
.tencent { color: #db7117; background: #fff1e3; }
.toutiao { color: #cb3926; background: #fff0eb; }
.xiaohongshu { color: #e52f4c; background: #ffebef; }
.account-body { padding: 20px 22px 24px; }
.account-body :deep(.toolbar) { align-items: center; flex-wrap: wrap; margin-bottom: 18px; gap: 10px; }
.account-body :deep(.account-hint) { font-size: 13px; line-height: 1.65; color: #52657e; margin: 0; }
.account-body :deep(.toolbar-actions .el-button + .el-button) { margin-left: 0; }
.account-body :deep(.toolbar-actions .el-icon) { margin-right: 5px; }
.account-body :deep(.el-table) { --el-table-header-bg-color: #f6f8fb; --el-table-header-text-color: #53647a; }
.account-body :deep(.el-table__empty-block) { min-height: 155px; }
@media(max-width: 760px) {
  .channel-tabs { padding: 0 12px; }
  .account-body { padding: 16px 12px; }
  .channel-tabs :deep(.el-tabs__item) { height: 50px; }
}
</style>

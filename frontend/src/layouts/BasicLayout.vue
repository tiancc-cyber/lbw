<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import VerificationCenter from '../components/VerificationCenter.vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import * as Icons from '@element-plus/icons-vue'
import { authApi, platformApi } from '../api'
import { setActiveBranding, applyPrimaryColor, type Branding } from '../utils/theme'
import {
  session, isSuperAdmin, isPlatformView, tenantRole, currentRoleLabel, tenantName, canWriteContent, applyLoginResult,
  enterTenantView, exitTenantView, clearSession,
} from '../store/session'

const route = useRoute()
const router = useRouter()

const collapsed = ref(false)
const tenantOptions = ref<any[]>([])
const branding = ref<Branding>({ platform_name: '内容运营平台', logo_url: '', primary_color: '#2563eb' })

// 依据当前视角选用平台品牌或客户品牌，并立即应用主题色
function syncBranding(me: any) {
  const chosen = isPlatformView.value
    ? (me?.platform_branding || me?.branding)
    : (me?.tenant_branding || me?.branding)
  if (chosen) {
    branding.value = chosen
    setActiveBranding(chosen)
  }
}

async function loadBranding() {
  try {
    const me = await authApi.me()
    if (me.tenant_id !== session.tenantId) return
    tenantName.value = me.tenant_name || me.tenant_branding?.platform_name || session.viewingTenantName
    tenantRole.value = me.tenant_role
    syncBranding(me)
  } catch { /* 忽略 */ }
}

onMounted(async () => {
  tenantRole.value = ''
  applyPrimaryColor(branding.value.primary_color)
  if (isSuperAdmin.value) {
    try { tenantOptions.value = await platformApi.tenants() as any[] } catch { /* 忽略 */ }
  }
  await loadBranding()
})

// ---- 菜单：从路由表派生，按 group 分组 ----
const menuRoutes = computed(() => router.options.routes
  .find((r) => r.path === '/')
  ?.children?.filter((r) => {
    if (r.meta?.hidden) return false
    if (r.meta?.superOnly) return isPlatformView.value
    if (r.meta?.tenantOnly) return !isPlatformView.value
    // 第一期文件管理仅超管可见；客户侧不展示入口，第二期再按需开放
    if (r.meta?.fileAccess) return isSuperAdmin.value
    // 官网配置是租户级功能：超管平台视角不展示，
    // 需要查看某个客户的官网配置请到「客户管理 → 详情」。
    if (r.path === 'site' && isPlatformView.value) return false
    if (r.path === 'members' && isPlatformView.value) return false
    return true
  }) || [])

const groups = computed(() => {
  const result: Record<string, any[]> = {}
  for (const r of menuRoutes.value) {
    const group = (r.meta?.group as string) || '其他'
    if (!result[group]) result[group] = []
    result[group].push({
      path: `/${r.path}`,
      title: r.meta?.title,
      icon: r.meta?.icon as string,
    })
  }
  return result
})

const activeMenu = computed(() => (route.meta.activeMenu as string) || route.path)

// keep-alive 的缓存键只取 vnode.key（不再叠加组件类型），所以必须把视角和路由
// 一起编进 key：视角变了强制重建页面，路由变了也能拿到各自独立的缓存实例。
const scopeKey = computed(() => isPlatformView.value ? 'platform' : String(session.tenantId))
const viewKey = computed(() => `${scopeKey.value}::${route.path}::${route.query.tenantId || ""}`)

// ---- 面包屑 ----
const breadcrumbs = computed(() =>
  route.matched.filter((r) => r.meta?.title).map((r) => r.meta?.title as string)
)

// ---- 多标签页 ----
interface Tab { path: string; title: string }
const tabs = ref<Tab[]>([])
const fullscreen = ref(false)

const tabPath = computed(() => route.path.startsWith('/articles/') || route.path.startsWith('/distribute/') ? route.fullPath : route.path)

function addTab() {
  if (route.path === '/login' || !route.meta?.title) return
  if (!tabs.value.some((t) => t.path === tabPath.value)) {
    tabs.value.push({ path: tabPath.value, title: route.meta.title as string })
  }
}
addTab()
watch(tabPath, addTab)

function closeTab(path: string) {
  const idx = tabs.value.findIndex((t) => t.path === path)
  if (idx === -1) return
  tabs.value.splice(idx, 1)
  if (tabPath.value === path) {
    const next = tabs.value[idx] || tabs.value[idx - 1]
    router.push(next?.path || '/dashboard')
  }
}

function toggleFullscreen() {
  if (!document.fullscreenElement) {
    document.documentElement.requestFullscreen?.()
    fullscreen.value = true
  } else {
    document.exitFullscreen?.()
    fullscreen.value = false
  }
}

async function switchTenant(val: number) {
  if (val === 0) {
    exitTenantView()
    router.push('/platform/customers')
    return
  }
  try {
    if (route.path !== '/dashboard' && await router.push('/dashboard')) return
    const res: any = await authApi.switchTenant(val)
    if (!isSuperAdmin.value) {
      applyLoginResult({ ...res, account: session.account })
      return
    }
    const name = tenantOptions.value.find((t: any) => t.id === val)?.name || '客户'
    enterTenantView(val, name, res)
    ElMessage.success('已进入客户系统')
    router.push('/dashboard')
  } catch {
    ElMessage.error('切换失败')
  }
}

async function returnToPlatform() {
  exitTenantView()
  ElMessage.success('已返回平台视角')
  router.push('/platform/customers')
}

// 视角变化立即切换品牌与主题色（进入客户系统 / 返回平台 / 顶栏切换租户）
watch(scopeKey, () => {
  tenantRole.value = ''
  tabs.value = []
  if (session.token) {
    addTab()
    loadBranding()
  }
}, { flush: 'sync' })
// 官网配置页保存品牌后立即刷新左上角品牌与主题色
window.addEventListener('branding-changed', loadBranding)
onBeforeUnmount(() => window.removeEventListener('branding-changed', loadBranding))

async function logout() {
  await authApi.logout().catch(() => {})
  clearSession()
  router.push('/login')
}
</script>

<template>
  <el-container class="layout">
    <!-- 侧边栏 -->
    <el-aside :width="collapsed ? '64px' : '224px'" class="sidebar">
      <div class="logo" :class="{ folded: collapsed }">
        <img v-if="branding.logo_url" :src="branding.logo_url" class="logo-img" alt="logo" />
        <div v-else class="logo-mark">{{ branding.platform_name?.charAt(0) || 'C' }}</div>
        <span v-if="!collapsed" class="logo-text">{{ branding.platform_name }}</span>
      </div>
      <el-scrollbar>
        <el-menu
          :default-active="activeMenu"
          :collapse="collapsed"
          :collapse-transition="false"
          background-color="#111827"
          text-color="#cbd5e1"
          active-text-color="#ffffff"
          router
          class="side-menu"
        >
          <template v-for="(items, group) in groups" :key="group">
            <div v-if="!collapsed" class="menu-group-title">{{ group }}</div>
            <el-menu-item v-for="item in items" :key="item.path" :index="item.path">
              <el-icon v-if="item.icon"><component :is="(Icons as any)[item.icon]" /></el-icon>
              <template #title>{{ item.title }}</template>
            </el-menu-item>
          </template>
        </el-menu>
      </el-scrollbar>
      <div class="sidebar-footer">
        <el-button text class="collapse-btn" @click="collapsed = !collapsed">
          <el-icon><component :is="collapsed ? Icons.Expand : Icons.Fold" /></el-icon>
          <span v-if="!collapsed">收起菜单</span>
        </el-button>
      </div>
    </el-aside>

    <el-container class="main-container">
      <!-- 顶栏 -->
      <el-header class="topbar">
        <div class="topbar-left">
          <el-breadcrumb separator="/">
            <el-breadcrumb-item v-for="(crumb, i) in breadcrumbs" :key="i">{{ crumb }}</el-breadcrumb-item>
          </el-breadcrumb>
        </div>
        <div class="topbar-right">
          <VerificationCenter v-if="canWriteContent" :key="scopeKey" />
          <el-select
            v-if="isPlatformView"
            :model-value="0"
            size="small"
            class="tenant-select"
            @change="(val: number) => { switchTenant(val) }"
          >
            <el-option :value="0" label="平台视角" />
            <el-option v-for="t in tenantOptions" :key="t.id" :label="t.name" :value="t.id" />
          </el-select>
          <el-select
            v-else-if="session.tenants.length > 1 && !session.viewingTenantId"
            :model-value="session.tenantId"
            size="small"
            class="tenant-select"
            @change="switchTenant"
          >
            <el-option v-for="t in session.tenants" :key="t" :label="`租户 ${t}`" :value="t" />
          </el-select>
          <el-tooltip content="全屏" placement="bottom">
            <el-button text circle @click="toggleFullscreen">
              <el-icon><component :is="Icons.FullScreen" /></el-icon>
            </el-button>
          </el-tooltip>
          <el-dropdown trigger="click">
            <div class="user-chip">
              <div class="avatar">{{ session.displayName.charAt(0) }}</div>
              <span class="user-name">{{ session.displayName }}</span>
              <el-icon><component :is="Icons.ArrowDown" /></el-icon>
            </div>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item @click="router.push('/profile')">
                  <el-icon><component :is="Icons.User" /></el-icon>个人中心 / 修改密码
                </el-dropdown-item>
                <el-dropdown-item divided @click="logout">
                  <el-icon><component :is="Icons.SwitchButton" /></el-icon>退出登录
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <!-- 标签页 -->
      <div class="tabbar">
        <div class="tab-list">
          <div
            v-for="tab in tabs"
            :key="tab.path"
            class="tab-item"
            :class="{ active: tabPath === tab.path }"
            @click="router.push(tab.path)"
          >
            <span class="tab-dot" />
            <span>{{ tab.title }}</span>
            <el-icon v-if="tab.path !== '/dashboard'" class="tab-close" @click.stop="closeTab(tab.path)">
              <component :is="Icons.Close" />
            </el-icon>
          </div>
        </div>
          <el-tag v-if="isSuperAdmin || tenantRole" :type="isSuperAdmin ? 'danger' : 'primary'" size="small" effect="dark" class="role-tag">{{ currentRoleLabel }}</el-tag>
      </div>

      <!-- 进入客户系统时的视角横幅 -->
      <div v-if="session.viewingTenantId" class="viewing-banner">
        <div class="banner-left">
          <el-icon><UserFilled /></el-icon>
          <span>您正在以平台管理员身份操作 <strong>{{ session.viewingTenantName }}</strong> 的专属系统</span>
          <el-tag type="warning" size="small" effect="plain">客户视角</el-tag>
        </div>
        <el-button size="small" type="primary" plain @click="returnToPlatform">
          <el-icon><Back /></el-icon>返回平台总览
        </el-button>
      </div>

      <!-- 内容区 -->
      <el-main class="content">
        <el-result v-if="tenantRole === 'viewer' && /^\/(articles|distribute)\//.test(route.path)"
          title="当前账号仅可查看内容" sub-title="如需编辑或分发，请联系租户管理员。" />
        <router-view v-else-if="tenantRole || isSuperAdmin" v-slot="{ Component }">
          <keep-alive :key="scopeKey" exclude="ArticleEditView,DistributeEditView">
            <component :is="Component" :key="viewKey" />
          </keep-alive>
        </router-view>
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.layout { height: 100vh; overflow: hidden; }
.sidebar {
  background: #111827;
  transition: width 0.2s;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.logo {
  height: 60px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 16px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
  white-space: nowrap;
}
.logo.folded { justify-content: center; padding: 0; }
.logo-mark {
  width: 30px;
  height: 30px;
  border-radius: 7px;
  background: linear-gradient(135deg, var(--el-color-primary-light-3), var(--el-color-primary));
  color: #fff;
  font-weight: 700;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.logo-text { color: #f8fafc; font-weight: 600; font-size: 15px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.logo-img { width: 30px; height: 30px; object-fit: contain; border-radius: 6px; flex-shrink: 0; }
.side-menu { border: none; flex: 1; }
.side-menu :deep(.el-menu-item) { height: 44px; line-height: 44px; margin: 2px 8px; border-radius: 6px; }
.side-menu :deep(.el-menu-item.is-active) { background: var(--el-color-primary) !important; }
.menu-group-title {
  color: #64748b;
  font-size: 11px;
  padding: 16px 20px 6px;
  letter-spacing: 1px;
}
.sidebar-footer { border-top: 1px solid rgba(255, 255, 255, 0.08); padding: 8px; }
.collapse-btn { width: 100%; color: #94a3b8 !important; justify-content: flex-start; }
.main-container { min-width: 0; }
.topbar {
  height: 60px;
  background: #fff;
  border-bottom: 1px solid #e5e7eb;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
}
.topbar-left { font-size: 14px; }
.topbar-right { display: flex; align-items: center; gap: 12px; }
.tenant-select { width: 120px; }
.user-chip { display: flex; align-items: center; gap: 8px; cursor: pointer; outline: none; }
.avatar {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: #dbeafe;
  color: #1d4ed8;
  font-size: 13px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
}
.user-name { font-size: 13px; color: #334155; }
.tabbar {
  height: 40px;
  background: #fff;
  border-bottom: 1px solid #e5e7eb;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px;
}
.tab-list { display: flex; gap: 6px; overflow-x: auto; }
.tab-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  font-size: 12px;
  color: #64748b;
  border-radius: 4px;
  cursor: pointer;
  white-space: nowrap;
}
.tab-item:hover { background: #f1f5f9; }
.tab-item.active { background: var(--el-color-primary-light-9); color: var(--el-color-primary); }
.tab-dot { width: 5px; height: 5px; border-radius: 50%; background: #cbd5e1; }
.tab-item.active .tab-dot { background: var(--el-color-primary); }
.tab-close { margin-left: 4px; font-size: 12px; }
.role-tag { margin-left: 12px; }
.viewing-banner {
  min-height: 44px;
  background: #fffbeb;
  border-bottom: 1px solid #fde68a;
  padding: 6px 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.banner-left { display: flex; align-items: center; gap: 8px; font-size: 13px; color: #92400e; }
.content { background: #f5f7fa; padding: 16px; overflow-y: auto; }
</style>

import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import LoginView from '../views/LoginView.vue'
import BasicLayout from '../layouts/BasicLayout.vue'
import DashboardView from '../views/DashboardView.vue'
import ArticleListView from '../views/ArticleListView.vue'
import ArticleEditView from '../views/ArticleEditView.vue'
import SiteConfigView from '../views/SiteConfigView.vue'
import TenantUserView from '../views/TenantUserView.vue'
import DeployListView from '../views/DeployListView.vue'
import FileManagerView from '../views/FileManagerView.vue'
import KnowledgeView from '../views/KnowledgeView.vue'
import PlatformConfigView from '../views/PlatformConfigView.vue'
import DistributeView from '../views/DistributeView.vue'
import CustomerOverviewView from '../views/platform/CustomerOverviewView.vue'
import CustomerDetailView from '../views/platform/CustomerDetailView.vue'
import UserListView from '../views/platform/UserListView.vue'
import PlatformSettingsView from '../views/platform/PlatformSettingsView.vue'
import ProfileView from '../views/ProfileView.vue'
import { session } from '../store/session'

const routes: RouteRecordRaw[] = [
  { path: '/login', component: LoginView, meta: { title: '登录' } },
  {
    path: '/',
    component: BasicLayout,
    redirect: '/dashboard',
    children: [
      {
        path: 'dashboard',
        component: DashboardView,
        meta: { title: '工作台', icon: 'Odometer', group: '概览' },
      },
      {
        path: 'articles',
        component: ArticleListView,
        meta: { title: '资讯管理', icon: 'Document', group: '内容管理' },
      },
      {
        path: 'articles/new',
        component: ArticleEditView,
        meta: { title: '新建资讯', activeMenu: '/articles', hidden: true },
      },
      {
        path: 'articles/:id',
        component: ArticleEditView,
        meta: { title: '编辑资讯', activeMenu: '/articles', hidden: true },
      },
      {
        path: 'knowledge',
        component: KnowledgeView,
        meta: { title: '企业知识库', icon: 'Collection', group: '内容管理' },
      },
      {
        path: 'platform-config',
        component: PlatformConfigView,
        meta: { title: '平台配置', icon: 'Connection', group: '内容管理' },
      },
      {
        path: 'distribute',
        component: DistributeView,
        meta: { title: '一键分发到多平台', icon: 'Promotion', group: '内容管理' },
      },
      ...[
        ['distribute/new', '添加内容'],
        ['distribute/:id/targets', '选择平台'],
        ['distribute/:id', '编辑内容'],
      ].map(([path, title]) => ({
        path,
        component: () => import('../views/DistributeEditView.vue'),
        meta: { title, activeMenu: '/distribute', hidden: true },
      })),
      {
        path: 'site',
        component: SiteConfigView,
        meta: { title: '官网配置', icon: 'Setting', group: '官网管理' },
      },
      {
        path: 'deploys',
        component: DeployListView,
        meta: { title: '同步记录', icon: 'Refresh', group: '官网管理' },
      },
      {
        path: 'site-files',
        component: FileManagerView,
        meta: { title: '文件管理', icon: 'FolderOpened', group: '官网管理', fileAccess: true },
      },
      {
        path: 'members',
        component: TenantUserView,
        meta: { title: '成员管理', icon: 'UserFilled', group: '系统管理' },
      },
      {
        path: 'platform/customers',
        component: CustomerOverviewView,
        meta: { title: '客户管理', icon: 'OfficeBuilding', group: '系统管理', superOnly: true },
      },
      {
        path: 'platform/customers/:id',
        component: CustomerDetailView,
        meta: { title: '客户详情', icon: 'DataLine', group: '系统管理', superOnly: true, hidden: true, activeMenu: '/platform/customers' },
      },
      {
        path: 'platform/users',
        component: UserListView,
        meta: { title: '用户管理', icon: 'User', group: '系统管理', superOnly: true },
      },
      {
        path: 'platform/settings',
        component: PlatformSettingsView,
        meta: { title: '平台设置', icon: 'Setting', group: '系统管理', superOnly: true },
      },
      {
        path: 'profile',
        component: ProfileView,
        meta: { title: '个人中心', icon: 'UserFilled', hidden: true },
      },
    ],
  },
]

const router = createRouter({ history: createWebHistory(), routes })

router.beforeEach((to) => {
  const token = localStorage.getItem('token')
  if (to.path !== '/login' && !token) return '/login'
  if (to.path === '/login' && token) return '/dashboard'
  const superOnly = to.matched.some((r) => r.meta.superOnly)
  // 客户视角下即使是超管也不再展示平台管理页
  if (superOnly && (session.platformRole !== 'super_admin' || session.viewingTenantId)) {
    return '/dashboard'
  }
  const tenantOnly = to.matched.some((r) => r.meta.tenantOnly)
  if (tenantOnly && session.platformRole === 'super_admin' && !session.viewingTenantId) {
    return '/dashboard'
  }
  // 第一期文件管理仅超管可用，客户侧直接输入地址也不放行
  if (to.matched.some((r) => r.meta.fileAccess) && session.platformRole !== 'super_admin') {
    return '/dashboard'
  }
  return true
})

export default router

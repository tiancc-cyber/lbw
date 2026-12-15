// 会话状态的唯一真相源：localStorage 负责持久化，reactive 负责驱动 UI。
// 直接读 localStorage 的 computed 不会因 localStorage 变化而失效，
// 所以视角切换必须通过本模块的 setSession / enterTenantView / exitTenantView 写入。
import { computed, reactive, ref } from 'vue'

interface SessionState {
  token: string
  platformRole: string
  viewingTenantId: string
  viewingTenantName: string
  tenantId: number
  displayName: string
  account: string
  tenants: number[]
}

const STORAGE_KEYS: Record<keyof SessionState, string> = {
  token: 'token',
  platformRole: 'platformRole',
  viewingTenantId: 'viewingTenantId',
  viewingTenantName: 'viewingTenantName',
  tenantId: 'tenantId',
  displayName: 'displayName',
  account: 'account',
  tenants: 'tenants',
}

function read(key: string): string {
  return localStorage.getItem(key) || ''
}

function readTenants(): number[] {
  try {
    const value = JSON.parse(read('tenants') || '[]')
    return Array.isArray(value) ? value : []
  } catch {
    return []
  }
}

export const session = reactive<SessionState>({
  token: read('token'),
  platformRole: read('platformRole') || 'user',
  viewingTenantId: read('viewingTenantId'),
  viewingTenantName: read('viewingTenantName'),
  tenantId: Number(read('tenantId') || 0),
  displayName: read('displayName') || '管理员',
  account: read('account'),
  tenants: readTenants(),
})

function persist(key: keyof SessionState): void {
  const value = session[key]
  const storageKey = STORAGE_KEYS[key]
  if (value === '' || value === null || value === undefined) {
    localStorage.removeItem(storageKey)
  } else if (Array.isArray(value)) {
    localStorage.setItem(storageKey, JSON.stringify(value))
  } else {
    localStorage.setItem(storageKey, String(value))
  }
}

/** 同时更新响应式状态与 localStorage，视角切换必须走这里。 */
export function setSession(patch: Partial<SessionState>): void {
  Object.assign(session, patch)
  for (const key of Object.keys(patch) as (keyof SessionState)[]) {
    persist(key)
  }
}

/** 登录成功后落地会话。 */
export function applyLoginResult(res: any): void {
  setSession({
    token: res.access_token || '',
    viewingTenantId: '',
    viewingTenantName: '',
    tenantId: Number(res.current_tenant || res.tenants?.[0] || 0),
    platformRole: res.platform_role || 'user',
    displayName: res.display_name || session.account || res.account || '管理员',
    account: res.account || session.account,
    tenants: res.tenants || [],
  })
}

/** 进入客户系统：换 token、切当前租户，并记录正在查看的客户。 */
export function enterTenantView(tenantId: number, tenantName: string, res: any): void {
  setSession({
    token: res.access_token || session.token,
    tenantId: Number(res.current_tenant || tenantId),
    viewingTenantId: String(tenantId),
    viewingTenantName: tenantName || '客户',
    tenants: res.tenants || session.tenants,
  })
}

/** 返回平台视角：保留当前 token 与租户，只清掉「正在查看的客户」。 */
export function exitTenantView(): void {
  setSession({ viewingTenantId: '', viewingTenantName: '' })
}

/** 退出登录：清空会话与本地缓存。 */
export function clearSession(): void {
  localStorage.clear()
  Object.assign(session, {
    token: '',
    platformRole: 'user',
    viewingTenantId: '',
    viewingTenantName: '',
    tenantId: 0,
    displayName: '管理员',
    account: '',
    tenants: [],
  } as SessionState)
}

export const isSuperAdmin = computed(() => session.platformRole === 'super_admin')
// 平台视角 = 超管且未进入任何客户系统
export const isPlatformView = computed(() => isSuperAdmin.value && !session.viewingTenantId)

// 角色由 /auth/me 按当前租户返回，不能沿用上一个租户的权限。
export const tenantRole = ref('')
export const canWriteContent = computed(() =>
  isSuperAdmin.value || ['owner', 'admin', 'editor'].includes(tenantRole.value))
export const canManageAccounts = computed(() =>
  isSuperAdmin.value || ['owner', 'admin'].includes(tenantRole.value))

// 其他标签页更换账号或租户时，销毁当前页的缓存和旧表单。
window.addEventListener('storage', event => {
  if ((event.key === 'token' || event.key === 'tenantId' || event.key === null)
      && (read('token') !== session.token || Number(read('tenantId')) !== session.tenantId)) {
    window.location.reload()
  }
})

export const roleLabels: Record<string, string> = {
  owner: '租户负责人', admin: '租户管理员', editor: '编辑', viewer: '只读成员',
}
export const currentRoleLabel = computed(() =>
  isSuperAdmin.value ? '平台管理员' : roleLabels[tenantRole.value] || '租户成员')
export const tenantName = ref('')

import axios from 'axios'
import { ElMessage } from 'element-plus'
import { session } from '../store/session'

const http = axios.create({ baseURL: '/api', timeout: 30000 })

http.interceptors.request.use((config) => {
  const token = session.token
  const tenant = session.tenantId
  if (token) config.headers.Authorization = `Bearer ${token}`
  if (tenant) config.headers['X-Tenant-Id'] = tenant
  return config
})

http.interceptors.response.use(
  (res) => res.data,
  (error) => {
    if (error.response?.status === 401 && error.config?.url !== '/auth/login') {
      localStorage.clear()
      window.location.href = '/login'
    } else if (error.response?.status === 403) {
      ElMessage.error('没有权限执行该操作')
    }
    return Promise.reject(error)
  }
)

export default http

// 响应拦截器已解包 res.data，故显式声明返回类型为实际业务数据
const get = (url: string): Promise<any> => http.get(url) as Promise<any>
const post = (url: string, data?: any): Promise<any> => http.post(url, data) as Promise<any>
const put = (url: string, data?: any): Promise<any> => http.put(url, data) as Promise<any>
const patch = (url: string, data?: any): Promise<any> => http.patch(url, data) as Promise<any>
const del = (url: string): Promise<any> => http.delete(url) as Promise<any>

export const authApi = {
  login: (account: string, password: string) => post('/auth/login', { account, password }),
  logout: () => post('/auth/logout'),
  me: () => get('/auth/me'),
  switchTenant: (tenantId: number) => post('/auth/switch-tenant', { tenant_id: tenantId }),
}

export const platformApi = {
  overview: () => get('/platform/overview'),
  customers: () => get('/platform/customers'),
  tenantConfig: (id: number) => get(`/platform/tenants/${id}/config`),
  updateBranding: (id: number, data: any) => put(`/platform/tenants/${id}/branding`, data),
  tenants: () => get('/platform/tenants'),
  createTenant: (data: { name: string }) => post('/platform/tenants', data),
  updateTenant: (id: number, data: { name?: string; status?: number }) => put(`/platform/tenants/${id}`, data),
  users: (params?: { scope?: string; keyword?: string; tenant_id?: number }) =>
    get(`/platform/users${params ? '?' + new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== '')
        .map(([k, v]) => [k, String(v)])
    ).toString() : ''}`),
  createUser: (data: any) => post('/platform/users', data),
  updateUser: (id: number, data: any) => put(`/platform/users/${id}`, data),
  assignTenant: (userId: number, data: { tenant_id: number; role: string }) =>
    post(`/platform/users/${userId}/tenants`, data),
  removeTenant: (userId: number, tenantId: number) =>
    del(`/platform/users/${userId}/tenants/${tenantId}`),
  // 平台品牌（平台视角专用）
  getPlatformBranding: () => get('/platform/branding'),
  savePlatformBranding: (data: any) => put('/platform/branding', data),
  // 客户成员管理（合并到客户详情）
  tenantMembers: (tenantId: number) => get(`/platform/tenants/${tenantId}/members`),
  createTenantMember: (tenantId: number, data: any) => post(`/platform/tenants/${tenantId}/members`, data),
  updateTenantMemberRole: (tenantId: number, userId: number, role: string) =>
    put(`/platform/tenants/${tenantId}/members/${userId}/role`, { role }),
  removeTenantMember: (tenantId: number, userId: number) =>
    del(`/platform/tenants/${tenantId}/members/${userId}`),}

const qs = (params: Record<string, any> = {}) => {
  const search = new URLSearchParams(
    Object.entries(params)
      .filter(([, v]) => v !== undefined && v !== null && v !== '')
      .map(([k, v]) => [k, String(v)])
  )
  const text = search.toString()
  return text ? `?${text}` : ''
}

export const articleApi = {
  list: (params: { all?: boolean; tenant_id?: number; status?: number } = {}) =>
    get(`/articles${qs(params)}`),
  get: (id: number, tenantId?: number) => get(`/articles/${id}${qs({ tenant_id: tenantId })}`),
  create: (data: any, tenantId?: number) => post(`/articles${qs({ tenant_id: tenantId })}`, data),
  update: (id: number, data: any, tenantId?: number) =>
    put(`/articles/${id}${qs({ tenant_id: tenantId })}`, data),
  publish: (id: number, tenantId?: number) => http.post<any, any>(`/articles/${id}/publish`, null, { params: { tenant_id: tenantId }, timeout: 120000 }),
  offline: (id: number, tenantId?: number) => http.post<any, any>(`/articles/${id}/offline`, null, { params: { tenant_id: tenantId }, timeout: 120000 }),
  importSite: (tenantId?: number, force = false) =>
    post(`/articles/import-site${qs({ tenant_id: tenantId, force: force || undefined })}`),
  preview: (data: { title: string; body_md: string; category?: string; summary?: string; cover_key?: string | null; publish_date?: string; slug?: string; article_id?: number }, tenantId?: number) =>
    post(`/articles/preview${qs({ tenant_id: tenantId })}`, data),
  remove: (id: number, tenantId?: number) => del(`/articles/${id}${qs({ tenant_id: tenantId })}`),
}

export const fileApi = {
  list: (path: string, tenantId?: number) =>
    get(`/files${qs({ path, tenant_id: tenantId })}`),
  preview: (path: string, tenantId?: number) =>
    http.get(`/files/preview${qs({ path, tenant_id: tenantId })}`, { responseType: 'blob' }) as Promise<any>,
  read: (path: string, tenantId?: number) => get(`/files/read${qs({ path, tenant_id: tenantId })}`),
  write: (path: string, content: string, tenantId?: number) =>
    put(`/files/write${qs({ tenant_id: tenantId })}`, { path, content }),
}

export const tenantUserApi = {
  resetPassword: (id: number, new_password: string) => put(`/tenant-users/${id}/password`, { new_password }),
  list: () => get('/tenant-users'),
  create: (data: any) => post('/tenant-users', data),
  updateRole: (id: number, role: string) => put(`/tenant-users/${id}/role`, { role }),
  remove: (id: number) => del(`/tenant-users/${id}`),
}

export const siteApi = {
  get: () => get('/site'),
  save: (data: any) => put('/site', data),
  getFtp: () => get('/site/ftp'),
  saveFtp: (data: any) => put('/site/ftp', data),
}

export const deployApi = {
  list: () => get('/deploys'),
  retry: (id: number) => post(`/deploys/${id}/retry`),
}

export const knowledgeApi = {
  list: (params: { all?: boolean; tenant_id?: number; category?: string; keyword?: string } = {}) =>
    get(`/knowledge${qs(params)}`),
  categories: () => get('/knowledge/categories'),
  get: (id: number, tenantId?: number) => get(`/knowledge/${id}${qs({ tenant_id: tenantId })}`),
  create: (data: any, tenantId?: number) => post(`/knowledge${qs({ tenant_id: tenantId })}`, data),
  update: (id: number, data: any, tenantId?: number) =>
    put(`/knowledge/${id}${qs({ tenant_id: tenantId })}`, data),
  remove: (id: number, tenantId?: number) => del(`/knowledge/${id}${qs({ tenant_id: tenantId })}`),
}

export const wechatApi = {
  checkAccount: (id: number, tenantId?: number) =>
    post("/wechat/accounts/" + id + "/check" + qs({ tenant_id: tenantId })),
  accounts: (params: { all?: boolean; tenant_id?: number } = {}) =>
    get(`/wechat/accounts${qs(params)}`),
  createAccount: (data: any, tenantId?: number) => post(`/wechat/accounts${qs({ tenant_id: tenantId })}`, data),
  updateAccount: (id: number, data: any, tenantId?: number) =>
    put(`/wechat/accounts/${id}${qs({ tenant_id: tenantId })}`, data),
  removeAccount: (id: number, tenantId?: number) => del(`/wechat/accounts/${id}${qs({ tenant_id: tenantId })}`),

  articles: (params: { all?: boolean; tenant_id?: number } = {}) =>
    get(`/wechat/articles${qs(params)}`),
  createArticle: (data: any, tenantId?: number) => post(`/wechat/articles${qs({ tenant_id: tenantId })}`, data),
  updateArticle: (id: number, data: any, tenantId?: number) =>
    put(`/wechat/articles/${id}${qs({ tenant_id: tenantId })}`, data),
  removeArticle: (id: number, tenantId?: number, hard = false) =>
    del(`/wechat/articles/${id}${qs({ tenant_id: tenantId, hard: hard ? 1 : undefined })}`),

  uploadCover: (file: File, tenantId?: number) => {
    const data = new FormData()
    data.append('file', file)
    return http.post(`/wechat/upload-cover${qs({ tenant_id: tenantId })}`, data, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }) as Promise<any>
  },
  publish: (data: any, tenantId?: number) => post(`/wechat/publish${qs({ tenant_id: tenantId })}`, data),
  publishLogs: (params: { all?: boolean; tenant_id?: number; article_id?: number; limit?: number } = {}) =>
    get(`/wechat/publish-logs${qs(params)}`),
}

export const distributeApi = {
  items: (params: { tenant_id?: number } = {}) => get(`/distribute/items${qs(params)}`),
  createItem: (data: any, tenantId?: number) => post(`/distribute/items${qs({ tenant_id: tenantId })}`, data),
  updateItem: (id: number, data: any, tenantId?: number) => patch(`/distribute/items/${id}${qs({ tenant_id: tenantId })}`, data),
  removeItem: (id: number, tenantId?: number) => del(`/distribute/items/${id}${qs({ tenant_id: tenantId })}`),
  run: (ids: number[], tenantId?: number) =>
    post('/distribute/run' + qs({ tenant_id: tenantId, background: true }), ids),
  preview: (data: { body_html: string; body_format: string }) => post('/distribute/preview', data),
  // 兼容旧单内容接口
  runOnce: (data: any, tenantId?: number) => post(`/distribute${qs({ tenant_id: tenantId })}`, data),
}

export const socialApi = {
  attention: (all: boolean, notices: boolean, tenantId?: number) =>
    get('/social/attention' + qs({ all, notices, tenant_id: tenantId })),
  verificationQR: (id: string, tenantId: number) =>
    http.get('/social/verification/' + id + '/qr' + qs({ tenant_id: tenantId }), { responseType: 'blob' }) as Promise<any>,
  verify: (id: string, action: string, tenantId: number, code: string) =>
    http.post('/social/verification/' + id + '/' + action + qs({ tenant_id: tenantId }), code,
      { headers: { 'Content-Type': 'text/plain' } }),
  accounts: (params: { all?: boolean; tenant_id?: number; platform?: string } = {}) =>
    get(`/social/accounts${qs(params)}`),
  createAccount: (data: any, tenantId?: number) => post(`/social/accounts${qs({ tenant_id: tenantId })}`, data),
  updateAccount: (id: number, data: any, tenantId?: number) => put("/social/accounts/" + id + qs({ tenant_id: tenantId }), data),
  removeAccount: (id: number, tenantId?: number) => del("/social/accounts/" + id + qs({ tenant_id: tenantId })),
  checkAccount: (id: number, tenantId?: number) =>
    http.post("/social/accounts/" + id + "/check" + qs({ tenant_id: tenantId }), null, { timeout: 190000 }),
  startLogin: (id: number, force = false, tenantId?: number) =>
    post("/social/accounts/" + id + "/login" + qs({ force: force || undefined, tenant_id: tenantId })),
  loginStatus: (id: number, tenantId?: number) =>
    get("/social/accounts/" + id + "/login-status" + qs({ tenant_id: tenantId })),
  uploadImage: (file: File, tenantId?: number) => {
    const data = new FormData()
    data.append('file', file)
    return http.post('/social/upload-image' + qs({ tenant_id: tenantId }), data) as Promise<any>
  },
  uploadVideo: (file: File, tenantId?: number) => {
    const data = new FormData()
    data.append('file', file)
    return http.post('/social/upload-video' + qs({ tenant_id: tenantId }), data, { timeout: 180000 }) as Promise<any>
  },
  publish: (data: any, tenantId?: number) => post(`/social/publish${qs({ tenant_id: tenantId })}`, data),
  publishLogs: (params: { all?: boolean; tenant_id?: number; limit?: number } = {}) =>
    get(`/social/publish-logs${qs(params)}`),
}

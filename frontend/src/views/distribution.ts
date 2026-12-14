import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { channels, isChannel } from '../channels'
import { platformApi, socialApi, wechatApi } from '../api'
import { isPlatformView, canWriteContent } from '../store/session'

export type PlatformKey = string
export type Target = { platform: PlatformKey; account_id: number; publish_at?: string | null
  mode?: 'image' | 'article' | 'video'; video_key?: string; declaration?: string; source_url?: string }

export const SOCIAL_META = Object.fromEntries(channels.map(p => [p.key, p]))
export const IMAGE_PLATFORMS: string[] = channels.filter(p => p.kind === 'image').map(p => p.key)
export const canSchedule = (key: string) => key === 'tencent' || IMAGE_PLATFORMS.includes(key)
export type Row = {
  id: number | null
  title: string
  body_html: string
  body_format: 'md' | 'html'
  digest: string
  cover_key: string | null
  cover_url: string | null
  image_keys: string[]
  image_urls: string[]
  tags: string[]
  targets: Target[]
  status: string
  last_result: any[] | null
}

export function platformLabel(p: string) { return p === 'wechat' ? '微信公众号' : p === 'douyin' ? '抖音图文' : SOCIAL_META[p]?.label || p }

export function useDistributionScope(requested?: number) {
  const tenants = ref<any[]>([])
  const scopeTenantId = ref<number | null>(null)
  const wechatAccounts = ref<any[]>([])
  const socialAccounts = ref<Record<string, any[]>>({})  // 社交平台账号按 platform 分组
  const canSocial = () => canWriteContent.value
  const scopedTenant = () => (isPlatformView.value ? (scopeTenantId.value ?? undefined) : undefined)

  async function loadBase() {
    if (isPlatformView.value && !scopeTenantId.value) {
      try {
        tenants.value = await platformApi.tenants() as any[]
        if (requested && !tenants.value.some(t => t.id === requested)) throw new Error('公司不可用')
        scopeTenantId.value = requested || tenants.value[0]?.id || null
      } catch { ElMessage.error('无法加载当前公司') }
      if (!scopeTenantId.value) return
    }
    const params = { tenant_id: scopedTenant(), all: false }
    try {
      const wx = await wechatApi.accounts(params) as any[]
      if (params.tenant_id !== scopedTenant()) return
      wechatAccounts.value = wx.filter((a) => a.status === 1)
    } catch { wechatAccounts.value = []; ElMessage.error('公众号加载失败') }
    try {
      const all = await socialApi.accounts(params) as any[]
      if (params.tenant_id !== scopedTenant()) return
      const grouped: Record<string, any[]> = {}
      for (const a of all) {
        if (a.status !== 1 || !isChannel(a.platform)) continue
        ;(grouped[a.platform] = grouped[a.platform] || []).push(a)
      }
      socialAccounts.value = grouped
    } catch { socialAccounts.value = {}; ElMessage.error('社交账号加载失败，请检查平台配置') }
  }

  return { tenants, scopeTenantId, wechatAccounts, socialAccounts, canSocial, scopedTenant, loadBase }
}

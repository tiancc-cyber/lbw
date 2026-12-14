import { ref } from 'vue'

export interface Notice {
  tenant_id: number
  tenant_name: string
  platform: string
  label: string
  account_id: number
  account_name: string
  message: string
}
export interface Prompt extends Notice {
  id: string
  title: string
  item_id: number | null
  kind: 'qr' | 'sms'
  remaining: number
  busy: boolean
  can_send: boolean
}
export const prompts = ref<Prompt[]>([])
export const notices = ref<Notice[]>([])
export const centerOpen = ref(false)
export const selected = ref('')
export const refreshSignal = ref(0)
export const promptKey = (p: Prompt) => [p.tenant_id, p.item_id, p.account_id].join('-')
export function showVerification(itemId?: number) {
  const p = prompts.value.find(p => !itemId || p.item_id === itemId)
  selected.value = p ? promptKey(p) : ''
  centerOpen.value = true
}

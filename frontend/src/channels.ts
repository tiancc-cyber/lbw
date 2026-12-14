// 配置、账号提醒和分发共用展示顺序。历史记录仍使用原平台编号。
export const channels = [
  { key: 'wechat', label: '微信公众号', kind: 'draft', desc: '保存到草稿箱' },
  { key: 'douyin', label: '抖音', kind: 'image', desc: '图文 · 可定时' },
  { key: 'tencent', label: '视频号', kind: 'video', desc: '图文或视频 · 可定时' },
  { key: 'xiaohongshu', label: '小红书', kind: 'image', desc: '图文 · 可定时' },
  { key: 'toutiao', label: '今日头条', kind: 'article', desc: '图文文章 · 立即提交' },
] as const

export const isChannel = (key: string) => channels.some(p => p.key === key)

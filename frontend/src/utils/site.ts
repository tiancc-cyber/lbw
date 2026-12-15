const states: Record<string, string> = {
  mounted: '已挂载目录', preview: '仅预览', ftp: 'FTPS 已配置',
  ftp_pending: '待配置 FTPS', invalid: '目录异常', pending: '待接入',
}
export const deployLabel = (state?: string) => states[state || 'pending'] || '待核对'

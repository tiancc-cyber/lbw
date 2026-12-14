// Element Plus 主题色动态应用：把品牌主色换算成 --el-color-primary 系列 CSS 变量。

function hexToRgb(hex: string): [number, number, number] | null {
  const m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex.trim())
  if (!m) return null
  return [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)]
}

function mix(rgb: [number, number, number], target: number, weight: number): string {
  const parts = rgb.map((c) => Math.round(c + (target - c) * weight))
  return `rgb(${parts.join(', ')})`
}

/** 应用 Element Plus 主色及浅色/深色梯度。传入非法颜色时回退到默认蓝。 */
export function applyPrimaryColor(color?: string): void {
  const rgb = hexToRgb(color || '') || [37, 99, 235]
  const root = document.documentElement
  root.style.setProperty('--el-color-primary', `rgb(${rgb.join(', ')})`)
  for (const [level, weight] of [[3, 0.3], [5, 0.5], [7, 0.7], [8, 0.8], [9, 0.9]] as const) {
    root.style.setProperty(`--el-color-primary-light-${level}`, mix(rgb, 255, weight))
  }
  root.style.setProperty('--el-color-primary-dark-2', mix(rgb, 0, 0.2))
}

export interface Branding {
  platform_name: string
  logo_url: string
  primary_color: string
}

/** 按当前视角把生效品牌写入 localStorage 并应用主题色。 */
export function setActiveBranding(branding: Branding): void {
  localStorage.setItem('activeBranding', JSON.stringify(branding))
  applyPrimaryColor(branding.primary_color)
}

/** 读取已缓存的生效品牌（用于首屏快速应用）。 */
export function getActiveBranding(): Branding | null {
  try {
    return JSON.parse(localStorage.getItem('activeBranding') || 'null') as Branding | null
  } catch {
    return null
  }
}

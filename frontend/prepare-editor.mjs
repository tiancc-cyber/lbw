// 使用锁文件中的 Vditor 版本，保留离线编辑器资源。
import { cpSync } from 'node:fs'
cpSync('node_modules/vditor/dist', 'public/vditor/dist', { recursive: true })

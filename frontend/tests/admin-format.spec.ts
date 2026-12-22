import { describe, expect, it } from 'vitest'
import {
  BACKEND_TEXT_MAP,
  backendText,
  fmtBytes,
  fmtCount,
  parseFieldError,
  parseJobPct,
  pct,
} from '../src/admin/format'

/**
 * 控制台共用格式化（对应旧 app/admin.py::backend_text / views 里的同口径函数）。
 * 断言与迁移前逐字一致：概览与 AI 页共用同一份映射与千分位。
 */

describe('backendText', () => {
  it('已知后端走统一映射', () => {
    expect(backendText('ov-gpu')).toBe('核显 GPU（OpenVINO）')
    expect(backendText('ort-cpu')).toBe('CPU（onnxruntime）')
  })

  it('空值 = 尚未加载模型，未知值 = 未知', () => {
    expect(backendText('')).toBe('尚未加载模型')
    expect(backendText(undefined)).toBe('尚未加载模型')
    expect(backendText('something')).toBe('未知')
  })

  it('映射表只有一处定义', () => {
    expect(Object.keys(BACKEND_TEXT_MAP)).toEqual(['ov-gpu', 'ort-cpu'])
  })
})

describe('parseFieldError', () => {
  it('定位行号与字段', () => {
    expect(parseFieldError('第 2 行目录名无效：包含非法字符')).toEqual({ index: 1, field: 'category' })
    expect(parseFieldError('第 1 行名称不能为空')).toEqual({ index: 0, field: 'name' })
    expect(parseFieldError('第 3 行来源格式错误')).toEqual({ index: 2, field: 'sources' })
  })

  it('无法定位的错误返回 null（落到顶部通知）', () => {
    expect(parseFieldError('页面已过期，请刷新后重试。')).toBeNull()
    expect(parseFieldError('')).toBeNull()
  })
})

describe('parseJobPct', () => {
  it('解析「已处理 a / b」为百分比', () => {
    expect(parseJobPct('已处理 3 / 10')).toBe(30)
    expect(parseJobPct('已处理 10 / 10')).toBe(100)
    expect(parseJobPct('已完成')).toBeNull()
    expect(parseJobPct(undefined)).toBeNull()
  })
})

describe('fmtCount / fmtBytes / pct', () => {
  it('千分位与体积单位', () => {
    expect(fmtCount(1234567)).toBe('1,234,567')
    expect(fmtCount(null)).toBe('0')
    expect(fmtBytes(1536)).toBe('1.50 KB')
    expect(fmtBytes(0)).toBe('')
    expect(pct(0.431)).toBe('43%')
  })
})

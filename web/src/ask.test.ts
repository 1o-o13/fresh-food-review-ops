import { expect, test } from 'vitest'
import { describe as explain } from './Ask'

test('도구에 넣은 조건을 사람이 읽는 말로 보여 준다', () => {
  expect(explain({ tool: 'search_reviews', input: { complaints_only: true, keywords: ['녹', '해동'], main: null, limit: 40 } })).toBe(
    '리뷰 찾기: 불만 리뷰만 / 낱말 녹, 해동',
  )
  expect(explain({ tool: 'count_reviews', input: { complaints_only: false, group_by: 'category', main: '배송', gave_up: 'Y' } })).toBe(
    '건수 세기: 카테고리별 / 주 불만 배송 / 교환 포기 고객만',
  )
  expect(explain({ tool: 'complaint_rates', input: {} })).toBe('카테고리별 불만 비율')
})

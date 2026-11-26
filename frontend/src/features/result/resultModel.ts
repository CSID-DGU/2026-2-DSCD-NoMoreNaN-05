/**
 * S3 결과 화면 계산 — 헤드라인 문구, 라벨 칩 숫자, 제품·라벨 필터, 정렬 (개발 노트 §4·§6, 카탈로그 SUMMARY).
 * 화면 코드와 분리해 둔 순수 함수예요.
 */
import type { Claim, JobResultResponse } from '@/lib/api/types'
import { LABEL_PRIORITY, LABELS, NEEDS_REVIEW, type Label } from '@/lib/labels'

/** 목록 아래 묶음 카드로 따로 모으는 라벨 */
export const GROUPED_LABELS: readonly Label[] = ['OUT_OF_SCOPE', 'DISCLAIMER']
export const isGrouped = (label: Label) => GROUPED_LABELS.includes(label)

/** 영상 등장 순 — 시작 시간이 없는 주장은 뒤로, 같으면 API 순서 유지 */
export function sortByAppearance(claims: Claim[]): Claim[] {
  return claims
    .map((c, i) => ({ c, i }))
    .sort((a, b) => {
      const ta = a.c.t_start ?? Number.POSITIVE_INFINITY
      const tb = b.c.t_start ?? Number.POSITIVE_INFINITY
      return ta === tb ? a.i - b.i : ta - tb
    })
    .map(({ c }) => c)
}

export type SortKey = 'RISK' | 'APPEARANCE'

/** 위험도 순 — 팀이 정한 라벨 우선순위(위반 → 과장 → 판단 보류 → 일치 → 검증 대상 아님), 같은 라벨은 영상 등장 순 */
export function sortByRisk(claims: Claim[]): Claim[] {
  // 면책 문구는 우선순위에 없어서 맨 뒤로 가요(어차피 목록 아래 묶음 카드로 따로 보여요)
  const rank = (label: Label) => {
    const i = LABEL_PRIORITY.indexOf(label)
    return i === -1 ? LABEL_PRIORITY.length : i
  }
  // sort는 안정 정렬이라, 등장 순으로 먼저 줄 세운 뒤 라벨로 나누면 같은 라벨 안의 등장 순이 그대로 남아요
  return sortByAppearance(claims).sort((a, b) => rank(a.final_label) - rank(b.final_label))
}

export const sortClaims = (claims: Claim[], key: SortKey) =>
  key === 'RISK' ? sortByRisk(claims) : sortByAppearance(claims)

/** 라벨 6칸을 항상 채워요. summary에 빠진 라벨은 0 (카탈로그 labels_zero_filled) */
export function labelCounts(result: JobResultResponse): Record<Label, number> {
  const counts = Object.fromEntries(LABELS.map((l) => [l, 0])) as Record<Label, number>
  for (const l of LABELS) counts[l] = result.summary.labels?.[l] ?? 0
  return counts
}

/**
 * 결과 맨 위 제목 — 영상 전체 기준(제품 필터와 상관없음, 개발 노트 §6).
 * '주장 {전체} 중 {위반+과장}개는 확인이 필요해요'. 이유는 바로 아래 AI 요약이 맡아요.
 */
export function headline(result: JobResultResponse): string {
  const counts = labelCounts(result)
  const total = result.summary.claims
  const review = NEEDS_REVIEW.reduce((sum, l) => sum + counts[l], 0)

  if (review > 0) return `주장 ${total}개 중 ${review}개는 확인이 필요해요`
  // 판단 보류가 섞여 있을 수 있어서 '문제없다'고 하지 않고, 위반·과장이 없다는 것만 말해요
  return `주장 ${total}개 중 위반이나 과장으로 판정된 주장은 없어요`
}

/** 처음 골라 두는 라벨 칩 — 위반·과장. 둘 다 없으면 전부 골라서 목록이 비지 않게 해요 */
export function defaultLabels(result: JobResultResponse): Set<Label> {
  const counts = labelCounts(result)
  const hasReview = NEEDS_REVIEW.some((l) => counts[l] > 0)
  return new Set(hasReview ? NEEDS_REVIEW : LABELS)
}

/**
 * 제품 필터 — 끈 제품의 주장은 목록에서 빠져요. 제품이 연결되지 않은 주장(product_ref null)은 항상 보여요.
 * enabled가 null이면 필터 없음(제품 1개).
 */
export function filterByProducts(claims: Claim[], enabled: ReadonlySet<string> | null): Claim[] {
  if (!enabled) return claims
  return claims.filter((c) => c.product_ref === null || enabled.has(c.product_ref))
}

/** 라벨 칩 숫자 — 켜진 제품 기준(개발 노트 §6) */
export function chipCounts(claims: Claim[]): Record<Label, number> {
  const counts = Object.fromEntries(LABELS.map((l) => [l, 0])) as Record<Label, number>
  for (const c of claims) counts[c.final_label] += 1
  return counts
}

export function filterByLabels(claims: Claim[], selected: ReadonlySet<Label>): Claim[] {
  return claims.filter((c) => selected.has(c.final_label))
}

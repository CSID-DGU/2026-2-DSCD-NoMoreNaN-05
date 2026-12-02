import { Sparkles } from 'lucide-react'
import doneIcon from '@/assets/icons/stage-done.svg'
import { headline } from '@/features/result/resultModel'
import type { JobResultResponse } from '@/lib/api/types'

/**
 * S3 결론 블록 — 검증 완료 · 제목(전체 주장 중 확인 필요 수) · AI 요약.
 * 라벨별 숫자는 아래 '주장별 결과'의 라벨 칩이 보여 줘서 여기서는 다시 적지 않아요.
 */
export function ResultSummary({ result }: { result: JobResultResponse }) {
  const title = headline(result)
  const summary = result.popup_summary?.trim()
  return (
    <section className="flex flex-col">
      <p className="flex items-center gap-1.5 text-meta text-text-secondary">
        <img src={doneIcon} alt="" width={16} height={16} />
        <span className="text-meta-m text-label-supported">검증 완료</span>
        {result.video?.title && (
          <>
            <span aria-hidden className="text-text-disabled">
              ·
            </span>
            <span className="truncate">{result.video.title}</span>
          </>
        )}
      </p>
      <h1 className="pt-3.5 text-title text-text-primary">{title}</h1>

      {summary && (
        <section
          aria-label="AI 요약"
          className="mt-6 flex flex-col gap-2.5 rounded-card border border-brand-magenta/20 bg-bg-hero-mid px-6 pt-4.5 pb-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="inline-flex items-center gap-1.5 rounded-pill border border-brand-magenta/20 bg-bg-raised py-0.5 pr-2.5 pl-2 text-meta-m font-bold text-brand-magenta-strong">
              <Sparkles aria-hidden size={14} />
              AI 요약
            </span>
            <span className="text-meta text-text-tertiary">AI가 판정 결과를 읽고 쓴 요약이에요</span>
          </div>
          <p className="text-[20px] leading-[30px] font-normal whitespace-pre-line text-text-primary">{summary}</p>
        </section>
      )}
    </section>
  )
}

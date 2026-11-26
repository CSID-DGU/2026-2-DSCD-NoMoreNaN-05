import type { ButtonHTMLAttributes } from 'react'
import { cn } from '@/lib/cn'
import { type Label, LABEL_STYLES } from '@/lib/labels'

type ChipProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'type'> & {
  label: Label
  count: number
  /** 골라져 있으면 검정 테두리·굵은 글씨, 점과 숫자가 라벨 색 */
  selected: boolean
}

/**
 * 결과 화면 '주장별 결과'의 라벨 고르기 칩 (예: ● 과장 1).
 * 여러 개를 함께 고를 수 있어요. 0건이어도 보이고 누를 수 있어요(흐린 글자).
 */
export function Chip({ label, count, selected, className, ...rest }: ChipProps) {
  const c = LABEL_STYLES[label]
  return (
    <button
      type="button"
      aria-pressed={selected}
      className={cn(
        'inline-flex h-10 cursor-pointer items-center gap-1.5 rounded-popover bg-bg-raised px-3.5 text-small whitespace-nowrap',
        selected
          ? 'border-[1.5px] border-line-strong font-bold text-text-primary'
          : cn('border border-line-hair hover:border-line-mid', count > 0 ? 'text-text-secondary' : 'text-text-disabled'),
        className,
      )}
      {...rest}
    >
      <span aria-hidden className={cn('size-2 shrink-0 rounded-full', selected ? c.vivid : 'bg-line-mid')} />
      {c.name}
      <span className={selected ? c.text : undefined}>{count}</span>
    </button>
  )
}

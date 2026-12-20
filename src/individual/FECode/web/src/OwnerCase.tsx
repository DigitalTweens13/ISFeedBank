import { useState } from 'react'
import { type Ticket, overdue, stamp } from '../mobile/flow.ts'
import { remaining, reviewExcerpt } from '../mobile/owner.ts'
import { Icon } from './ui.tsx'

export function OwnerDeadline({
  ticket,
  now,
  detail = false,
  monitor = false,
}: {
  ticket: Ticket
  now: number
  detail?: boolean
  monitor?: boolean
}) {
  if (ticket.first_reaction_at)
    return (
      <span className="ownerDeadline">
        Взято в работу<small>{stamp(ticket.first_reaction_at)}</small>
      </span>
    )
  const time = remaining(ticket, now)
  return (
    <span className={'ownerDeadline' + (overdue(ticket, now) ? ' late' : '')}>
      {time ?? (ticket.due_at ? 'Нет данных' : 'Срок не назначен')}
      {time && (
        <small>
          {detail
            ? overdue(ticket, now)
              ? 'Срок истёк'
              : monitor
                ? 'Срок первой реакции'
                : 'Взять в работу до'
            : 'До'}{' '}
          {stamp(ticket.due_at)}
        </small>
      )}
    </span>
  )
}

export function OwnerReview({ ticket }: { ticket: Ticket }) {
  const [full, expand] = useState(false)
  const text = ticket.review_text || 'Текст пока недоступен.'
  const { at, start, end, length } = reviewExcerpt(text, ticket.preview)
  const from = full ? 0 : start,
    to = full ? text.length : end
  return (
    <>
      <p className="quoteText" id="review-body">
        {from > 0 && '…'}
        {at >= 0 ? (
          <>
            {text.slice(from, at)}
            <mark>{text.slice(at, at + length)}</mark>
            {text.slice(at + length, to)}
          </>
        ) : (
          text.slice(from, to)
        )}
        {to < text.length && '…'}
      </p>
      {(start > 0 || end < text.length) && (
        <button
          type="button"
          className="link expandReview"
          aria-expanded={full}
          aria-controls="review-body"
          onClick={() => expand(!full)}
        >
          {full ? 'Свернуть отзыв' : 'Отзыв целиком'}
          <Icon id="down" />
        </button>
      )}
    </>
  )
}

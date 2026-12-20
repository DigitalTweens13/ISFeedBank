import React, { useState } from 'react'
import { Pressable, ScrollView, Text, TextInput, View } from 'react-native'
import {
  actions,
  canWrite,
  directions,
  escalated,
  nextStates,
  overdue,
  shortId,
  stamp,
  statuses,
  type Profile,
  type Ticket,
  type State,
} from './flow'
import { ownerLabel, eventReason } from './control'
import { remaining, reviewExcerpt } from './owner'
import { s, blue, red, gray, Badge, Button, Glyph, Sheet } from './Controls'
import { uncertainMessage, type Queued } from './backend'

function Review({ ticket }: { ticket: Ticket }) {
  const [full, expand] = useState(false)
  const text = ticket.review_text ?? ''
  const { at, start, end, length } = reviewExcerpt(text, ticket.preview)
  const from = full ? 0 : start,
    to = full ? text.length : end
  return (
    <>
      <Text selectable style={[s.text, { lineHeight: 24 }]}>
        {from > 0 ? '…' : ''}
        {at >= 0 ? (
          <>
            {text.slice(from, at)}
            <Text style={{ backgroundColor: '#e4eeff', fontWeight: '500' }}>
              {text.slice(at, at + length)}
            </Text>
            {text.slice(at + length, to)}
          </>
        ) : (
          text.slice(from, to)
        )}
        {to < text.length ? '…' : ''}
      </Text>
      {(start > 0 || end < text.length) && (
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ expanded: full }}
          style={[s.hit, { alignItems: 'flex-start' }]}
          onPress={() => expand(!full)}
        >
          <Text style={s.link}>{full ? 'Свернуть отзыв' : 'Отзыв целиком'}</Text>
        </Pressable>
      )}
    </>
  )
}
type Props = {
  ticket: Ticket
  profile: Profile
  now: number
  topic?: string
  notice: string
  pending?: Queued
  saving: boolean
  offline: boolean
  reason: string
  setReason: (v: string) => void
  act: (state: State) => void
  retry: () => void
  cancel: () => void
  conflict?: () => void
}
export function TicketDetail({
  ticket: c,
  profile,
  now,
  topic,
  notice,
  pending,
  saving,
  offline,
  reason,
  setReason,
  act,
  retry,
  cancel,
  conflict,
}: Props) {
  const [edit, setEdit] = useState(false)
  const left = remaining(c, now)
  const late = !!left && overdue(c, now)
  const allowed = canWrite(c, profile) ? nextStates[c.status] : []
  const first = allowed.length === 1 && allowed[0] === 'in_progress'
  const scroll = React.useRef<ScrollView>(null)
  function submit(state: State) {
    setEdit(false)
    scroll.current?.scrollTo({ y: 0, animated: false })
    act(state)
  }
  return (
    <>
      <ScrollView ref={scroll} contentContainerStyle={s.page} keyboardShouldPersistTaps="handled">
        {pending?.delivery === 'uncertain' ? (
          <View style={s.card}>
            <Text accessibilityRole="alert" style={s.text}>
              {uncertainMessage}
            </Text>
            <Text style={s.heading}>{statuses[pending.to_status]}</Text>
            {!!pending.reason && <Text style={s.text}>{pending.reason}</Text>}
            <Button primary title="Проверить и повторить" disabled={offline || saving} onPress={retry} />
            <Button title="Отменить повтор" onPress={cancel} />
          </View>
        ) : pending ? (
          <View style={s.card}>
            <Text style={s.heading}>В очереди · {statuses[pending.to_status]}</Text>
            <Text accessibilityLiveRegion="polite" style={s.hint}>
              Статус пока не изменён. До отправки оставьте приложение открытым.
            </Text>
            {conflict && c.version === pending.expected_version && (
              <Button title="Демо · изменить с другого устройства" onPress={conflict} />
            )}
          </View>
        ) : notice ? (
          <View style={s.notice}>
            <Text accessibilityLiveRegion="polite" style={s.text}>
              {notice}
            </Text>
          </View>
        ) : null}
        <View style={s.card}>
          <View style={s.row}>
            <Text style={[s.hint, s.fill]}>№ {shortId(c.case_id)}</Text>
            <Badge state={c.status} />
          </View>
          <Text accessibilityRole="header" style={[s.title, { fontSize: 23, lineHeight: 28 }]}>
            {topic || directions[c.direction]}
          </Text>
          {profile.role === 'head_of_direction' && (
            <Text style={s.hint}>{ownerLabel(c.owner_id, c.direction)}</Text>
          )}
          {escalated(c) && (
            <Text style={[s.hint, { color: red }]}>
              {c.first_reaction_at ? 'Была эскалация' : 'Эскалировано'}
              {c.escalated_at ? ' · ' + stamp(c.escalated_at) : ''}
            </Text>
          )}
          <View style={[s.notice, s.row, late && { backgroundColor: '#fff0f2' }]}>
            <Glyph name="clock" color={late ? red : blue} />
            <View style={s.fill}>
              <Text style={[s.action, { textAlign: 'left', color: late ? red : blue }]}>
                {c.first_reaction_at ? 'Взято в работу' : left || 'Срок не назначен'}
              </Text>
              {c.first_reaction_at ? (
                <Text style={s.hint}>{stamp(c.first_reaction_at)}</Text>
              ) : left ? (
                <Text style={s.hint}>
                  {late
                    ? 'Срок истёк'
                    : profile.role === 'head_of_direction'
                      ? 'Срок первой реакции'
                      : 'Взять в работу до'}{' '}
                  {stamp(c.due_at)}
                </Text>
              ) : null}
            </View>
          </View>
          <Review ticket={c} />
        </View>
        <View style={s.card}>
          <Text style={s.heading}>История обращения</Text>
          {!c.history?.length && <Text style={s.hint}>История пока недоступна.</Text>}
          {c.history?.map((e, i) => (
            <View key={i} style={[s.row, { alignItems: 'flex-start', gap: 12 }]}>
              <View
                style={{
                  width: 9,
                  height: 9,
                  marginTop: 7,
                  backgroundColor: i === c.history!.length - 1 ? blue : '#cdd8ea',
                  borderRadius: 6,
                }}
              />
              <View style={s.fill}>
                <Text style={[s.text, { fontWeight: '600' }]}>{statuses[e.to_status]}</Text>
                <Text style={s.hint}>
                  {stamp(e.at)} · {ownerLabel(e.author_id, c.direction)}
                </Text>
                {!!e.reason && (
                  <Text selectable style={s.text}>
                    {eventReason(e, c.direction)}
                  </Text>
                )}
              </View>
            </View>
          ))}
        </View>
        <View style={s.card}>
          <Text style={s.heading}>Детали обращения</Text>
          {profile.role === 'product_owner' && (
            <Text style={s.hint}>{ownerLabel(c.owner_id, c.direction)}</Text>
          )}
          <Text style={s.hint}>Создано · {stamp(c.created_at)}</Text>
          {!!c.first_reaction_at && <Text style={s.hint}>Срок первой реакции · {stamp(c.due_at)}</Text>}
          <Text selectable style={s.small}>
            ID · {c.case_id}
          </Text>
        </View>
        {!pending && !!reason && canWrite(c, profile) && !allowed.length && (
          <View style={s.card}>
            <Text style={s.heading}>Неотправленная причина</Text>
            <Text selectable style={s.text}>
              {reason}
            </Text>
          </View>
        )}
      </ScrollView>
      {!pending && allowed.length > 0 && (
        <View style={s.bottom}>
          <Button
            primary
            title={first ? actions.in_progress : 'Изменить статус'}
            disabled={saving}
            onPress={() => (first ? submit('in_progress') : setEdit(true))}
          />
        </View>
      )}
      {edit && !pending && allowed.length > 0 && (
        <Sheet title="Изменить статус" close={() => setEdit(false)}>
          <Text style={s.hint}>
            Для отклонения укажите причину. Для остальных действий она необязательна.
          </Text>
          <TextInput
            editable={!saving}
            maxLength={2000}
            value={reason}
            onChangeText={setReason}
            accessibilityLabel="Причина изменения"
            placeholder="Причина изменения"
            placeholderTextColor={gray}
            multiline
            style={s.input}
          />
          {allowed.map((t, i) => (
            <Button
              key={t}
              title={actions[t]}
              primary={i === 0}
              danger={t === 'rejected'}
              disabled={saving || (t === 'rejected' && !reason.trim())}
              onPress={() => submit(t)}
            />
          ))}
        </Sheet>
      )}
    </>
  )
}

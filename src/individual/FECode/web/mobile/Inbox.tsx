import React, { useMemo } from 'react'
import { Pressable, ScrollView, Text, View } from 'react-native'
import { ownerInbox } from './ownerInbox'
import { directions, statuses, shortId, overdue, type Ticket } from './flow'
import { remaining } from './owner'
import { s, blue, gray, red, ink, line, Badge, Glyph } from './Controls'
import type { QueueProps } from './Queue'
import type { CaseSelection } from './caseRegistry'

function Upcoming({
  ticket,
  now,
  first,
  open,
}: {
  ticket: Ticket
  now: number
  first: boolean
  open: () => void
}) {
  const number = '№ ' + shortId(ticket.case_id)
  const preview = ticket.preview || ticket.review_text || directions[ticket.direction]
  const time = remaining(ticket, now) ?? 'Срок не назначен'
  const color = overdue(ticket, now) ? red : gray
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={[number, statuses[ticket.status], preview, time].join(' · ')}
      onPress={open}
      style={({ pressed }) => [
        first ? s.card : { gap: 6, paddingHorizontal: 17, paddingVertical: 14 },
        pressed && s.pressed,
      ]}
    >
      <View style={s.row}>
        <Text style={[s.small, s.fill]}>{number}</Text>
        {first ? (
          <Badge state={ticket.status} />
        ) : (
          <>
            <Glyph name="clock" color={color} />
            <Text style={[s.small, { color }]}>{time}</Text>
          </>
        )}
      </View>
      <Text
        style={[
          s.text,
          {
            fontSize: first ? 17 : 15,
            lineHeight: first ? 23 : 21,
            fontWeight: '500',
            letterSpacing: -0.2,
          },
        ]}
        numberOfLines={first ? 3 : 2}
      >
        {preview}
      </Text>
      {first && (
        <>
          <View style={s.row}>
            <Glyph name="clock" color={color} />
            <Text style={[s.hint, { color }]}>{time}</Text>
          </View>
          <View style={[s.button, s.active, s.row]}>
            <Text style={[s.action, s.white]}>Открыть обращение</Text>
            <Glyph name="right" color="white" />
          </View>
        </>
      )}
      {!first && ticket.status === 'escalated' && (
        <Text style={[s.small, { color: red }]}>{statuses[ticket.status]}</Text>
      )}
    </Pressable>
  )
}
export function Inbox({
  items,
  profile,
  open,
  queue,
  now,
  ready,
  loading,
  offline,
  error,
  showList,
}: QueueProps & { showList: (selection?: CaseSelection, search?: boolean) => void }) {
  const { direction, role, owner } = profile
  const { pending, started, next, total } = useMemo(
    () => ownerInbox(items, { direction, owner, role }, new Set(queue.map((q) => q.caseId))),
    [items, role, direction, owner, queue],
  )
  const current = (['in_progress', 'on_review'] as const).filter((key) => started[key] > 0)
  const empty =
    !ready && offline
      ? 'Нет сохранённых данных'
      : !ready && loading
        ? 'Загрузка…'
        : !owner
          ? 'Не удалось определить владельца.'
          : current.length || pending.length
            ? 'Нет обращений, ожидающих первой реакции.'
            : 'У вас нет открытых обращений.'
  return (
    <ScrollView
      contentContainerStyle={[s.page, { gap: 10, paddingTop: 10 }]}
      keyboardShouldPersistTaps="handled"
    >
      <View style={s.row}>
        <Text
          accessibilityRole="header"
          style={[s.fill, s.title, { fontSize: 24, lineHeight: 29, letterSpacing: -0.65 }]}
        >
          {directions[direction]}
        </Text>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Найти обращение"
          style={({ pressed }) => [
            s.hit,
            { backgroundColor: 'white', borderRadius: 15, paddingRight: 3 },
            pressed && s.pressed,
          ]}
          onPress={() => showList({}, true)}
        >
          <Glyph name="search" color={blue} />
        </Pressable>
      </View>
      {pending.map((t) => {
        const uncertain = queue.find((q) => q.caseId === t.case_id)?.delivery === 'uncertain'
        return (
          <Pressable
            accessibilityRole="button"
            key={t.case_id}
            style={({ pressed }) => [s.card, { gap: 4 }, pressed && s.pressed]}
            onPress={() => open(t.case_id)}
          >
            <Text style={[s.link, { color: uncertain ? red : blue }]}>
              {uncertain ? 'Отправка не подтверждена' : 'Изменение в очереди'}
            </Text>
            <Text style={s.hint}>№ {shortId(t.case_id)}</Text>
          </Pressable>
        )
      })}
      {!!current.length && (
        <View style={s.row}>
          {current.map((status) => (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={statuses[status] + ', ' + started[status]}
              key={status}
              onPress={() => showList({ mine: 'yes', status })}
              style={({ pressed }) => [
                s.fill,
                s.row,
                { backgroundColor: 'white', borderRadius: 16, padding: 12, minHeight: 52, gap: 5 },
                pressed && s.pressed,
              ]}
            >
              <Text style={[s.fill, { color: ink, fontSize: 14, fontWeight: '500' }]}>
                {statuses[status]}
              </Text>
              <Text style={[s.action, { fontSize: 16 }]}>{started[status]}</Text>
              <Glyph name="right" color={blue} />
            </Pressable>
          ))}
        </View>
      )}
      {next.length > 0 ? (
        <View style={{ gap: 10 }}>
          <View style={s.row}>
            <Text accessibilityRole="header" style={[s.heading, s.fill]}>
              Ждут реакции
            </Text>
            {total > next.length && (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Все ожидающие реакции"
                style={[s.row, s.hit]}
                onPress={() => showList({ mine: 'yes', focus: 'waiting' })}
              >
                <Text style={s.link}>Все</Text>
                <Glyph name="right" color={blue} />
              </Pressable>
            )}
          </View>
          <Upcoming ticket={next[0]} first now={now} open={() => open(next[0].case_id)} />
          {next.length > 1 && (
            <>
              <Text style={[s.heading, { marginTop: 6 }]}>Далее</Text>
              <View style={{ backgroundColor: 'white', borderRadius: 20 }}>
                {next.slice(1).map((t, i) => (
                  <View key={t.case_id}>
                    {i > 0 && (
                      <View style={{ height: 1, backgroundColor: line, marginHorizontal: 17 }} />
                    )}
                    <Upcoming ticket={t} first={false} now={now} open={() => open(t.case_id)} />
                  </View>
                ))}
              </View>
            </>
          )}
        </View>
      ) : (
        !error && (
          <View style={s.card}>
            <Text style={s.text}>{empty}</Text>
          </View>
        )
      )}
    </ScrollView>
  )
}

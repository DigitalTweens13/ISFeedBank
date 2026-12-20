import React, { useMemo } from 'react'
import { Pressable, ScrollView, Text, View } from 'react-native'
import { controlSummary, ownerLabel } from './control'
import { directions, overdue, shortId, escalated } from './flow'
import { ownerQueue, remaining } from './owner'
import { s, blue, gray, red, ink, line, Glyph } from './Controls'
import type { QueueProps } from './Queue'
import type { CaseSelection } from './caseRegistry'

type ControlProps = QueueProps & { showList: (selection?: CaseSelection, search?: boolean) => void }

export function Control({
  items,
  profile,
  open,
  now,
  ready,
  loading,
  offline,
  error,
  showList,
}: ControlProps) {
  const { direction, role, owner } = profile
  const sorted = useMemo(
    () => ownerQueue(items, { direction, owner, role }, 'urgent'),
    [items, direction, owner, role],
  )
  const { waiting, active, answered, late } = useMemo(() => controlSummary(sorted, now), [sorted, now])
  function metric(label: string, count: number, focus: 'waiting' | 'late') {
    const main = focus === 'waiting'
    return (
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={label + ', ' + count}
        onPress={() => showList({ focus })}
        style={({ pressed }) => [
          s.card,
          s.fill,
          { padding: 14, gap: 12 },
          main && s.active,
          pressed && s.pressed,
        ]}
      >
        <Text style={{ color: main ? 'white' : gray, fontWeight: '500', fontSize: 14 }}>{label}</Text>
        <View style={s.row}>
          <Text style={[s.title, s.fill, { color: main ? 'white' : count ? red : ink }]}>
            {count.toLocaleString('ru-RU')}
          </Text>
          <Glyph name="right" color={main ? 'white' : gray} />
        </View>
      </Pressable>
    )
  }
  function escalationRow(label: string, count: number, focus: 'waiting' | 'answered') {
    return (
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={'Эскалации, ' + label + ', ' + count}
        onPress={() => showList({ flag: 'yes', focus })}
        style={({ pressed }) => [s.row, { minHeight: 49 }, pressed && s.pressed]}
      >
        <Text style={[s.text, s.fill]}>{label}</Text>
        <Text style={[s.action, { color: count ? blue : gray }]}>{count.toLocaleString('ru-RU')}</Text>
        <Glyph name="right" color={count ? blue : gray} />
      </Pressable>
    )
  }
  return (
    <ScrollView
      contentContainerStyle={[s.page, { gap: 12, paddingTop: 10 }]}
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
      {!ready ? (
        !error && (
          <Text style={s.hint}>
            {offline ? 'Нет сохранённых данных' : loading ? 'Загрузка…' : 'Нет данных'}
          </Text>
        )
      ) : (
        <>
          <View style={{ flexDirection: 'row', gap: 10 }}>
            {metric('Ждут реакции', waiting.length, 'waiting')}
            {metric('Из них просрочено', late.length, 'late')}
          </View>
          <Text accessibilityRole="header" style={[s.heading, { marginTop: 5 }]}>
            Эскалации
          </Text>
          <View style={[s.card, { paddingVertical: 3, gap: 0 }]}>
            {escalationRow('Ждут реакции', active.length, 'waiting')}
            <View style={{ height: 1, backgroundColor: line }} />
            {escalationRow('Есть реакция', answered.length, 'answered')}
          </View>
          <Text accessibilityRole="header" style={[s.heading, { marginTop: 5 }]}>
            {late.length ? 'Сроки первой реакции' : 'Ближайшие сроки'}
          </Text>
          <View style={[s.card, { paddingVertical: 0, gap: 0 }]}>
            {!waiting.length && (
              <Text style={[s.hint, { paddingVertical: 16 }]}>
                Нет обращений, ожидающих первой реакции.
              </Text>
            )}
            {waiting.slice(0, 3).map((ticket, index) => {
              const time = remaining(ticket, now) ?? 'Срок не назначен'
              const color = overdue(ticket, now) ? red : gray
              const number = '№ ' + shortId(ticket.case_id)
              const text = ticket.preview || ticket.review_text || directions[direction]
              const label = ownerLabel(ticket.owner_id, direction)
              return (
                <Pressable
                  accessibilityRole="button"
                  key={ticket.case_id}
                  accessibilityLabel={[
                    number,
                    time,
                    escalated(ticket) ? 'Эскалировано' : '',
                    text,
                    label,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                  onPress={() => open(ticket.case_id)}
                  style={({ pressed }) => [
                    { paddingVertical: 14, gap: 6, borderTopWidth: index ? 1 : 0, borderTopColor: line },
                    pressed && s.pressed,
                  ]}
                >
                  <View style={[s.wrap, { justifyContent: 'space-between' }]}>
                    <Text style={s.small}>{number}</Text>
                    <View style={s.row}>
                      <Glyph name="clock" color={color} />
                      <Text style={[s.small, { color }]}>{time}</Text>
                    </View>
                  </View>
                  <Text
                    numberOfLines={2}
                    style={[s.text, { fontSize: 15, lineHeight: 21, fontWeight: '500' }]}
                  >
                    {text}
                  </Text>
                  <Text style={s.small}>
                    {escalated(ticket) ? 'Эскалировано · ' : ''}
                    {label}
                  </Text>
                </Pressable>
              )
            })}
          </View>
        </>
      )}
    </ScrollView>
  )
}

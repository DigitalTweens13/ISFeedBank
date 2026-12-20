import React, { useMemo, useRef, useState } from 'react'
import { FlatList, Pressable, Text, TextInput, View } from 'react-native'
import {
  caseFields,
  caseLabels,
  fieldKeys,
  caseRegistry,
  type CaseSelection,
  type CaseField,
} from './caseRegistry'
import {
  directions,
  escalated,
  overdue,
  shortId,
  stamp,
  statuses,
  type Profile,
  type Ticket,
} from './flow'
import { orderOptions, ownerQueue, remaining, type Order } from './owner'
import { s, blue, ink, gray, red, ice, Badge, Button, Choice, Glyph, Sheet } from './Controls'
import { Control } from './HeadControl'
import { ownerLabel } from './control'
import { Inbox } from './Inbox'
import type { Queued } from './backend'

function TicketRow({
  row,
  now,
  open,
  notice,
  queued,
  showOwner,
}: {
  row: Ticket
  now: number
  open: () => void
  notice?: string
  queued?: Queued
  showOwner: boolean
}) {
  const left = remaining(row, now)
  const raised = escalated(row) && row.status !== 'escalated'
  const number = '№ ' + shortId(row.case_id)
  const preview = row.preview || row.review_text || directions[row.direction]
  const time =
    left ??
    (row.first_reaction_at
      ? 'Взято в работу · ' + stamp(row.first_reaction_at)
      : 'Создано · ' + stamp(row.created_at))
  const info = queued
    ? queued.delivery === 'uncertain'
      ? 'Отправка не подтверждена'
      : 'Изменение в очереди'
    : notice
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={[
        number,
        statuses[row.status],
        raised ? 'Была эскалация' : '',
        preview,
        time,
        info,
      ]
        .filter(Boolean)
        .join(' · ')}
      onPress={open}
      style={({ pressed }) => [s.card, { marginBottom: 10, gap: 10 }, pressed && s.pressed]}
    >
      <View style={s.row}>
        <Text style={[s.hint, s.fill]}>{number}</Text>
        <Badge state={row.status} />
      </View>
      <Text
        numberOfLines={2}
        style={[s.text, { fontWeight: '500', letterSpacing: -0.2, lineHeight: 22 }]}
      >
        {preview}
      </Text>
      {(raised || showOwner) && (
        <Text style={s.small}>
          {[raised ? 'Была эскалация' : '', showOwner ? ownerLabel(row.owner_id, row.direction) : '']
            .filter(Boolean)
            .join(' · ')}
        </Text>
      )}
      <View style={s.row}>
        <Glyph name="clock" color={left && overdue(row, now) ? red : gray} />
        <Text style={[s.fill, s.hint, !!left && overdue(row, now) && { color: red }]}>{time}</Text>
        <Glyph name="right" />
      </View>
      {!!info && <Text style={s.link}>{info}</Text>}
    </Pressable>
  )
}
export type QueueProps = {
  items: Ticket[]
  profile: Profile
  open: (id: string) => void
  queue: Queued[]
  notices: Record<string, string>
  ready: boolean
  offline: boolean
  loading: boolean
  error: string
  now: number
}
type ListSettings = { selection: CaseSelection; focusSearch: boolean }
export function Queue(props: QueueProps) {
  const isOwner = props.profile.role === 'product_owner'
  const [registry, setRegistry] = useState<ListSettings | null>(null)
  function showList(selection: CaseSelection = {}, focusSearch = false) {
    setRegistry({ selection, focusSearch })
  }
  const Start = isOwner ? Inbox : Control
  return (
    <>
      <View
        style={{ backgroundColor: 'white', paddingHorizontal: 16, paddingTop: 3, paddingBottom: 10 }}
      >
        <View style={{ backgroundColor: '#eef3fc', padding: 3, borderRadius: 16, flexDirection: 'row' }}>
          {[isOwner ? 'Моя очередь' : 'Контроль', 'Все обращения'].map((title, index) => {
            const selected = Number(!!registry) === index
            return (
              <Pressable
                key={title}
                accessibilityRole="tab"
                accessibilityState={{ selected }}
                style={[s.fill, s.hit, { borderRadius: 13 }, selected && { backgroundColor: 'white' }]}
                onPress={() => {
                  if (!selected) {
                    if (index === 0) setRegistry(null)
                    else showList()
                  }
                }}
              >
                <Text style={{ fontWeight: '600', color: selected ? blue : gray, fontSize: 14 }}>
                  {title}
                </Text>
              </Pressable>
            )
          })}
        </View>
      </View>
      {registry ? <Registry {...props} initial={registry} /> : <Start {...props} showList={showList} />}
    </>
  )
}
function Registry({
  initial,
  items,
  profile,
  open,
  queue,
  notices,
  ready,
  offline,
  loading,
  error,
  now,
}: QueueProps & { initial?: ListSettings }) {
  const { direction, role, owner } = profile
  const isOwner = role === 'product_owner'
  const [selection, setSelection] = useState<CaseSelection>(initial?.selection ?? {})
  const [order, setOrder] = useState<Order>('urgent')
  const [term, search] = useState('')
  const [panel, setPanel] = useState<'filters' | 'order' | null>(null)
  const ref = useRef<FlatList<Ticket>>(null)
  const rows = useMemo(
    () => ownerQueue(items, { direction, owner, role }, order),
    [items, direction, owner, role, order],
  )
  const { list, options, applied, multipleOwners } = useMemo(
    () => caseRegistry(rows, { direction, owner, role }, selection, term, false, now),
    [rows, direction, owner, role, selection, term, now],
  )
  const active = fieldKeys.filter((k) => applied[k])
  function top() {
    ref.current?.scrollToOffset({ offset: 0, animated: false })
  }
  function reset() {
    search('')
    setSelection({})
    top()
  }
  function field(key: CaseField) {
    const names = caseLabels[key]
    const values = Object.keys(names).filter((v) => options[key].has(v) || v === selection[key])
    if (!values.length) return null
    return (
      <View style={{ gap: 8 }}>
        <Text style={{ fontWeight: '600', color: ink, fontSize: 15 }}>{caseFields[key]}</Text>
        <View style={s.wrap}>
          {values.map((v) => (
            <Choice
              key={v}
              title={names[v]}
              active={v === selection[key]}
              onPress={() => {
                setSelection({ ...selection, [key]: selection[key] === v ? undefined : v })
                top()
              }}
            />
          ))}
        </View>
      </View>
    )
  }
  const count = list.length.toLocaleString('ru-RU')
  return (
    <>
      <View
        style={{
          paddingHorizontal: 16,
          paddingTop: 10,
          paddingBottom: 14,
          gap: 14,
          backgroundColor: 'white',
          borderBottomLeftRadius: 22,
          borderBottomRightRadius: 22,
        }}
      >
        <View style={{ gap: 3 }}>
          <View style={s.row}>
            <Text accessibilityRole="header" style={s.title}>
              Обращения
            </Text>
            {ready && <Text style={{ color: gray, fontSize: 18, fontWeight: '500' }}>{count}</Text>}
          </View>
          <Text style={s.hint}>{directions[direction]}</Text>
        </View>
        <View style={s.row}>
          <View
            style={[
              s.row,
              s.fill,
              { backgroundColor: '#f2f5fa', borderRadius: 14, minHeight: 46, paddingLeft: 14, gap: 12 },
            ]}
          >
            <Glyph name="search" />
            <TextInput
              value={term}
              accessibilityLabel="Поиск по номеру или тексту"
              placeholder="Номер или текст"
              placeholderTextColor={gray}
              style={[s.fill, { fontSize: 16, color: ink, paddingVertical: 11 }]}
              autoFocus={initial?.focusSearch}
              autoCapitalize="none"
              autoCorrect={false}
              returnKeyType="search"
              onChangeText={(value) => {
                search(value)
                top()
              }}
            />
            {!!term && (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Очистить поиск"
                onPress={() => {
                  search('')
                  top()
                }}
                style={s.hit}
              >
                <Glyph name="close" />
              </Pressable>
            )}
          </View>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Фильтры"
            onPress={() => setPanel('filters')}
            style={({ pressed }) => [
              s.hit,
              { width: 46, height: 46, backgroundColor: active.length ? blue : ice, borderRadius: 14 },
              pressed && s.pressed,
            ]}
          >
            <Glyph name="filter" color={active.length ? 'white' : blue} />
          </Pressable>
        </View>
        {!!active.length && (
          <View style={s.wrap}>
            {active.map((k) => (
              <Pressable
                key={k}
                accessibilityRole="button"
                accessibilityLabel={'Убрать фильтр ' + caseLabels[k][applied[k]!]}
                onPress={() => {
                  setSelection({ ...selection, [k]: undefined })
                  top()
                }}
                style={[
                  s.row,
                  { backgroundColor: ice, paddingHorizontal: 10, minHeight: 38, borderRadius: 12 },
                ]}
              >
                <Text style={s.link}>{caseLabels[k][applied[k]!]}</Text>
                <Glyph name="close" color={blue} />
              </Pressable>
            ))}
          </View>
        )}
      </View>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Порядок обращений"
        onPress={() => setPanel('order')}
        style={[s.row, { alignSelf: 'flex-start', paddingHorizontal: 20, minHeight: 46 }]}
      >
        <Text style={[s.hint, { fontWeight: '500' }]}>{orderOptions[order]}</Text>
        <Glyph name="down" />
      </Pressable>
      <FlatList
        ref={ref}
        data={list}
        keyExtractor={(row) => row.case_id}
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode="on-drag"
        initialNumToRender={6}
        windowSize={5}
        maxToRenderPerBatch={8}
        contentContainerStyle={{
          paddingHorizontal: 14,

          paddingBottom: 18,
        }}
        renderItem={({ item }) => (
          <TicketRow
            row={item}
            now={now}
            open={() => open(item.case_id)}
            queued={queue.find((q) => q.caseId === item.case_id)}
            notice={notices[item.case_id]}
            showOwner={!isOwner || multipleOwners}
          />
        )}
        ListEmptyComponent={
          error ? null : (
            <View style={s.card}>
              <Text style={s.text}>
                {!ready && offline
                  ? 'Нет сохранённых данных'
                  : loading
                    ? 'Загрузка…'
                    : 'По выбранным условиям обращений нет.'}
              </Text>
              {(!!term || active.length > 0) && <Button title="Сбросить фильтры" onPress={reset} />}
            </View>
          )
        }
      />
      {panel === 'filters' && (
        <Sheet
          title="Фильтры"
          close={() => setPanel(null)}
          footer={<Button primary title={'Показать · ' + count} onPress={() => setPanel(null)} />}
        >
          {field('status')}
          {field('focus')}
          {field('flag')}
          {multipleOwners && field('mine')}
          {!list.length && <Text style={s.hint}>По выбранным условиям обращений нет.</Text>}
          {(!!term || active.length > 0) && <Button title="Сбросить" onPress={reset} />}
        </Sheet>
      )}
      {panel === 'order' && (
        <Sheet title="Сортировка" close={() => setPanel(null)}>
          {(Object.keys(orderOptions) as Order[]).map((key) => (
            <Choice
              key={key}
              title={orderOptions[key]}
              active={order === key}
              onPress={() => {
                setOrder(key)
                setPanel(null)
                top()
              }}
            />
          ))}
        </Sheet>
      )}
    </>
  )
}

import React from 'react'
import {
  ActivityIndicator,
  Image,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'
import { statuses, type State } from './flow'

export const blue = '#2355d7',
  ink = '#10213e',
  gray = '#566780',
  paper = '#f4f7fc',
  ice = '#ebf2ff',
  red = '#b33245',
  line = '#e5ebf3'
export const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: paper },
  row: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  wrap: { flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
  fill: { flex: 1, minWidth: 0 },
  bar: {
    minHeight: 55,
    paddingHorizontal: 16,
    backgroundColor: 'white',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 2,
  },
  page: { paddingHorizontal: 16, paddingTop: 14, paddingBottom: 24, gap: 12 },
  card: { padding: 17, borderRadius: 20, backgroundColor: 'white', gap: 12 },
  title: { fontSize: 29, lineHeight: 35, fontWeight: '700', letterSpacing: -1.1, color: ink },
  heading: { fontSize: 18, fontWeight: '600', letterSpacing: -0.35, color: ink },
  text: { fontSize: 16, lineHeight: 23, color: ink },
  hint: { fontSize: 14, lineHeight: 20, color: gray },
  small: { fontSize: 13, lineHeight: 18, color: gray },
  link: { fontSize: 15, fontWeight: '500', color: blue },
  action: { fontSize: 16, fontWeight: '600', color: blue, textAlign: 'center' },
  notice: { padding: 14, backgroundColor: ice, borderRadius: 14, gap: 6 },
  bottom: {
    paddingHorizontal: 16,
    paddingVertical: 12,
    backgroundColor: 'white',
    borderTopWidth: 1,
    borderTopColor: line,
    gap: 10,
  },
  button: {
    minHeight: 48,
    paddingHorizontal: 15,
    paddingVertical: 11,
    borderRadius: 15,
    backgroundColor: ice,
    justifyContent: 'center',
    alignItems: 'center',
  },
  choice: {
    minHeight: 44,
    paddingHorizontal: 13,
    paddingVertical: 10,
    borderRadius: 14,
    backgroundColor: paper,
    justifyContent: 'center',
  },
  active: { backgroundColor: blue },
  white: { color: 'white' },
  hit: { minHeight: 44, minWidth: 44, justifyContent: 'center', alignItems: 'center' },
  pressed: { opacity: 0.64 },
  disabled: { opacity: 0.45 },
  input: {
    borderWidth: 1,
    borderColor: '#ccd7e5',
    color: ink,
    borderRadius: 14,
    padding: 12,
    minHeight: 72,
    fontSize: 16,
    textAlignVertical: 'top',
  },
})
export function Button({
  title,
  onPress,
  primary,
  disabled,
  danger,
}: {
  title: string
  onPress: () => void
  primary?: boolean
  disabled?: boolean
  danger?: boolean
}) {
  return (
    <Pressable
      accessibilityRole="button"
      disabled={disabled}
      accessibilityState={{ disabled: !!disabled }}
      onPress={onPress}
      style={({ pressed }) => [
        s.button,
        primary && s.active,
        danger && { backgroundColor: '#fff0f2' },
        disabled && s.disabled,
        pressed && s.pressed,
      ]}
    >
      <Text style={[s.action, primary && s.white, danger && { color: red }]}>{title}</Text>
    </Pressable>
  )
}
export function Choice({
  title,
  onPress,
  active,
  disabled,
}: {
  title: string
  onPress: () => void
  active: boolean
  disabled?: boolean
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected: active, disabled: !!disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [
        s.choice,
        active && s.active,
        pressed && s.pressed,
        disabled && s.disabled,
      ]}
    >
      <Text style={[{ fontSize: 15, fontWeight: '500', color: ink }, active && s.white]}>{title}</Text>
    </Pressable>
  )
}
export function Badge({ state }: { state: State }) {
  const [fg, bg] = {
    new: [blue, ice],
    in_progress: ['#875211', '#fff4dc'],
    on_review: ['#6740ae', '#f3eeff'],
    escalated: [red, '#fff0f2'],
    closed: ['#1b6c66', '#e3f6f1'],
    rejected: [gray, paper],
  }[state]
  return (
    <View
      style={[
        s.row,
        { backgroundColor: bg, borderRadius: 10, paddingHorizontal: 10, paddingVertical: 5, gap: 6 },
      ]}
    >
      <View style={{ width: 6, height: 6, borderRadius: 4, backgroundColor: fg }} />
      <Text style={{ fontWeight: '600', fontSize: 13, color: fg }}>{statuses[state]}</Text>
    </View>
  )
}
export function Logo() {
  return (
    <View style={[s.row, s.fill, { gap: 6 }]}>
      {Platform.OS === 'web' ? (
        <Image source={{ uri: '../logo.svg' }} style={{ width: 27, height: 27 }} />
      ) : (
        <Text style={{ color: blue, fontSize: 28, fontWeight: '800' }}>❝</Text>
      )}
      <Text style={{ fontWeight: '700', fontSize: 19, letterSpacing: -0.7, color: ink }}>
        ISFeedBank
      </Text>
    </View>
  )
}
export function Glyph({
  name,
  color = gray,
}: {
  name: 'filter' | 'clock' | 'search' | 'right' | 'close' | 'down'
  color?: string
}) {
  const border = { borderColor: color, borderWidth: 1.7 },
    stroke = { height: 1.8, borderRadius: 2, backgroundColor: color }
  if (name === 'filter')
    return (
      <View accessible={false} style={{ width: 19, gap: 6 }}>
        {[3, 10].map((left) => (
          <View key={left} style={stroke}>
            <View
              style={{
                position: 'absolute',
                top: -2.7,
                left,
                width: 7,
                height: 7,
                borderRadius: 5,
                backgroundColor: color,
              }}
            />
          </View>
        ))}
      </View>
    )
  if (name === 'right' || name === 'down')
    return (
      <View
        accessible={false}
        style={{
          width: 9,
          height: 9,
          margin: 4,
          borderRightWidth: 1.7,
          borderTopWidth: 1.7,
          borderColor: color,
          transform: [{ rotate: name === 'down' ? '135deg' : '45deg' }],
        }}
      />
    )
  if (name === 'close')
    return (
      <View accessible={false} style={{ width: 20, height: 20, justifyContent: 'center' }}>
        {['45deg', '-45deg'].map((rotate) => (
          <View
            key={rotate}
            style={[
              stroke,
              { width: 19, position: 'absolute', transform: [{ rotate: rotate as '45deg' | '-45deg' }] },
            ]}
          />
        ))}
      </View>
    )
  return (
    <View accessible={false} style={{ width: 15, height: 15, ...border, borderRadius: 9 }}>
      {name === 'search' ? (
        <View
          style={[
            stroke,
            {
              width: 8,
              position: 'absolute',
              bottom: -2.6,
              right: -6,
              transform: [{ rotate: '45deg' }],
            },
          ]}
        />
      ) : (
        <View
          style={{
            position: 'absolute',
            left: 5,
            top: 2,
            width: 4,
            height: 4,
            borderLeftWidth: 1.4,
            borderBottomWidth: 1.4,
            borderColor: color,
          }}
        />
      )}
    </View>
  )
}
// Metro resolves bundled images to asset IDs, esbuild embeds them as data URLs.
const refreshAsset = require('./assets/refresh.png')
const refreshSource = typeof refreshAsset === 'string' ? { uri: refreshAsset } : refreshAsset

export function Refresh({
  loading,
  disabled,
  onPress,
}: {
  loading: boolean
  disabled: boolean
  onPress: () => void
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel="Обновить"
      accessibilityState={{ busy: loading, disabled: loading || disabled }}
      disabled={loading || disabled}
      onPress={onPress}
      style={({ pressed }) => [s.hit, pressed && s.pressed, disabled && s.disabled]}
    >
      {loading ? (
        <ActivityIndicator color={blue} size="small" />
      ) : (
        <Image
          accessible={false}
          fadeDuration={0}
          source={refreshSource}
          style={{ width: 22, height: 22 }}
        />
      )}
    </Pressable>
  )
}
export function Sheet({
  title,
  close,
  children,
  footer,
}: {
  title: string
  close: () => void
  children: React.ReactNode
  footer?: React.ReactNode
}) {
  return (
    <Modal transparent animationType="fade" onRequestClose={close} visible>
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={{ flex: 1, justifyContent: 'flex-end', backgroundColor: '#0a1d3d59' }}
      >
        <Pressable accessible={false} style={StyleSheet.absoluteFill} onPress={close} />
        <SafeAreaView
          edges={['bottom']}
          style={{
            backgroundColor: 'white',
            borderTopLeftRadius: 26,
            borderTopRightRadius: 26,
            maxHeight: '92%',
            paddingTop: 10,
          }}
        >
          <View
            style={{
              alignSelf: 'center',
              height: 4,
              width: 36,
              borderRadius: 3,
              backgroundColor: '#dce3ee',
            }}
          />
          <View style={[s.row, { paddingHorizontal: 20, paddingVertical: 6 }]}>
            <Text accessibilityRole="header" style={[s.heading, s.fill, { fontSize: 21 }]}>
              {title}
            </Text>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Закрыть"
              onPress={close}
              style={s.hit}
            >
              <Glyph name="close" />
            </Pressable>
          </View>
          <ScrollView
            keyboardShouldPersistTaps="handled"
            contentContainerStyle={{ gap: 14, paddingHorizontal: 20, paddingBottom: 22 }}
          >
            {children}
          </ScrollView>
          {footer && <View style={s.bottom}>{footer}</View>}
        </SafeAreaView>
      </KeyboardAvoidingView>
    </Modal>
  )
}

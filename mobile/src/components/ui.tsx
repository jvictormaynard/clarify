// Clarify iOS components. Screens compose these parts instead of local styles.
// Tokens live in design-system.ts; rules are in docs/design-system.md.
import { Children, createContext, isValidElement, useContext, useEffect, useRef, useState, type ComponentProps, type ReactNode, type Ref } from 'react';
import { AccessibilityInfo, ActivityIndicator, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, StyleSheet, Switch, Text, TextInput, useColorScheme, useWindowDimensions, View, type PressableProps, type StyleProp, type TextStyle, type ViewStyle } from 'react-native';
import Animated, { useAnimatedStyle, useSharedValue, withTiming } from 'react-native-reanimated';
import { SafeAreaView } from 'react-native-safe-area-context';
import { t } from '../i18n';
import colors from '../../../shared/ui-colors.json';
import { SymbolView, type SymbolViewProps } from 'expo-symbols';
import { DraftTextInput } from './draft-text-input';
import { cssEase, largeTextScale, motion, radius, size, space, titleMaxScale, type } from './design-system';

export { cssEase, largeTextScale, motion, radius, size, space, titleMaxScale, type } from './design-system';
type Symbol = SymbolViewProps['name'];

export function usePalette() {
  const dark = useColorScheme() === 'dark';
  const palette = colors[dark ? 'dark' : 'light'];
  return { dark, background: palette.background, card: palette.surface,
    text: palette.foreground, muted: palette.mutedForeground, line: palette.border, controlBorder: palette.controlBorder,
    warning: palette.warning, warningSoft: palette.warningSurface,
    accent: palette.accent, accentSoft: palette.accentSurface, danger: palette.destructive,
    brand: palette.brand, success: palette.success };
}

// True at the accessibility text sizes (AX1 and larger). Rows that put text next to
// controls stack them at these sizes so that the text keeps the full width.
export function useLargeText() {
  return useWindowDimensions().fontScale >= largeTextScale;
}

export function useReducedMotion() {
  return useMotionPreference() ?? true;
}

// A one-time illustration needs to distinguish an unknown preference from a
// request for the final frame. Other controls default to reduced motion.
export function useMotionPreference() {
  const [reduced, setReduced] = useState<boolean | null>(null);
  useEffect(() => {
    let active = true;
    void AccessibilityInfo.isReduceMotionEnabled().then(value => { if (active) setReduced(value); }).catch(() => { if (active) setReduced(true); });
    const subscription = AccessibilityInfo.addEventListener('reduceMotionChanged', setReduced);
    return () => { active = false; subscription.remove(); };
  }, []);
  return reduced;
}

// Press feedback for buttons and icon controls: scale on touch-down, fast release.
// Reduce Motion replaces the scale with an opacity change.
export function PressableScale({ style, children, disabled, onPressIn, onPressOut, ...props }: Omit<PressableProps, 'style' | 'children'> & {
  style?: StyleProp<ViewStyle>; children: ReactNode;
}) {
  const reduced = useReducedMotion();
  const [pressed, setPressed] = useState(false);
  const active = pressed && !disabled;
  return <Pressable hitSlop={4} pressRetentionOffset={16} {...props} disabled={disabled}
    onPressIn={event => { setPressed(true); onPressIn?.(event); }} onPressOut={event => { setPressed(false); onPressOut?.(event); }}>
    <Animated.View style={[style, {
      opacity: disabled ? 0.4 : active && reduced ? motion.reducedPressOpacity : 1,
      transform: [{ scale: active && !reduced ? motion.pressScale : 1 }],
      transitionProperty: ['transform', 'opacity'], transitionDuration: active ? motion.press : motion.release, transitionTimingFunction: cssEase.out,
    }]}>{children}</Animated.View>
  </Pressable>;
}

// Row highlight: the tint appears at once on touch-down and fades on release, like UIKit tables.
function RowPressable({ style, children, disabled, onPressIn, onPressOut, ...props }: Omit<PressableProps, 'style' | 'children'> & {
  style?: StyleProp<ViewStyle>; children: ReactNode;
}) {
  const c = usePalette();
  const [pressed, setPressed] = useState(false);
  const active = pressed && !disabled;
  return <Pressable pressRetentionOffset={16} {...props} disabled={disabled}
    onPressIn={event => { setPressed(true); onPressIn?.(event); }} onPressOut={event => { setPressed(false); onPressOut?.(event); }}>
    <Animated.View style={[style, {
      backgroundColor: active ? c.accentSoft : 'transparent',
      transitionProperty: 'backgroundColor', transitionDuration: active ? 0 : motion.state, transitionTimingFunction: cssEase.out,
    }]}>{children}</Animated.View>
  </Pressable>;
}

// Fades and lifts new step content. Reduce Motion keeps only the fade.
export function StepContent({ step, children, style }: { step: string; children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const reduced = useReducedMotion();
  const progress = useSharedValue(1);
  const previous = useRef(step);
  useEffect(() => {
    if (previous.current === step) return;
    previous.current = step;
    progress.set(0);
    progress.set(withTiming(1, { duration: motion.enter, easing: motion.easeOut }));
  }, [step, progress]);
  const offset = reduced ? 0 : motion.enterOffset;
  const animated = useAnimatedStyle(() => ({
    opacity: progress.get(),
    transform: [{ translateY: (1 - progress.get()) * offset }],
  }));
  return <Animated.View style={[{ gap: space.xl }, animated, style]}>{children}</Animated.View>;
}

export function KeyboardPage({ children, contentContainerStyle }: { children: ReactNode; contentContainerStyle?: StyleProp<ViewStyle> }) {
  return <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
    <ScrollView testID="app.keyboard-page" style={{ flex: 1 }} contentContainerStyle={[ui.content, { flexGrow: 1 }, contentContainerStyle]}
      contentInsetAdjustmentBehavior="automatic" keyboardShouldPersistTaps="handled" keyboardDismissMode="interactive">
      {children}
    </ScrollView>
  </KeyboardAvoidingView>;
}

export function Card({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const c = usePalette();
  return <View style={[ui.card, { backgroundColor: c.card, borderColor: c.line }, style]}>{children}</View>;
}

export function Title({ children, subtitle }: { children: ReactNode; subtitle?: string }) {
  const c = usePalette();
  return <View style={ui.heading}><Text accessibilityRole="header" maxFontSizeMultiplier={titleMaxScale} style={[ui.title, { color: c.text }]}>{children}</Text>{subtitle && <Text style={[ui.body, { color: c.muted }]}>{subtitle}</Text>}</View>;
}

export const ButtonSurface = createContext<'default' | 'image'>('default');

// One button shape. primary fills with the foreground color; the default is a quiet filled button.
export function Button({ children, onPress, disabled = false, destructive = false, loading = false, primary = false, testID }: {
  children: string; onPress: () => void; disabled?: boolean; destructive?: boolean; loading?: boolean; primary?: boolean; testID?: string;
}) {
  const c = usePalette();
  const onImage = useContext(ButtonSurface) === 'image';
  const background = onImage ? colors.light.surface : primary ? c.text : c.accentSoft;
  const color = onImage ? colors.light.foreground : primary ? c.background : destructive ? c.danger : c.text;
  return <PressableScale testID={testID} accessibilityRole="button" accessibilityState={{ disabled: disabled || loading, busy: loading }}
    disabled={disabled || loading} onPress={onPress} style={[ui.button, { backgroundColor: background, paddingHorizontal: loading ? size.touch : space.lg }]}>
    <Text style={[ui.buttonText, { color, opacity: loading ? 0.6 : 1 }]}>{children}</Text>
    {loading && <ActivityIndicator size="small" color={color} style={{ position: 'absolute', right: space.md }} />}
  </PressableScale>;
}

export function TextButton({ children, onPress, disabled = false, testID, expanded, destructive = false }: {
  children: string; onPress: () => void; disabled?: boolean; testID?: string; expanded?: boolean; destructive?: boolean;
}) {
  const c = usePalette();
  return <PressableScale testID={testID} accessibilityRole="button" accessibilityState={{ disabled, expanded }} disabled={disabled} onPress={onPress}
    style={{ minHeight: size.touch, paddingHorizontal: space.xs, alignItems: 'center', justifyContent: 'center' }}>
    <Text style={[ui.body, { color: destructive ? c.danger : c.text, fontWeight: '600' }]}>{children}</Text>
  </PressableScale>;
}

// A 44-point icon control. filled draws a round tinted background (close, back).
export function IconButton({ icon, label, onPress, disabled = false, filled = false, testID, expanded, tint }: {
  icon: Symbol; label: string; onPress: () => void; disabled?: boolean; filled?: boolean; testID?: string; expanded?: boolean; tint?: string;
}) {
  const c = usePalette();
  return <PressableScale testID={testID} accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ disabled, expanded }}
    disabled={disabled} onPress={onPress} style={{ width: size.touch, height: size.touch, alignItems: 'center', justifyContent: 'center' }}>
    <View style={filled ? { width: 32, height: 32, borderRadius: radius.round, backgroundColor: c.accentSoft, alignItems: 'center', justifyContent: 'center' } : undefined}>
      <SymbolView name={icon} size={filled ? 14 : 21} weight={filled ? 'bold' : 'regular'} tintColor={tint ?? (filled ? c.muted : c.text)} accessible={false} />
    </View>
  </PressableScale>;
}

// A rounded square that holds a row glyph.
export function IconTile({ icon, size: tile = size.iconTile, tint, background }: { icon: Symbol; size?: number; tint?: string; background?: string }) {
  const c = usePalette();
  return <View style={{ width: tile, height: tile, borderRadius: tile > 36 ? radius.control : radius.icon, flexShrink: 0,
    backgroundColor: background ?? c.accentSoft, alignItems: 'center', justifyContent: 'center' }}>
    <SymbolView name={icon} size={Math.round(tile * 0.56)} tintColor={tint ?? c.accent} accessible={false} />
  </View>;
}

export const ui = StyleSheet.create({
  content: { width: '100%', maxWidth: size.contentMax, alignSelf: 'center', paddingHorizontal: space.lg, paddingTop: space.md, paddingBottom: space.xxl + space.xs, gap: space.xl },
  heading: { gap: space.xs }, title: type.largeTitle,
  section: type.headline,
  body: type.body, small: type.footnote,
  card: { borderCurve: 'continuous', borderRadius: radius.card, borderWidth: StyleSheet.hairlineWidth, padding: space.md, gap: space.sm },
  row: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: space.sm },
  button: { borderCurve: 'continuous', minHeight: size.control, paddingVertical: space.sm, borderRadius: radius.control, alignItems: 'center', justifyContent: 'center' },
  buttonText: { textAlign: 'center', fontSize: 16, lineHeight: 21, fontWeight: '600' },
  input: { minHeight: size.control, borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.control, paddingHorizontal: 14, paddingVertical: 13, fontSize: 16, lineHeight: 21 },
});

export function ScreenHeader({ title, subtitle, action }: { title: string; subtitle?: string; action?: ReactNode }) {
  const large = useLargeText();
  return <View style={[ui.row, large && { flexDirection: 'column-reverse', alignItems: 'stretch', gap: space.xxs }]}>
    <View style={!large && { flex: 1 }}><Title subtitle={subtitle}>{title}</Title></View>
    {action && <View style={{ alignSelf: large ? 'flex-end' : 'center' }}>{action}</View>}
  </View>;
}

// Rows mark themselves so Group can draw separators between consecutive rows.
type RowComponent = { groupRow?: true; inset?: (props: Record<string, unknown>) => number };
const rowIndent = space.md + size.iconTile + space.sm;
function rowInset(element: ReactNode) {
  if (!isValidElement(element)) return null;
  const kind = element.type as RowComponent;
  return kind.groupRow ? kind.inset?.(element.props as Record<string, unknown>) ?? space.md : null;
}

// An inset grouped list: rows sit edge to edge with hairline separators. Other content gets padding.
export function Group({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const c = usePalette();
  const large = useLargeText();
  const items = Children.toArray(children);
  return <View style={[ui.card, { backgroundColor: c.card, borderColor: c.line, paddingVertical: space.xxs, gap: 0, overflow: 'hidden' }, style]}>
    {items.map((item, index) => {
      const inset = rowInset(item);
      const before = index > 0 ? rowInset(items[index - 1]) : null;
      return <View key={isValidElement(item) && item.key != null ? item.key : index}>
        {inset !== null && before !== null && <View style={{ marginRight: -space.md }}><Divider inset={large ? 0 : Math.max(inset, before) - space.md} /></View>}
        {inset !== null ? item : <View style={{ paddingVertical: space.sm - space.xxs }}>{item}</View>}
      </View>;
    })}
  </View>;
}

export function Section({ title, detail, children }: { title: string; detail?: string; children: ReactNode }) {
  const c = usePalette();
  // Padding sits on a View, not on the Text: padded Text can clip its last line at large sizes.
  return <View style={{ gap: space.xs }}>
    <View style={{ paddingHorizontal: space.xxs }}><Text accessibilityRole="header" style={[type.label, { color: c.text }]}>{title}</Text></View>
    <Group>{children}</Group>
    {detail && <View style={{ paddingHorizontal: space.xxs }}><Text style={[ui.small, { color: c.muted }]}>{detail}</Text></View>}
  </View>;
}

const rowFrame: ViewStyle = { marginHorizontal: -space.md, paddingHorizontal: space.md, flexDirection: 'row', alignItems: 'center', gap: space.sm };

export function NavigationRow({ title, detail, icon, onPress, testID, disabled = false }: { title: string; detail?: string; icon: Symbol; onPress: () => void; testID?: string; disabled?: boolean }) {
  const c = usePalette();
  const large = useLargeText();
  return <RowPressable testID={testID} accessibilityRole="button" accessibilityLabel={[title, detail].filter(Boolean).join(', ')}
    accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
    style={[rowFrame, large && { gap: space.xxs, paddingHorizontal: space.sm }, { minHeight: size.row, paddingVertical: space.sm - space.xxs, opacity: disabled ? 0.4 : 1 }]}>
    {!large && <IconTile icon={icon} />}
    <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
      <Text style={[type.row, { color: c.text }]}>{title}</Text>
      {detail && <Text style={[type.callout, { color: c.muted }]}>{detail}</Text>}
    </View>
    <SymbolView name="chevron.right" size={13} weight="semibold" tintColor={c.muted} accessible={false} />
  </RowPressable>;
}
(NavigationRow as RowComponent).groupRow = true;
(NavigationRow as RowComponent).inset = () => rowIndent;

// opens: the choice needs a value from a list. The row shows a chevron and opens a picker
// sheet; the choice is saved only when the user picks a value there.
export function ChoiceRow({ title, detail, selected, disabled = false, onPress, testID, opens, hint }: {
  title: string; detail?: string; selected: boolean; disabled?: boolean; onPress: () => void; testID?: string; opens?: boolean; hint?: string;
}) {
  const c = usePalette();
  return <RowPressable testID={testID} accessibilityRole="radio" accessibilityLabel={[title, detail].filter(Boolean).join(', ')} accessibilityHint={hint}
    accessibilityState={{ selected, checked: selected, disabled }} disabled={disabled} onPress={onPress}
    style={[rowFrame, { minHeight: size.row, paddingVertical: space.sm, opacity: disabled ? 0.45 : 1 }]}>
    <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
      <Text style={[selected ? type.headline : type.row, { color: c.text }]}>{title}</Text>
      {detail && <Text style={[ui.small, { color: c.muted }]}>{detail}</Text>}
    </View>
    <View style={{ width: 22, alignItems: 'center' }}>
      {selected && <SymbolView name="checkmark" tintColor={c.brand} size={17} weight="semibold" accessible={false} />}
    </View>
    {opens && <SymbolView name="chevron.right" size={13} weight="semibold" tintColor={c.muted} accessible={false} />}
  </RowPressable>;
}
(ChoiceRow as RowComponent).groupRow = true;

// A labeled native switch in a row. The switch keeps its iOS appearance.
export function ToggleRow({ title, detail, icon, value, onValueChange, disabled = false, testID, accessibilityLabel }: {
  title: string; detail?: string; icon?: Symbol; value: boolean; onValueChange: (value: boolean) => void; disabled?: boolean; testID?: string; accessibilityLabel?: string;
}) {
  const c = usePalette();
  const large = useLargeText();
  const control = <Switch testID={testID} accessibilityLabel={accessibilityLabel ?? title} value={value} disabled={disabled} onValueChange={onValueChange} />;
  // At accessibility sizes the switch moves under the text, so the text keeps the row width.
  return <View style={[rowFrame, { minHeight: size.row, paddingVertical: space.sm - space.xxs, alignItems: large ? 'flex-start' : 'center' }]}>
    {icon && <IconTile icon={icon} />}
    <View style={{ flex: 1, minWidth: 0, gap: large ? space.xs : 2 }}>
      <Text style={[type.row, { color: c.text }]}>{title}</Text>
      {detail && <Text style={[ui.small, { color: c.muted }]}>{detail}</Text>}
      {large && <View style={{ alignSelf: 'flex-start' }}>{control}</View>}
    </View>
    {!large && <View style={{ alignSelf: 'center' }}>{control}</View>}
  </View>;
}
(ToggleRow as RowComponent).groupRow = true;
(ToggleRow as RowComponent).inset = props => props.icon ? rowIndent : space.md;

// A full-width text action in a group, such as Sign out or Delete.
export function ActionRow({ title, onPress, destructive = false, disabled = false, loading = false, testID }: {
  title: string; onPress: () => void; destructive?: boolean; disabled?: boolean; loading?: boolean; testID?: string;
}) {
  const c = usePalette();
  const color = destructive ? c.danger : c.text;
  return <RowPressable testID={testID} accessibilityRole="button" accessibilityState={{ disabled, busy: loading }} disabled={disabled} onPress={onPress}
    style={[rowFrame, { minHeight: size.row, justifyContent: 'space-between', opacity: disabled && !loading ? 0.45 : 1 }]}>
    <Text style={[type.row, { color, fontWeight: '500' }]}>{title}</Text>
    {loading && <ActivityIndicator size="small" color={color} />}
  </RowPressable>;
}
(ActionRow as RowComponent).groupRow = true;

// A read-only fact in a group: a title with its value on the trailing side.
export function ValueRow({ title, value, muted = false, testID }: { title: string; value: string; muted?: boolean; testID?: string }) {
  const c = usePalette();
  const large = useLargeText();
  return <View testID={testID} accessible accessibilityLabel={`${title}, ${value}`}
    style={[rowFrame, { minHeight: size.row, justifyContent: 'space-between', paddingVertical: space.sm },
      large && { flexDirection: 'column', alignItems: 'stretch', gap: space.xxs }]}>
    <Text style={[type.row, { color: muted ? c.muted : c.text, flexShrink: 1 }]}>{title}</Text>
    <Text style={[type.callout, { color: c.muted }, !large && { maxWidth: '50%', textAlign: 'right' }]}>{value}</Text>
  </View>;
}
(ValueRow as RowComponent).groupRow = true;

export function EmptyState({ title, detail, icon, children }: { title: string; detail: string; icon?: Symbol; children?: ReactNode }) {
  const c = usePalette();
  return <View style={{ alignItems: 'center', gap: space.sm, paddingVertical: space.xxl, paddingHorizontal: space.md }}>
    {icon && <View style={{ width: 52, height: 52, borderRadius: radius.card, backgroundColor: c.accentSoft, alignItems: 'center', justifyContent: 'center', marginBottom: space.xxs }}>
      <SymbolView name={icon} size={24} tintColor={c.brand} accessible={false} />
    </View>}
    <Text accessibilityRole="header" style={[type.headline, { color: c.text, textAlign: 'center' }]}>{title}</Text>
    <Text style={[type.callout, { color: c.muted, textAlign: 'center', maxWidth: 320 }]}>{detail}</Text>
    {children}
  </View>;
}

// Status, warning or error text with its recovery action next to it.
export function Notice({ children, tone = 'info', icon, action, testID }: {
  children: ReactNode; tone?: 'info' | 'warning' | 'danger'; icon?: Symbol; testID?: string;
  action?: { label: string; onPress: () => void; disabled?: boolean; testID?: string };
}) {
  const c = usePalette();
  const color = tone === 'danger' ? c.danger : tone === 'warning' ? c.warning : c.muted;
  const glyph = icon ?? (tone === 'info' ? 'info.circle' : 'exclamationmark.triangle');
  return <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: space.sm, padding: 14, borderRadius: radius.control,
    backgroundColor: tone === 'warning' ? c.warningSoft : c.accentSoft }}>
    <SymbolView name={glyph} size={18} tintColor={color} accessible={false} style={{ marginTop: 1 }} />
    <View style={{ flex: 1, minWidth: 0, gap: space.xxs, alignItems: 'flex-start' }}>
      <Text testID={testID} accessibilityRole={tone === 'info' ? undefined : 'alert'} accessibilityLiveRegion="polite"
        style={[ui.small, { color: tone === 'info' ? c.text : color }]}>{children}</Text>
      {action && <Pressable testID={action.testID} accessibilityRole="button" disabled={action.disabled} onPress={action.onPress} hitSlop={10}
        style={({ pressed }) => ({ opacity: action.disabled ? 0.4 : pressed ? motion.reducedPressOpacity : 1 })}>
        <Text style={[ui.small, { color: c.text, fontWeight: '600' }]}>{action.label}</Text>
      </Pressable>}
    </View>
  </View>;
}

// A label above a native text field. The field keeps its own draft (see draft-text-input.tsx).
export function Field({ label, style, ...props }: ComponentProps<typeof DraftTextInput> & { label: string }) {
  const c = usePalette();
  return <View style={{ gap: space.xs - 2 }}>
    <Text style={[ui.small, { color: c.muted, fontWeight: '500' }]}>{label}</Text>
    <DraftTextInput selectionColor={c.text} placeholderTextColor={c.muted} accessibilityLabel={label} {...props}
      style={[ui.input, { color: c.text, borderColor: c.controlBorder, backgroundColor: c.card }, style as StyleProp<TextStyle>]} />
  </View>;
}

export function SearchField({ label, initialValue, onChangeText, inputRef }: { label: string; initialValue: string; onChangeText: (value: string) => void; inputRef?: Ref<TextInput> }) {
  const c = usePalette();
  return <View style={{ minHeight: size.touch, borderRadius: radius.control, backgroundColor: c.accentSoft, flexDirection: 'row', alignItems: 'center', paddingHorizontal: space.sm - 2, gap: space.xs - 2 }}>
    <SymbolView name="magnifyingglass" size={16} tintColor={c.muted} accessible={false} />
    <DraftTextInput inputRef={inputRef} selectionColor={c.text} accessibilityLabel={label} placeholder={label} placeholderTextColor={c.muted}
      initialValue={initialValue} onChangeText={onChangeText} autoCorrect={false} returnKeyType="search" clearButtonMode="while-editing"
      style={{ flex: 1, minHeight: size.touch, fontSize: 16, color: c.text }} />
  </View>;
}

export function NativeSheet({ visible, title, onClose, children }: { visible: boolean; title: string; onClose: () => void; children: ReactNode }) {
  const c = usePalette();
  const reduced = useReducedMotion();
  return <Modal visible={visible} presentationStyle="pageSheet" animationType={reduced ? 'none' : 'slide'} onRequestClose={onClose}>
    <View style={{ flex: 1, backgroundColor: c.background }}>
      <View style={[ui.row, { width: '100%', maxWidth: size.contentMax, alignSelf: 'center', paddingLeft: space.lg, paddingRight: space.sm, paddingTop: space.md, paddingBottom: space.xxs }]}>
        <Text accessibilityRole="header" maxFontSizeMultiplier={titleMaxScale} style={[type.title, { color: c.text, flex: 1 }]}>{title}</Text>
        <IconButton icon="xmark" label={t('Fechar')} filled onPress={onClose} />
      </View>
      <ScrollView contentContainerStyle={[ui.content, { paddingTop: space.sm }]} keyboardShouldPersistTaps="handled" automaticallyAdjustKeyboardInsets>{children}</ScrollView>
    </View>
  </Modal>;
}

export function TableRow({ children, first, last, onPress, disabled = false, accessibilityLabel }: {
  children: ReactNode; first: boolean; last: boolean; onPress?: () => void; disabled?: boolean; accessibilityLabel?: string;
}) {
  const c = usePalette();
  const frame: ViewStyle = { paddingHorizontal: space.md, paddingVertical: 14, minHeight: 60, gap: space.xxs + 2 };
  const shape: ViewStyle = { backgroundColor: c.card, overflow: 'hidden',
    borderTopLeftRadius: first ? radius.card : 0, borderTopRightRadius: first ? radius.card : 0,
    borderBottomLeftRadius: last ? radius.card : 0, borderBottomRightRadius: last ? radius.card : 0,
    borderColor: c.line, borderLeftWidth: StyleSheet.hairlineWidth, borderRightWidth: StyleSheet.hairlineWidth,
    borderTopWidth: first ? StyleSheet.hairlineWidth : 0, borderBottomWidth: last ? StyleSheet.hairlineWidth : 0 };
  const separator = !last && <View style={{ position: 'absolute', left: space.md, right: 0, bottom: 0, height: StyleSheet.hairlineWidth, backgroundColor: c.line }} />;
  if (!onPress) return <View accessible={false} style={shape}><View style={frame}>{children}</View>{separator}</View>;
  return <View style={shape}>
    <RowPressable accessibilityRole="button" accessibilityLabel={accessibilityLabel} disabled={disabled} onPress={onPress} style={frame}>{children}</RowPressable>
    {separator}
  </View>;
}

export function ModalHeader({ title, cancelLabel, saveLabel, onCancel, onSave, disabled, loading, busy = loading }: {
  title: string; cancelLabel: string; saveLabel: string; onCancel: () => void; onSave: () => void; disabled: boolean; loading: boolean; busy?: boolean;
}) {
  const c = usePalette();
  const compact = useWindowDimensions().width < 400;
  const stacked = useLargeText() || compact;
  const action = (label: string, onPress: () => void, blocked: boolean, saving = false, strong = false) =>
    <Pressable accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ disabled: blocked, busy: saving }} hitSlop={6}
      disabled={blocked} onPress={onPress} style={({ pressed }) => ({ minWidth: 84, maxWidth: stacked ? '50%' : '30%', minHeight: size.touch, paddingHorizontal: space.xs, alignItems: 'center', justifyContent: 'center', opacity: blocked && !saving ? 0.35 : pressed ? motion.reducedPressOpacity : 1 })}>
      <Text maxFontSizeMultiplier={titleMaxScale} style={[type.row, { color: strong ? c.brand : c.accent, fontWeight: strong ? '600' : '400', opacity: saving ? 0 : 1 }]}>{label}</Text>
      {saving && <ActivityIndicator color={c.accent} style={{ position: 'absolute' }} />}
    </Pressable>;
  const heading = <Text accessibilityRole="header" maxFontSizeMultiplier={titleMaxScale}
    style={[stacked ? type.title : type.headline, { color: c.text }, !stacked && { flex: 1, textAlign: 'center' }]}>{title}</Text>;
  return <View style={{ borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: c.line }}>
    <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: space.xs, minHeight: size.row }}>
      {action(cancelLabel, onCancel, busy)}
      {!stacked && heading}
      {action(saveLabel, onSave, disabled || loading, loading, true)}
    </View>
    {stacked && <View style={{ paddingHorizontal: space.lg, paddingBottom: space.sm }}>{heading}</View>}
  </View>;
}

// A modal page for an editor: native page sheet, header with Cancel and Save, scrolling content.
export function EditorSheet({ visible, onRequestClose, header, children }: { visible: boolean; onRequestClose: () => void; header: ReactNode; children: ReactNode }) {
  const c = usePalette();
  const reduced = useReducedMotion();
  return <Modal visible={visible} animationType={reduced ? 'none' : 'slide'} presentationStyle="pageSheet" onRequestClose={onRequestClose}>
    <SafeAreaView edges={['bottom']} style={{ flex: 1, backgroundColor: c.background }}>
      {header}
      <ScrollView automaticallyAdjustKeyboardInsets contentContainerStyle={[ui.content, { paddingTop: space.lg }]} keyboardShouldPersistTaps="handled">{children}</ScrollView>
    </SafeAreaView>
  </Modal>;
}

export function Divider({ inset = 0 }: { inset?: number } = {}) {
  const c = usePalette();
  return <View style={{ height: StyleSheet.hairlineWidth, marginLeft: inset, backgroundColor: c.line }} />;
}

// A short state label with a colored dot. Color is a signal; the text carries the meaning.
export function StatusPill({ tone, label, testID, align = 'flex-start' }: { tone: 'ok' | 'idle' | 'warning' | 'danger'; label: string; testID?: string; align?: 'flex-start' | 'center' }) {
  const c = usePalette();
  const dot = tone === 'ok' ? c.success : tone === 'warning' ? c.warning : tone === 'danger' ? c.danger : c.muted;
  return <View accessibilityLiveRegion="polite" style={{ flexDirection: 'row', alignItems: 'center', alignSelf: align, gap: 6,
    paddingHorizontal: 10, paddingVertical: 4, borderRadius: radius.round, backgroundColor: c.accentSoft }}>
    <View style={{ width: 7, height: 7, borderRadius: radius.round, backgroundColor: dot }} />
    <Text testID={testID} style={[type.label, { color: c.text }]}>{label}</Text>
  </View>;
}

// Numbered steps for a short setup task. Each step is one sentence.
export function Steps({ items }: { items: string[] }) {
  const c = usePalette();
  return <View style={[ui.card, { backgroundColor: c.card, borderColor: c.line, gap: space.md, paddingVertical: space.lg }]}>
    {items.map((item, index) => <View key={index} accessible accessibilityLabel={`${index + 1}. ${item}`} style={{ flexDirection: 'row', alignItems: 'flex-start', gap: space.sm }}>
      {/* The badge grows with the number up to the title limit, so large text does not clip it. */}
      <View style={{ minWidth: 26, minHeight: 26, paddingHorizontal: space.xxs, borderRadius: radius.round, backgroundColor: c.text, alignItems: 'center', justifyContent: 'center', marginTop: -2 }}>
        <Text maxFontSizeMultiplier={titleMaxScale} style={[type.label, { color: c.background, fontVariant: ['tabular-nums'] }]}>{index + 1}</Text>
      </View>
      <Text style={[ui.body, { color: c.text, flex: 1 }]}>{item}</Text>
    </View>)}
  </View>;
}

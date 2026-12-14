import { ImageBackground, Text, View } from 'react-native';
import colors from '../../../shared/ui-colors.json';
import { SymbolView } from 'expo-symbols';
import { PressableScale, radius, space, titleMaxScale, type } from './ui';

export const art = {
  dictionary: require('../../../shared/artwork/lexicon.webp'),
  snippets: require('../../../shared/artwork/fragments.webp'),
  writing: require('../../../shared/artwork/inflection.webp'),
  voice: require('../../../shared/artwork/resonance.webp'),
};

export function LibraryDestination({ kind, title, detail, onPress, testID }: {
  kind: 'dictionary' | 'snippets'; title: string; detail: string; onPress: () => void; testID: string;
}) {
  const ink = colors.dark.foreground;
  return <PressableScale accessibilityRole="button" accessibilityLabel={[title, detail].join(', ')}
    testID={testID} onPress={onPress} style={{ borderRadius: radius.hero, borderCurve: 'continuous', overflow: 'hidden' }}>
    <ImageBackground source={art[kind]} resizeMode="cover">
      <View style={{ backgroundColor: colors.dark.background + '88', padding: space.lg, gap: space.xs }}>
        <View style={{ alignSelf: 'flex-end', marginBottom: space.xl }}>
          <SymbolView name="chevron.right" size={16} weight="semibold" tintColor={ink} accessible={false} />
        </View>
        <Text maxFontSizeMultiplier={titleMaxScale} style={[type.title, { color: ink }]}>{title}</Text>
        <Text style={[type.callout, { color: ink }]}>{detail}</Text>
      </View>
    </ImageBackground>
  </PressableScale>;
}

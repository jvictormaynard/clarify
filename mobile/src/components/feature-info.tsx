import { useState } from 'react';
import { Image, Text, useWindowDimensions } from 'react-native';
import { art } from './feature-art';
import { t } from '../i18n';
import { useClarify } from '../state/clarify';
import { IconButton, NativeSheet, radius, size, space, ui, usePalette } from './ui';

type FeatureKind = 'dictionary' | 'snippets' | 'style' | 'actions';
const details: Record<FeatureKind, { title: string; paragraphs: string[] }> = {
  dictionary: { title: 'Dicionário', paragraphs: [
    'Adicione nomes e termos que o Clarify deve reconhecer.',
    'As palavras ativas ajudam na transcrição e na reescrita. Elas não são inseridas quando você não as diz. Até 512 palavras.',
  ] },
  snippets: { title: 'Snippets', paragraphs: [
    'Diga uma frase para inserir um texto salvo. Use para assinaturas, endereços e respostas frequentes.',
    'Com a reescrita ativa, o texto do snippet é enviado à IA como parte da mensagem. Quando você diz apenas a frase de ativação, o texto salvo é inserido sem reescrita.',
  ] },
  style: { title: 'Estilo do ditado', paragraphs: [
    'Escolha a edição, o tom e o idioma dos seus ditados.',
    'As alterações valem para a próxima operação.',
  ] },
  actions: { title: 'Ações', paragraphs: [
    'Reescreva ou traduza um texto.',
    'Execute a ação. Revise o resultado e copie quando quiser.',
  ] },
};

export function FeatureInfo({ kind }: { kind: FeatureKind }) {
  const c = usePalette();
  const { account } = useClarify();
  const [open, setOpen] = useState(false);
  const detail = details[kind];
  const width = Math.min(useWindowDimensions().width, size.contentMax) - 2 * space.lg;
  const computerLibrary = account?.mode === 'computer' && (kind === 'dictionary' || kind === 'snippets');
  return <>
    <IconButton testID={`workspace.info.${kind}`} icon="info.circle" label={t('Como usar')} expanded={open} tint={c.muted} onPress={() => setOpen(true)} />
    <NativeSheet visible={open} title={t(detail.title)} onClose={() => setOpen(false)}>
      <Image source={kind === 'dictionary' || kind === 'snippets' ? art[kind] : art.writing}
        accessible={false} resizeMode="cover" style={{ width, height: width / 3, borderRadius: radius.card }} />
      {detail.paragraphs.map((paragraph, index) => <Text key={paragraph} style={[ui.body, { color: index === 0 ? c.text : c.muted, lineHeight: 24 }]}>{t(paragraph)}</Text>)}
      {computerLibrary && <Text style={[ui.body, { color: c.muted, lineHeight: 24 }]}>{t('No modo computador, esta lista fica no computador pareado. As alterações feitas aqui valem para o ditado no iPhone e no computador.')}</Text>}
    </NativeSheet>
  </>;
}

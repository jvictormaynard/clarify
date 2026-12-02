import { type DependencyList, useCallback, useEffect, useRef, useState } from 'react';
import { t } from '../i18n';
import { errorMessage } from '../errors';
import { report, useClarify } from '../state/clarify';
import { Notice } from './ui';

// In computer mode the paired computer owns the dictionary and snippets. Errors
// stay next to the list so the user can see what failed and how to recover.
export type LibraryProblem = { kind: 'offline' | 'conflict' | 'unsupported' | 'failed'; message: string };

export function libraryProblem(error: unknown): LibraryProblem {
  const code = (error as { code?: unknown } | null)?.code;
  const kind = code === 'COMPUTER_OFFLINE' ? 'offline' : code === 'COMPUTER_LIBRARY_CONFLICT' ? 'conflict'
    : code === 'COMPUTER_LIBRARY_UNSUPPORTED' ? 'unsupported' : 'failed';
  return { kind, message: t(errorMessage(error)) };
}

export function useComputerName() {
  const { account } = useClarify();
  return account?.computer?.computerName || t('Meu computador');
}

/** Loads one library list. Computer failures become inline problems, not alerts. */
export function useLibraryList<T>(read: () => Promise<T[]>, enabled: boolean, deps: DependencyList) {
  const { account, computerCommand } = useClarify();
  const computer = account?.mode === 'computer';
  const [entries, setEntries] = useState<T[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [loading, setLoading] = useState(true);
  const [problem, setProblem] = useState<LibraryProblem | null>(null);
  const request = useRef(0);
  // Only the newest read may publish rows or a problem.
  const settle = useCallback(async (current: number, values: Promise<T[]>): Promise<T[] | undefined> => {
    try {
      const result = await values;
      if (current !== request.current) return undefined;
      setEntries(result); setLoaded(true); setProblem(null);
      return result;
    } catch (error) {
      if (current === request.current) { if (computer) setProblem(libraryProblem(error)); else report(error); }
      return undefined;
    } finally { if (current === request.current) setLoading(false); }
  }, [computer]);
  const reload = useCallback(async (reconnect = false) => {
    const current = ++request.current;
    setLoading(true);
    if (reconnect) await computerCommand('refresh').catch(() => undefined);
    return settle(current, read());
  }, [computerCommand, read, settle]);
  useEffect(() => {
    if (!enabled) return;
    void settle(++request.current, read());
    return () => { request.current += 1; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, read, settle, ...deps]);
  return { computer, entries, setEntries, loaded, loading, problem, setProblem, reload };
}

/** Where the list lives. Shown once, above the list, in computer mode. */
export function ComputerLibraryLocation() {
  const name = useComputerName();
  return <Notice icon="desktopcomputer" testID="library.location">{t('Salvo em {computer}. O ditado no iPhone e no computador usa esta lista.', { computer: name })}</Notice>;
}

/** A failed read or save with its recovery action. */
export function ComputerLibraryProblem({ problem, onRetry, disabled = false }: { problem: LibraryProblem; onRetry?: () => void; disabled?: boolean }) {
  const name = useComputerName();
  const text = problem.kind === 'offline'
    ? t('Não foi possível acessar {computer}. Verifique se ele está ligado e com o Clarify aberto.', { computer: name })
    : problem.message;
  return <Notice testID="library.problem" tone={problem.kind === 'conflict' ? 'info' : problem.kind === 'failed' ? 'danger' : 'warning'}
    icon={problem.kind === 'conflict' ? 'arrow.triangle.2.circlepath' : undefined}
    action={onRetry && { label: t('Tentar novamente'), onPress: onRetry, disabled, testID: 'library.retry' }}>{text}</Notice>;
}

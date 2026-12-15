// Native owns credentials and transport. JS uses only this nonsecret projection.
export interface ProcessingStatus {
  mode?: 'hosted' | 'computer';
  signedIn: boolean;
  processingConfigured?: boolean;
  computer?: { paired: boolean; computerID: string; computerName: string; status: string; ready: boolean; busy: boolean };
}
export function processingAvailable(account: ProcessingStatus | undefined): boolean {
  if (!account) return false;
  return account.mode === 'computer' && account.computer?.paired === true;
}
/**
 * How long the open app waits before its next automatic check. It looks for an
 * offline computer soon, then less often. A connected computer needs one check a minute.
 */
export function connectionCheckDelay(offlineChecks: number): number {
  return offlineChecks > 0 ? Math.min(60000, 5000 * 2 ** (offlineChecks - 1)) : 60000;
}
export function computerStatus(status: string | undefined): string {
  switch (status) {
    case 'ready': return 'Computador disponível';
    case 'not_ready': return 'Configure o processamento no Clarify do computador.';
    case 'revoked': return 'A conexão foi revogada. Leia outro QR no computador.';
    case 'offline': return 'Computador indisponível';
    default: return 'Conecte seu computador';
  }
}

export function destinationLabel(account: ProcessingStatus | undefined): string {
  return account?.computer?.computerName || 'Meu computador';
}

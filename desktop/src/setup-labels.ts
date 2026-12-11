import {uiLanguage} from './i18n';

// Dictation blockers from workflow_provider.dictation_setup_problem. The pill
// and the Settings home page show the same words for the same problem.
export function recordingSetupText(key: string): string | undefined {
  const label = recordingSetupLabels[key];
  return label?.[uiLanguage === 'pt' ? 1 : uiLanguage === 'es' ? 2 : 0];
}

const recordingSetupLabels: Record<string, [string, string, string]> = {
  recording_fix_setup: ['Fix setup', 'Corrigir configuração', 'Corregir configuración'],
  recording_setup_incomplete: ['Complete dictation setup', 'Conclua a configuração do ditado', 'Completa la configuración del dictado'],
  recording_setup_unavailable: ['Check your dictation settings', 'Verifique as configurações do ditado', 'Revisa la configuración del dictado'],
  recording_account_sign_in: ['Sign in to Clarify again', 'Entre na sua conta Clarify novamente', 'Vuelve a iniciar sesión en Clarify'],
  recording_speech_disabled: ['Transcription is off', 'A transcrição está desativada', 'La transcripción está desactivada'],
  recording_speech_model: ['Choose a transcription model', 'Selecione um modelo de transcrição', 'Elige un modelo de transcripción'],
  recording_speech_route: ['Check your transcription model and service', 'Verifique o modelo e o serviço de transcrição', 'Revisa el modelo y el servicio de transcripción'],
  recording_speech_endpoint: ['Check the transcription service URL', 'Verifique a URL do serviço de transcrição', 'Revisa la URL del servicio de transcripción'],
  recording_speech_key: ['Add an API key for transcription', 'Adicione uma chave de API para transcrição', 'Añade una clave de API para la transcripción'],
  recording_speech_checking: ['Checking the local transcription model', 'Verificando o modelo de transcrição local', 'Comprobando el modelo de transcripción local'],
  recording_speech_install: ['Install or repair the local transcription model', 'Instale ou repare o modelo de transcrição local', 'Instala o repara el modelo de transcripción local'],
  recording_rewrite_disabled: ['Rewriting is off for this action', 'A reescrita está desativada para esta ação', 'La reescritura está desactivada para esta acción'],
  recording_rewrite_model: ['Choose a rewriting model', 'Selecione um modelo de reescrita', 'Elige un modelo de reescritura'],
  recording_rewrite_route: ['Check your rewriting model and service', 'Verifique o modelo e o serviço de reescrita', 'Revisa el modelo y el servicio de reescritura'],
  recording_rewrite_endpoint: ['Check the rewriting service URL', 'Verifique a URL do serviço de reescrita', 'Revisa la URL del servicio de reescritura'],
  recording_rewrite_key: ['Add an API key for rewriting', 'Adicione uma chave de API para reescrita', 'Añade una clave de API para la reescritura'],
  recording_rewrite_chatgpt: ['Connect your ChatGPT account for rewriting', 'Conecte sua conta ChatGPT para reescrita', 'Conecta tu cuenta de ChatGPT para la reescritura'],
  recording_rewrite_chatgpt_model: ['Choose a model for your ChatGPT account', 'Selecione um modelo para sua conta ChatGPT', 'Elige un modelo para tu cuenta de ChatGPT'],
  recording_rewrite_opencode: ['Install OpenCode for rewriting', 'Instale o OpenCode para reescrita', 'Instala OpenCode para la reescritura'],
  recording_rewrite_checking: ['Checking Apple Intelligence', 'Verificando a Apple Intelligence', 'Comprobando Apple Intelligence'],
  recording_rewrite_apple: ['Apple Intelligence is unavailable for rewriting', 'A Apple Intelligence está indisponível para reescrita', 'Apple Intelligence no está disponible para la reescritura'],
  recording_action_unavailable: ['The automatic dictation action is unavailable', 'A ação automática de ditado está indisponível', 'La acción automática de dictado no está disponible'],
};

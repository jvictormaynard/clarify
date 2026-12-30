<p align="center">
  <img src="../assets/branding/clarify-logo.png" alt="Logo do Clarify" width="112">
</p>

# Clarify

[English](../README.md) · [Instalação](#instalação-no-windows) ·
[Como contribuir](../CONTRIBUTING.md) · [Segurança](../SECURITY.md)

Ditado para Windows, com modelos locais ou sua própria chave de IA. Fale,
revise e cole sem sair do aplicativo. O Clarify também reescreve e traduz
textos selecionados usando Gemini, OpenAI, Groq ou endpoints compatíveis.

> As Configurações descritas aqui correspondem ao código atual da `main`.
> Consulte as [notas da versão](https://github.com/jvictormaynard/clarify/releases/latest)
> antes de baixar; versões anteriores têm uma interface diferente. A validação para publicação
> está descrita em [Release readiness](release-readiness.md).

## Principais recursos

- Transcrição e refinamento de voz com atalhos globais
- Reescrita segura de texto selecionado com verificação de foco
- Tradução de texto selecionado
- Integração nativa com atalhos e bandeja do Windows
- Interface em português, inglês e espanhol, independente do idioma do ditado
- Área de trabalho em React/Electron: Ditado, Estilo, Ações de texto, Dicionário, Snippets e Histórico
- Diálogo de Configurações com Geral, Dispositivos, Modelos e serviços, Atalhos, Privacidade e Conta Clarify
- Ações de texto com nome, instruções próprias, atalhos opcionais e prévia
- Gravação por alternância ou mantendo o atalho pressionado (Hold)
- Dicionário pessoal para nomes e termos técnicos
- Estatísticas locais sem armazenar o conteúdo das transcrições
- Conta opcional com entrada por código de e-mail ou provedor social habilitado, dicionário e novas transcrições compartilhados
- Modos locais e com chave própria disponíveis sem conta
- Compartilhamento opcional de [estatísticas de uso](../PRIVACY.md#optional-dictation-counts), desligado por padrão

As Configurações mantêm a navegação disponível durante testes de microfone,
atualizações de listas e salvamentos. As escolhas nas listas, os atalhos e as
opções dos itens já salvos nas bibliotecas são salvos automaticamente. Rascunhos de texto
e números usam **Salvar alterações** e **Descartar** na página atual. Alterações
na chave ou na URL de conexão em **Modelos e serviços** exigem **Validar e salvar
chave**. Valide ou descarte essas alterações antes de salvar outros rascunhos.
Ao fechar as Configurações, você pode salvar ou descartar os rascunhos desse painel.

Use **Estilo** para escolher o que acontece após o ditado, definir o idioma de
saída e escolher um tom quando a edição estiver disponível. Em **Configurações →
Modelos e serviços**, configure a transcrição de áudio e a revisão do ditado.
Em **Ações**, crie ou edite uma ação salva, suas instruções e seu atalho. Os
diálogos de ações e perfis mantêm os rascunhos até **Salvar**. **Cancelar**
descarta as alterações daquele diálogo. A prévia usa texto de exemplo e não
cola em outro aplicativo.

O Clarify usa português, inglês ou espanhol na interface e no e-mail de
autenticação. Para entrar ou criar uma conta, confirme o código recebido por
e-mail ou escolha um provedor social habilitado pelo servidor de contas.
Você pode ditar no computador sem conta. Ao entrar na conta, o Clarify envia
as reuniões salvas como visitante para a conta. O áudio e o histórico de
ditados feitos sem conta ficam no dispositivo. A conta permite sincronizar
bibliotecas e usar o computador em outras redes. O processamento usa os
modelos ou serviços que você configurou no computador.
Sair e excluir conta ficam em uma Zona de perigo
fechada por padrão, com confirmações separadas.
O dicionário sincroniza automaticamente.
O cache local preserva alterações offline; conflitos mantêm ambas as cópias
até a resolução. No computador, as novas transcrições da conta sincronizam
o texto original, o texto revisado, o horário e o dispositivo de origem.
No iPhone, o histórico de cada computador pareado fica no próprio iPhone.
A aba Histórico permite consultar o texto completo, carregar mais registros e
sincronizar exclusões. Os registros antigos e o histórico sem conta permanecem
locais e nunca são enviados. Alterações pendentes são preservadas após falhas de
conexão e reinícios. Os snippets da conta sincronizam entre os clientes; os snippets
sem conta permanecem locais. Consulte o [contrato de sincronização](history-sync.md)
e os [snippets de voz](dictionary-snippets.md). As instalações
existentes mantêm sua configuração. O [aplicativo iOS](../mobile/README.md)
está na [App Store](https://apps.apple.com/br/app/clarify/id6820869157).
O TestFlight é usado para testes internos. O [servidor de contas](../server/README.md) também
pode ser hospedado por você. As chaves de produção e os dados dos usuários são privados.
O código também permite [parear o iPhone com o computador](computer-connection.md)
por QR para processar pela rede local, com a configuração pessoal do computador.

> [!IMPORTANT]
> O acesso pessoal à nuvem usa sua chave de API ou um plano ChatGPT elegível.
> No Windows, o plano permite reescrita, tradução e refinamento de texto sem
> conta Clarify. Ele usa os limites existentes do ChatGPT e não inclui
> transcrição de áudio. No iPhone, o ditado usa um computador pareado. O
> Local Whisper pode transcrever sem chave e baixa os arquivos do modelo após uma
> ação explícita. As chaves e estatísticas ficam no seu computador. O áudio e o
> texto selecionado são enviados diretamente ao provedor configurado.

## Prévia da interface

As capturas da interface ficam nos artefatos `Settings-tests` das execuções de CI.
O [sistema visual do desktop](desktop-design-system.md) define o layout, os tokens
e os componentes compartilhados.

Consulte [Release readiness](release-readiness.md) para os testes de aceitação
nativa e as verificações de publicação.

## Instalação no Windows

### Instalador Windows (em preparação)

O repositório já contém o contrato fail-closed do MSI e da atualização
autenticada, mas o recurso não deve ser publicado ou considerado pronto antes
dos gates de assinatura gerenciada, armazenamento seguro de credenciais,
proveniência e validação manual. Quando uma release futura incluir o arquivo
`Clarify-windows-x64.msi`, instale somente se o publisher Authenticode e o
SHA-256 corresponderem à release. Consulte [segurança da distribuição e das
atualizações](windows-distribution.md) para os comportamentos de instalação,
upgrade, reparo, rollback e desinstalação.

### Release portátil comunitária

O projeto também publica uma release comunitária sem custo para o aplicativo
portátil. Ela contém `Clarify.exe`, seu arquivo SHA-256, o SBOM de runtime,
um arquivo ZIP e os códigos-fonte verificados do SoX e do Qt/PySide. Os avisos
de licença estão incluídos no pacote portátil e no ZIP. Ela não possui assinatura
Authenticode enquanto não houver patrocínio para a assinatura paga. O
SmartScreen pode pedir confirmação no primeiro uso. A partir da versão 0.5.0,
a release inclui um manifesto autenticado com Ed25519 para atualizações
portáteis. O MSI e seu canal separado com Authenticode continuam em preparação.

### Atualizações portáteis

A partir da versão 0.5.0, o Clarify verifica novas versões estáveis após iniciar
e a cada seis horas enquanto estiver aberto. A instalação automática vem
desativada. Uma bolinha vermelha no botão de Settings do home pill indica uma
nova versão. Abra o menu e selecione **Install update** para baixar e instalar.

Para ativar a instalação automática, abra **Settings → Sistema → Atualizações** e
ative **Atualização automática**. Essa opção é salva automaticamente. O Clarify
baixa a versão em segundo plano, espera concluir as tarefas e fechar os Settings, e reinicia para aplicar
a atualização. Configurações, chaves, modelos e atalhos são preservados. Se a
nova versão não iniciar, o executável anterior é restaurado. O aplicativo
verifica a assinatura do manifesto, o tamanho e o SHA-256 do executável antes
da troca. Se você usa uma versão anterior, instale a versão 0.5.0 manualmente
uma vez.

### Executável portátil

1. Abra a [versão mais recente](https://github.com/jvictormaynard/clarify/releases/latest).
2. Baixe `Clarify.exe` e salve-o em uma pasta sob seu controle.
3. Abra o executável.
4. Siga os passos de [primeiro ditado](#primeiro-ditado).

Os executáveis portáteis comunitários não possuem assinatura de código. Confira
o arquivo SHA-256 publicado com a release antes do primeiro uso. As
atualizações portáteis seguintes usam o manifesto Ed25519 autenticado. O MSI e
seu canal de atualização permanecem desativados até concluir os gates da
release com Authenticode.

Para executar o código-fonte com as novas Configurações:

```powershell
git clone https://github.com/jvictormaynard/clarify.git
cd clarify
.\scripts\setup.ps1 -Dev
.\scripts\build-desktop.ps1
$env:CLARIFY_DESKTOP_EXECUTABLE = (Resolve-Path ".\dist\desktop-shell\Clarify Desktop.exe").Path
.\start.bat
```

É necessário ter Windows 10 ou 11, Python 3.11 ou mais recente e um microfone.
O build do desktop exige Node.js 22, Visual Studio C++ Build Tools e Windows
SDK. A interface usa Electron. O usuário do executável pronto não precisa de
Python ou Node.js.
Na primeira execução, o script cria um ambiente virtual e instala as
dependências automaticamente.

### Instalar no macOS

As versões desktop após a v0.18.0 incluem um aplicativo para Macs com Apple
Silicon e macOS 13 ou mais recente. Baixe `Clarify-macos-arm64.zip` e `Clarify-macos-arm64.zip.sha256` da
mesma versão na [página de releases](https://github.com/jvictormaynard/clarify/releases).
Na pasta de downloads, confira o ZIP com
`shasum -a 256 -c Clarify-macos-arm64.zip.sha256`. Extraia o arquivo e mova
`Clarify.app` para Aplicativos.

O aplicativo comunitário usa uma assinatura ad hoc. Se o Gatekeeper bloquear
o aplicativo verificado, abra **Ajustes do Sistema → Privacidade e Segurança**
e selecione **Abrir Mesmo Assim**. Permita o acesso ao microfone quando o macOS
pedir. Para colar texto automaticamente, permita o acesso em **Acessibilidade**.
Veja os atalhos no [guia do macOS](development.md#macos-setup).

### Compilar e executar no macOS

Você pode compilar `Clarify.app` no Mac com Python 3.12 e Node.js 22.12 ou mais
recente. Veja as instruções de compilação, as permissões e os atalhos no
[guia de instalação para macOS](development.md#macos-setup).

## Primeiro ditado

1. No Windows ou Mac, escolha o idioma do aplicativo e marque **Ditar texto**.
   Para começar sem conta, escolha **Só neste computador**. Você pode adicionar
   o iPhone depois.
2. Escolha o idioma da fala. Se houver modelos locais compatíveis, use o
   recomendado ou escolha outro. **Manter minhas palavras** dispensa a revisão
   do texto. Confira os requisitos antes de aceitar o download. Se o computador
   não tiver suporte local, configure a transcrição em **Configurações →
   Modelos e serviços**. A conta Clarify não inclui o processamento.
3. Após a verificação do modelo, selecione **Testar ditado**. Permita o uso
   do microfone para falar. No Mac, a permissão de **Acessibilidade** permite
   colar o texto em outros aplicativos.

### Ditar também no iPhone

1. Instale o Clarify pela App Store. No computador, abra **Configurações →
   Dispositivos → Conectar celular**. Ative o acesso para gerar o QR privado
   de conexão. O QR da App Store só abre a página de instalação.
2. Na mesma rede Wi-Fi, você pode conectar sem conta. Em redes diferentes,
   entre na mesma conta nos dois aparelhos antes de ler o QR. No iPhone, use
   **Entrar para usar outra rede**. Escolha um provedor disponível ou confirme
   o código enviado por e-mail. Se o código expirar, volte e peça outro.
3. No Clarify do iPhone, toque em **Ler QR do computador**. Permita o uso da
   câmera e da rede local quando o aparelho pedir. Se o QR expirar, gere outro
   no computador. Não compartilhe o QR.
4. Com a transcrição disponível, toque em **Ativar microfone**. Em **Início**,
   segure o microfone para falar e solte para transcrever. O microfone fica
   ativo entre os ditados. Desative-o em **Início** quando terminar. O teclado
   e o Acesso Total só são necessários para usar o teclado em outros apps.

Mantenha o Clarify aberto no computador. Se a conexão cair, abra a tela do
computador no iPhone e toque em **Verificar conexão**. Se o acesso tiver sido
revogado, conecte de novo com outro QR. O iPhone envia áudio e texto ao
computador. Se você configurou um serviço externo, o computador envia a ele
os dados necessários para a tarefa.

## Atalhos

| Atalho no Windows | Ação |
| --- | --- |
| `Alt + L` | Iniciar ou encerrar a gravação |
| `Esc` | Cancelar a gravação ativa ou fechar o seletor de idioma da tradução |
| `Alt + K` | Reescrever o texto selecionado |
| `Alt + T` | Traduzir o texto selecionado |
| `Alt + V` | Gravar e traduzir a fala |
| `Alt + R` | Mostrar ou esconder o Clarify |

Os cinco atalhos globais podem ser capturados, validados e redefinidos em
**Configurações → Atalhos**. Também é possível usar Ctrl, Alt, Shift ou Windows
sozinhos e os botões laterais Mouse 4 e Mouse 5. Combinações comuns, como Ctrl+C,
continuam funcionando. Passe o mouse sobre a bandeira da pill para abrir a lista
vertical de idiomas e selecionar uma bandeira.
No modo Hold, mantenha o atalho pressionado para
gravar e solte para finalizar. `Esc` cancela mesmo enquanto o atalho está
pressionado. O botão de microfone da pill continua funcionando por clique.
O aviso de cancelamento e a opção Desfazer aparecem na própria pill.
Durante a escolha do idioma da tradução, `Esc` fecha o seletor mesmo quando o
foco do teclado permanece no aplicativo de origem.
O seletor dá foco ao primeiro idioma ao abrir. Use `↑` e `↓` para navegar pelos
idiomas e `Enter` para selecionar. A navegação continua ao chegar ao fim da lista.
Não há janela automática de resultado. Quando a colagem não é segura, o texto
fica na área de transferência. O menu da pill permite colar a última
transcrição da sessão.

## Provedores e rotas de workflow

Um **provider** é o serviço e suas credenciais. Uma **route** define como cada
workflow usa esse serviço: provedor, modelo, endpoint, ativação e prompt. Os
providers são configurados em **Configurações → Modelos e serviços**; as rotas ficam em
**Configurações → Ditado** e **Configurações → Texto**. O Local Whisper
usa um sidecar local e não exige chave para transcrição.

Para usar uma assinatura ChatGPT no Windows, selecione **Continuar sem conta**.
Essa conexão não exige conta Clarify nem chave de API.

1. Abra **Configurações → Modelos e serviços** e selecione **ChatGPT (assinatura)**.
2. Selecione **Continuar com ChatGPT**, conclua a entrada no navegador e permita
   o uso do seu plano.
3. Selecione **Atualizar modelos ChatGPT** e abra **Configurações → Texto**. Para
   cada fluxo de texto, selecione ChatGPT e um modelo disponível para a conta conectada.
   A entrada não altera as rotas existentes.

O ChatGPT permite reescrita, tradução e refinamento opcional na nuvem de
transcrições do Local Whisper. Ele não transcreve áudio. As solicitações usam a
cota e os limites existentes do seu plano ChatGPT, sem cota adicional. A DPAPI
do Windows protege os tokens localmente, e as solicitações de texto vão direto
à OpenAI por um endpoint fixo. O modo com conta Clarify mantém o processamento
gerenciado no desktop e no aplicativo móvel. Consulte
[configuração e limites do ChatGPT](chatgpt-plan.md).

## Snippets por voz

No desktop, abra **Configurações → Snippets**. No iPhone, abra **Dicionário →
Snippets**. Adicione uma frase, como `minha assinatura`, e o texto que será
inserido. Salve as alterações. Diga a frase sozinha para inserir o texto exato.
Dentro de uma mensagem, o snippet é substituído antes da reescrita, para que o
modelo possa ajustar a mensagem completa.
Você pode buscar, editar, desativar ou excluir os snippets. No desktop, adições,
alterações de texto e exclusões usam **Salvar alterações** e **Descartar** na
página atual. A ativação e a distinção entre maiúsculas e minúsculas dos snippets
já salvos são salvas automaticamente.

Os snippets da conta são sincronizados entre os dispositivos. Os snippets sem
conta ficam no dispositivo e não são enviados ao entrar na conta. Somente as
frases de ativação podem ser usadas como contexto de reconhecimento. Com a
reescrita ativa, o texto substituído é enviado ao modelo de reescrita como parte da mensagem e pode ter
a redação e a formatação ajustadas. Se a reescrita falhar, o texto substituído é
mantido. A transcrição original permanece no histórico. Consulte as
[regras de correspondência, sincronização e limites](dictionary-snippets.md).

## Dicionário pessoal

Em **Configurações → Dicionário**, adicione termos como `Railway`, `pill`, `Lana`
ou `Eva Desktop`. Adições, alterações de texto e exclusões permanecem como
rascunhos até você selecionar **Salvar alterações** nesta página. Use
**Descartar** para cancelar esses rascunhos. A ativação dos termos já salvos é
salva automaticamente.
Os termos ativos entram como contexto limitado no ASR e na revisão opcional.
Eles ajudam o modelo; não garantem uma substituição. Em uma rota na nuvem,
esse vocabulário também é enviado ao provedor. Veja as etapas e os limites no
[guia do dicionário](dictionary-snippets.md).

## Privacidade

As configurações e estatísticas locais ficam em `%APPDATA%\Clarify`.
No Windows, as chaves ficam separadas
em `secrets.dpapi.json`, criptografadas pela DPAPI para o usuário atual. Chaves
antigas em texto simples são migradas e só são removidas de `config.json` depois
da confirmação da cópia protegida. Variáveis de ambiente são substituições
temporárias e não são persistidas.

O dicionário local fica em `dictionary.json`. Sem conta, o histórico local é
opcional. Com uma conta, as novas transcrições sincronizam automaticamente e
mantêm uma cópia offline. Os registros anteriores à atualização permanecem locais.
A gravação usa um WAV temporário, removido após o processamento normal.
Falhas de limpeza ou encerramento forçado podem deixar arquivos no disco.
Não há garantia de exclusão segura.

Excluir somente o executável não apaga os dados. Para remover também as
credenciais, exclua `secrets.dpapi.json` ou toda a pasta de dados do
Clarify. No Linux e no macOS, `secrets.json` contém as credenciais em texto
simples e tem permissões restritas. Não compartilhe esse arquivo.

## Desenvolvimento e contribuição

A documentação técnica principal está em inglês para facilitar a colaboração
internacional:

- [Guia de contribuição](../CONTRIBUTING.md)
- [Ambiente de desenvolvimento](development.md)
- [Arquitetura](architecture.md)
- [Dicionário local e snippets](dictionary-snippets.md)
- [Microfones e limites de gravação](microphone-controls.md)
- [Suporte](../SUPPORT.md)
- [Política de segurança](../SECURITY.md)

O código do Clarify usa a [Licença MIT](../LICENSE). O SoX e outras
dependências mantêm suas próprias licenças, documentadas em
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

### Desempenho dos modelos locais

Instale o modelo uma vez para preparar CPU e GPU NVIDIA compativel. O modo
Automatic mede este computador e usa o dispositivo mais rapido. O arquivo do
modelo e reutilizado entre os modos. Instalacoes existentes podem usar Optimize
CPU/GPU. Base, Small e Medium oferecem perfis diferentes de velocidade e memoria.
O reconhecimento durante a gravação é experimental, exige uma GPU NVIDIA
compatível e fica desativado por padrão. Ele pode reutilizar uma transcrição
completa até a última pausa. A fala contínua pode exigir o processamento de toda
a gravação e aumentar a demora. Veja os
[limites do reconhecimento durante a gravação](local-asr-profiles-and-streaming.md).
O refinamento na nuvem da transcricao local continua sendo uma opcao explicita.

Se a revisão opcional do ditado falhar, o Clarify preserva a transcrição original, mostra um aviso breve e registra resultado parcial quando o histórico local está ativado.
A revisão do ditado usa esforço de raciocínio baixo nos modelos GPT-OSS do
serviço oficial Groq. Ela preserva o conteúdo único, resolve correções claras
da fala e remove repetições acidentais. Uma resposta incompleta do provedor
também mantém o texto original.
O ditado usa o refinamento fiel como comportamento padrão, sem seletor de modo.
Configurações antigas de modo são migradas automaticamente. O refinamento em
nuvem de transcrições locais continua dependendo da autorização nas configurações.
## Privacidade

Consulte o [aviso de privacidade](../PRIVACY.md) antes de ativar a sincronização
da conta ou usar um provedor na nuvem.

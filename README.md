# Task Manager

Aplicação web de gerenciamento de tarefas construída com **Flask** e **Flask-SQLAlchemy**. Permite criar, editar, listar, filtrar, ordenar, concluir e excluir tarefas, com prioridade, prazo, **etiquetas (tags)**, **anexos**, **subtarefas**, **comentários**, **histórico de atividade**, **quadro Kanban**, **insights de produtividade**, **Pomodoro**, **calendário**, **API REST JSON**, **PWA instalável/offline**, **lembretes**, **notificações por e-mail** e **assistente conversacional (IA)** — com interface em Português/Inglês e tema claro/escuro.

## Funcionalidades

### Tarefas e organização
- **CRUD de tarefas** — criar, listar, editar e excluir.
- **Prioridade** (`alta`, `media`, `baixa`), **status** (`pendente`, `em_andamento`, `concluida`) e **prazo** (`due_date`).
- **Concluir/reabrir** com um clique (`/toggle/<id>`).
- **Recorrência** (`nenhuma`, `diaria`, `semanal`, `mensal`) — ao concluir, a próxima ocorrência é criada automaticamente.
- **Etiquetas/categorias** — múltiplas tags por tarefa e filtro por tag.
- **Subtarefas** com progresso, **comentários** e **histórico de atividade** na página de detalhe.
- **Anexos** — upload múltiplo, download e remoção de arquivos.
- **Busca** por título ou descrição.
- **Filtros** por status (todas, pendentes, em andamento, concluídas, atrasadas, hoje), prioridade, tag, prazo, recorrência, anexos e sem prazo.
- **Ordenação** por mais recente, prazo, prioridade ou urgência; **paginação** (8 itens por página).
- **Exportação/importação** CSV e JSON respeitando os filtros atuais.
- **Ações em lote** — concluir, reabrir, mudar status/prioridade, adicionar tag e excluir.

### Visualização e produtividade
- **Dashboard de estatísticas** (total, pendentes, em andamento, concluídas, atrasadas) em consulta agregada única, com barras de progresso/prioridade.
- **Quadro Kanban** (`/kanban`) com colunas por status, **arrastar e soltar** para mudar status e seletor/botão como alternativa (acessível e sem JavaScript drag).
- **Insights** (`/insights`) — taxa de conclusão, concluídas/criadas nos últimos 7 dias, foco do dia, dias ativos, gráfico semanal e distribuição por status, prioridade e tags.
- **Pomodoro** na página de detalhe da tarefa — modos foco/pausa, iniciar/pausar/resetar; sessões concluídas são persistidas e aparecem nos insights.
- **Calendário mensal** (`/calendar`) com tarefas por prazo e reagendamento rápido.
- **Paleta de comandos** (Ctrl+K / Cmd+K ou `/`) — busca tarefas e ações por teclado, com navegação por setas e Enter; `Esc` fecha.
- **Indicadores visuais** de tarefas atrasadas e com prazo para hoje.

### Notificações, acesso e integrações
- **Lembretes** de tarefas próximas do vencimento e atrasadas (`/reminders`), com opção de automação automática por intervalo (`AUTO_REMINDERS`).
- **Notificações in-app** idempotentes por dia, com badge de não lidas no menu (`/notifications`).
- **Notificações por e-mail** de tarefas atrasadas (`/notify/overdue`), via console ou SMTP.
- **PWA** — manifesto, service worker, cache de shell/assets, navegação com fallback offline e opção de instalar como aplicativo.
- **API REST (JSON)** com CRUD, bulk e endpoints do assistente.
- **Autenticação obrigatória** por sessão, com uma única conta administrativa e proteção adicional opcional da API por token (`API_TOKEN`).
- **Internacionalização** Português/Inglês (i18n próprio, sem dependências extras).
- **Tema claro/escuro** e **sidebar colapsável**, com preferência salva no navegador.
- **Acessibilidade** — skip link, foco visível, ARIA, live regions, suporte a `prefers-reduced-motion` e mensagens de feedback (flash).
- **Assistente IA conversacional** — memória da conversa, contexto das tarefas, perguntas follow-up ("e a primeira?"), criação/conclusão/exclusão de tarefas por chat e modelo externo opcional.
- **Apresentação** do projeto em slides (reveal.js) — veja `slides.html`.

## Tecnologias

- Python 3
- [Flask](https://palletsprojects.com/p/flask/) 3.1.1
- [Flask-SQLAlchemy](https://flask-sqlalchemy.palletsprojects.com/) 3.1.1
- SQLite (banco de dados)
- Jinja2 + HTML/CSS e JavaScript vanilla (templates, temas e interatividade)
- Service Worker + Web App Manifest (PWA)
- [reveal.js](https://revealjs.com/) (apresentação em `slides.html`)

## Estrutura do projeto

```
task-manager/
├── app.py                       # Aplicação principal (rotas, modelos, API e motor do assistente)
├── manage.py                    # Inicialização e alteração da conta administrativa
├── i18n.py                      # Traduções (Português/Inglês), formatos de data e idioma padrão
├── tests.py                     # Testes automatizados (unittest)
├── slides.html                  # Apresentação do projeto (reveal.js)
├── requirements.txt             # Dependências do projeto
├── README.md
├── static/
│   ├── style.css                # Estilos da interface (temas claro/escuro + componentes v48)
│   ├── manifest.webmanifest     # Manifesto PWA (nome, ícones, display standalone)
│   ├── service-worker.js        # Cache de shell/assets e fallback offline
│   ├── fonts/                   # Fonte Manrope (woff2, latin e latin-ext)
│   ├── task-manager-logo.png    # Logomarca oficial e favicon
│   └── apple-touch-icon.png     # Ícone para instalação no iOS
├── templates/
│   ├── base.html                # Layout base (sidebar, topbar, tema, i18n, flashes, paleta de comandos, SW)
│   ├── home.html                # Página inicial (landing)
│   ├── tasks.html               # Listagem + filtros + paginação + dashboard
│   ├── form.html                # Formulário de criação/edição (tags, anexos e sugestão IA)
│   ├── task_detail.html         # Detalhe, subtarefas, comentários, anexos, histórico e Pomodoro
│   ├── kanban.html              # Quadro Kanban com drag-and-drop
│   ├── insights.html            # Insights de produtividade
│   ├── calendar.html            # Calendário mensal e reagendamento
│   ├── ai_chat.html             # Chat do assistente
│   ├── notifications.html       # Notificações in-app
│   ├── reminders.html           # Envio de lembretes
│   ├── login.html               # Login obrigatório
│   └── change_password.html     # Alteração autenticada da senha
├── uploads/                     # Arquivos anexados (gerado em tempo de execução)
└── instance/
    └── tasks.db                 # Banco de dados SQLite (gerado automaticamente)
```

## Requisitos

- Python 3.8 ou superior
- `pip`

## Como executar

### 1. Entrar no diretório

```bash
cd task-manager
```

### 2. Criar e ativar o ambiente virtual (opcional, recomendado)

```bash
python3 -m venv .venv
source .venv/bin/activate       # Linux/macOS
# .venv\Scripts\activate        # Windows
```

### 3. Instalar as dependências

```bash
pip install -r requirements.txt
```

### 4. Configurar a chave de sessão

`SECRET_KEY` é obrigatória e nunca deve ser publicada. Gere uma chave forte e
configure-a no ambiente do processo:

```bash
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
```

Use sempre a mesma chave em reinicializações; trocá-la invalida as sessões
existentes.

### 5. Criar a única conta administrativa

O sistema não cria usuário ou senha padrão e não possui cadastro público.
Execute o comando abaixo; a senha será solicitada sem aparecer no terminal:

```bash
python manage.py init-admin --username seu-email-ou-usuario
```

Para alterar a senha depois, use:

```bash
python manage.py change-password
```

Também é possível alterar a senha pela área autenticada em **Alterar senha**.

### 6. Executar a aplicação

```bash
python app.py
```

Por padrão, o servidor escuta somente no computador local:

```
http://localhost:5000
```

> O banco de dados (`instance/tasks.db`) e a pasta `uploads/` são criados na primeira execução. O service worker é registrado automaticamente em navegadores compatíveis (PWA funciona melhor em `localhost` ou HTTPS). Sem uma conta administrativa configurada, as páginas privadas permanecem bloqueadas.

### Acesso pelo celular (mesma rede Wi-Fi)

Somente habilite acesso pela rede de forma explícita, configurando `HOST=0.0.0.0`.
Para abrir no celular:

1. Conecte o celular na **mesma rede** do computador.
2. Descubra o IP local do computador (ex.: no Linux: `hostname -I`; no Windows: `ipconfig`).
3. No navegador do celular, acesse `http://<IP_DO_COMPUTADOR>:5000` — por exemplo, neste ambiente o IP local é `172.25.140.21`, então a URL é `http://172.25.140.21:5000`.
4. Se não conectar, verifique o firewall do computador liberando a porta `5000` (TCP).

Você pode trocar a porta/host com as variáveis `PORT` e `HOST` (ex.: `HOST=0.0.0.0 PORT=8000 python app.py`). Para uso fora da sua rede, publique atrás de um proxy reverso/HTTPS; nunca exponha o servidor de desenvolvimento diretamente.

> Instalação/offline da PWA e câmera/geolocalização exigem `localhost` ou HTTPS. Em HTTP comum na rede local, o app funciona normalmente no navegador, mas recursos de PWA podem ficar limitados.

## Configuração (variáveis de ambiente)

Defina as variáveis no ambiente da aplicação. Em uma instalação com systemd de usuário, use `~/.config/task-manager.env` (veja a seção Assistente IA).

| Variável                 | Padrão                         | Descrição                                                                 |
|--------------------------|--------------------------------|---------------------------------------------------------------------------|
| `HOST`                   | `127.0.0.1`                    | Interface de escuta; use `0.0.0.0` somente quando o acesso em rede for intencional |
| `PORT`                   | `5000`                         | Porta do servidor                                                         |
| `FLASK_DEBUG`            | `0`                            | Modo debug do servidor (`1`/`0`); mantenha `0` em uso real                 |
| `SECRET_KEY`             | **obrigatória**                | Chave forte para assinar sessões; não use valor padrão                     |
| `SESSION_COOKIE_SECURE`   | `0`                            | Use `1` quando a aplicação estiver atrás de HTTPS                          |
| `SESSION_IDLE_TIMEOUT_MINUTES` | `30`                       | Expiração da sessão por inatividade                                        |
| `LOGIN_MAX_ATTEMPTS`     | `5`                            | Tentativas falhas permitidas por janela e endereço                         |
| `LOGIN_RATE_WINDOW_SECONDS` | `300`                       | Janela da limitação de login                                               |
| `LOGIN_LOCKOUT_SECONDS`  | `900`                          | Bloqueio após exceder tentativas                                            |
| `MIN_PASSWORD_LENGTH`    | `12`                           | Tamanho mínimo da senha administrativa                                     |
| `DATABASE_URL`           | `sqlite:///tasks.db`           | URI do banco de dados                                                     |
| `UPLOAD_FOLDER`          | `./uploads`                    | Pasta de armazenamento dos anexos                                        |
| `MAX_CONTENT_LENGTH`     | `5242880` (5 MB)               | Tamanho máximo de upload, em bytes                                       |
| `MAIL_MODE`              | `console`                      | `console` (não envia) ou `smtp`                                          |
| `SMTP_HOST`              | `localhost`                    | Servidor SMTP                                                             |
| `SMTP_PORT`              | `25`                           | Porta SMTP                                                                |
| `SMTP_USERNAME`          | —                              | Usuário SMTP (opcional)                                                   |
| `SMTP_PASSWORD`          | —                              | Senha SMTP (opcional)                                                     |
| `SMTP_USE_TLS`           | `0`                            | Ativa TLS (`1`/`0`)                                                       |
| `NOTIFY_EMAIL`           | `admin@localhost`              | Destinatário das notificações e lembretes                                |
| `AUTO_REMINDERS`         | `0`                            | Envio automático de lembretes em segundo plano (`1`/`0`, best-effort)     |
| `AUTO_REMINDERS_MINUTES` | `60`                           | Intervalo mínimo entre execuções automáticas (mínimo efetivo: 5 min)      |
| `REMINDER_DAYS_BEFORE`   | `1`                            | Dias de antecedência dos lembretes automáticos                            |
| `API_TOKEN`              | —                              | Token opcional para a API via header `X-API-Token` (nunca em URL)           |
| `AI_API_KEY`             | —                              | Chave de API de modelo (OpenAI-compatible). Sem chave, o chat usa o modo local |
| `OPENAI_API_KEY`         | —                              | Alternativa a `AI_API_KEY`                                                |
| `AI_BASE_URL`            | `https://api.openai.com/v1`    | Base URL da API de chat                                                   |
| `AI_MODEL`               | `gpt-4o-mini`                  | Modelo usado quando a API está configurada                                |
| `AI_TIMEOUT`             | `15`                           | Timeout em segundos para chamadas ao modelo                               |

## Segurança e conta administrativa

- Existe somente uma conta na tabela `users`; não há cadastro público nem
  criação automática de `admin/admin`.
- `python manage.py init-admin` cria a conta inicial e armazena somente o hash
  Werkzeug da senha. `python manage.py change-password` permite recuperação
  administrativa pelo terminal, sem e-mail público.
- Todas as páginas, uploads, downloads e ações internas exigem a sessão
  autenticada; APIs exigem essa sessão ou o `API_TOKEN` configurado no backend.
  A landing page, arquivos estáticos e a tela de login são os únicos recursos públicos.
- Sessões usam cookies `HttpOnly`, `SameSite=Lax`, expiração por inatividade,
  rotação após login e proteção CSRF em formulários e requisições mutáveis.
- Tentativas de login são limitadas por endereço; credenciais incorretas
  recebem resposta genérica. Tokens de API são aceitos somente no header
  `X-API-Token`.
- `AI_API_KEY`, `OPENAI_API_KEY`, `API_TOKEN` e credenciais SMTP permanecem no
  backend via variáveis de ambiente e nunca são inseridos em HTML, JavaScript,
  URLs ou logs. O service worker não armazena páginas autenticadas.
- Para uso pessoal, mantenha `HOST=127.0.0.1`. Se HTTPS for utilizado,
  configure `SESSION_COOKIE_SECURE=1`; login não substitui firewall, proxy ou
  outras proteções de rede.

## Rotas e endpoints

### Interface web

| Método   | Rota                            | Descrição                                                    |
|----------|---------------------------------|--------------------------------------------------------------|
| GET      | `/`                             | Página inicial (landing)                                     |
| GET      | `/tasks`                        | Lista tarefas (filtros, busca, ordenação e paginação)        |
| GET      | `/create`                       | Formulário de nova tarefa                                    |
| POST     | `/create`                       | Cria a tarefa (com tags, subtarefas e anexos)                |
| GET      | `/edit/<id>`                    | Formulário de edição                                         |
| POST     | `/edit/<id>`                    | Atualiza a tarefa                                            |
| GET      | `/task/<id>`                    | Detalhe da tarefa (subtarefas, comentários, Pomodoro)        |
| POST     | `/toggle/<id>`                  | Alterna status pendente/concluída                            |
| POST     | `/task/<id>/status/<status>`    | Define um status específico                                  |
| POST     | `/delete/<id>`                  | Exclui a tarefa (e seus anexos)                              |
| POST     | `/bulk`                         | Aplica ação em lote                                          |
| GET      | `/kanban`                       | Quadro Kanban                                                |
| POST     | `/kanban/move/<id>`             | Move tarefa entre colunas (JSON ou formulário)               |
| GET      | `/insights`                     | Insights de produtividade                                    |
| GET      | `/calendar`                     | Calendário mensal                                            |
| POST     | `/calendar/reschedule/<id>`     | Reagenda o prazo de uma tarefa                               |
| GET/POST | `/export.csv`, `/export.json`   | Exportação (GET) — respectivamente CSV e JSON                |
| POST     | `/import`                       | Importação CSV/JSON                                          |
| GET      | `/reminders`                    | Página de envio de lembretes                                 |
| POST     | `/reminders`                    | Envia lembretes (campo `days`)                               |
| POST     | `/notify/overdue`               | Dispara notificação de tarefas atrasadas                     |
| GET      | `/notifications`                | Notificações in-app                                          |
| POST     | `/notifications/read`           | Marca todas como lidas                                       |
| GET      | `/ai`                           | Página do assistente conversacional                          |
| GET/POST | `/login`                        | Autenticação obrigatória                                     |
| POST     | `/logout`                       | Invalida a sessão atual                                      |
| GET      | `/account/password`             | Formulário autenticado para alterar a senha                 |
| GET      | `/uploads/<filename>`           | Download autenticado de um anexo                             |
| POST     | `/attachments/<id>/delete`      | Remove um anexo autenticado                                  |
| GET      | `/favicon.ico`                  | Favicon da aplicação                                         |
| GET      | `/service-worker.js`            | Service worker (PWA)                                         |

### Subtarefas e comentários

| Método | Rota                                    | Descrição                     |
|--------|-----------------------------------------|-------------------------------|
| POST   | `/task/<id>/subtasks`                   | Adiciona subtarefa            |
| POST   | `/subtasks/<id>/toggle`                 | Alterna subtarefa             |
| POST   | `/subtasks/<id>/delete`                 | Remove subtarefa              |
| POST   | `/task/<id>/comments`                   | Adiciona comentário           |
| POST   | `/comments/<id>/delete`                 | Remove comentário             |

### Parâmetros de consulta em `GET /tasks`

| Parâmetro       | Valores                                                                 | Descrição                     |
|-----------------|-------------------------------------------------------------------------|-------------------------------|
| `status`        | `todas`, `pendentes`, `em_andamento`, `concluidas`, `atrasadas`, `hoje` | Filtro por status             |
| `priority`      | `todas`, `alta`, `media`, `baixa`                                       | Filtro por prioridade         |
| `tag`           | nome da tag                                                             | Filtro por etiqueta           |
| `search`        | texto                                                                   | Busca em título/descrição     |
| `sort`          | `created_desc`, `created_asc`, `due_asc`, `due_desc`, `priority_desc`, `urgency` | Ordenação          |
| `due_from`      | `YYYY-MM-DD`                                                            | Prazo inicial                 |
| `due_to`        | `YYYY-MM-DD`                                                            | Prazo final                   |
| `has_attachment`| `1`, `0`                                                                | Com/sem anexos                |
| `no_due`        | `1`                                                                     | Apenas sem prazo              |
| `recurrence`    | `todas`, `nenhuma`, `diaria`, `semanal`, `mensal`                       | Filtro por recorrência        |
| `page`          | inteiro                                                                 | Página da listagem (8 itens)  |
| `lang`          | `pt`, `en`                                                              | Idioma da interface           |

### API (JSON)

| Método | Rota                     | Descrição                                                        |
|--------|--------------------------|------------------------------------------------------------------|
| GET    | `/api/tasks`             | Lista tarefas (aceita os mesmos filtros de `/tasks` e paginação) |
| POST   | `/api/tasks`             | Cria uma tarefa (201; 400 em dados inválidos)                    |
| GET    | `/api/tasks/<id>`        | Retorna uma tarefa (404 se não existir)                          |
| PUT    | `/api/tasks/<id>`        | Atualiza campos de uma tarefa                                    |
| PATCH  | `/api/tasks/<id>`        | Atualização parcial de campos                                    |
| DELETE | `/api/tasks/<id>`        | Exclui a tarefa                                                  |
| POST   | `/api/tasks/bulk`        | Ação em lote (`ids`, `action`, `priority`)                       |
| GET    | `/api/notifications`     | Últimas notificações                                             |
| GET    | `/api/command-palette`   | Busca usada pela paleta de comandos (`?q=...`)                   |
| POST   | `/api/focus`             | Registra sessão de foco (`minutes`, `kind`, `task_id`)           |
| POST   | `/api/ai/chat`           | Conversa com o assistente (`message`, `history` opcional)        |
| POST   | `/api/ai/chat/clear`     | Limpa o histórico da conversa                                    |
| POST   | `/api/ai/suggest`        | Sugestão local de prioridade, prazo, tags e subtarefas           |

Exemplo de resposta:

```json
{
  "tasks": [
    {
      "id": 1,
      "title": "Estudar Python",
      "description": "Capítulo 3",
      "priority": "media",
      "status": "pendente",
      "due_date": "2026-09-01",
      "created_at": "2026-08-28T10:00:00",
      "updated_at": "2026-08-28T10:00:00",
      "is_overdue": false,
      "is_due_today": false,
      "tags": ["estudo"],
      "attachments": [
        { "id": 1, "filename": "nota.txt", "url": "/uploads/abc123_nota.txt" }
      ],
      "subtasks": [{ "id": 1, "title": "Ler capítulo", "done": false }]
    }
  ]
}
```

Exemplo de criação via API (com `API_TOKEN` configurado):

```bash
curl -X POST http://localhost:5000/api/tasks \
  -H "Content-Type: application/json" \
  -H "X-API-Token: seu-token" \
  -d '{"title": "Estudar Flask", "priority": "alta", "tags": ["estudo"]}'
```

Com `API_TOKEN` configurado, envie-o somente no header (nunca em query string):

```bash
curl -H "X-API-Token: seu-token" http://localhost:5000/api/tasks
```

Sem `API_TOKEN`, as APIs exigem a sessão autenticada do administrador e os
requests mutáveis também precisam do token CSRF da sessão.

## Modelo de dados

### `Task`

| Campo         | Tipo          | Obrigatório | Padrão      | Descrição                                  |
|---------------|---------------|-------------|-------------|--------------------------------------------|
| `id`          | Integer (PK)  | Sim         | —           | Identificador único                        |
| `title`       | String(200)   | Sim         | —           | Título da tarefa                           |
| `description` | Text          | Não         | `""`        | Descrição detalhada                        |
| `priority`    | String(10)    | Sim         | `media`     | `alta`, `media` ou `baixa`                 |
| `status`      | String(15)    | Sim         | `pendente`  | `pendente`, `em_andamento` ou `concluida`  |
| `recurrence`  | String(10)    | Sim         | `nenhuma`   | `nenhuma`, `diaria`, `semanal` ou `mensal` |
| `due_date`    | Date          | Não         | `NULL`      | Prazo limite                               |
| `created_at`  | DateTime      | Sim         | agora       | Data de criação                            |
| `updated_at`  | DateTime      | Sim         | agora       | Data da última atualização                 |

**Propriedades calculadas**

- `is_overdue` — `True` se o prazo é anterior a hoje e a tarefa não está concluída.
- `is_due_today` — `True` se o prazo é hoje e a tarefa não está concluída.
- `subtask_progress` — `total`, `done` e `percent` das subtarefas.
- `urgency_score` — pontuação usada para sugerir a próxima tarefa (prioridade + prazo).

Relações: `tags` (N:N via `task_tags`), `attachments`, `subtasks`, `comments`, `activities` e `focus_sessions` (1:N, cascata onde aplicável).

### Outras tabelas

| Tabela            | Campos principais                                                                 | Descrição                                      |
|-------------------|-----------------------------------------------------------------------------------|------------------------------------------------|
| `tags`            | `id`, `name` (único)                                                              | Etiquetas reutilizáveis                        |
| `users`           | `id`, `username` (único), `password_hash`, `created_at`                          | Única conta administrativa                    |
| `attachments`     | `id`, `task_id`, `filename`, `stored_name`, `created_at`                          | Arquivos anexados                              |
| `subtasks`        | `id`, `task_id`, `title`, `done`, `created_at`                                    | Checklist da tarefa                            |
| `comments`        | `id`, `task_id`, `author`, `body`, `created_at`                                   | Comentários                                    |
| `activities`      | `id`, `task_id`, `action`, `detail`, `created_at`                                 | Histórico de alterações                        |
| `notifications`   | `id`, `message`, `kind`, `read`, `created_at`                                     | Alertas in-app                                 |
| `focus_sessions`  | `id`, `task_id`, `minutes`, `kind` (`focus`/`break`), `completed`, `created_at`   | Sessões do Pomodoro                            |

## Anexos

- Extensões permitidas: `pdf`, `png`, `jpg`, `jpeg`, `gif`, `txt`, `doc`, `docx`, `zip`.
- Tamanho máximo por requisição: **5 MB** (configurável via `MAX_CONTENT_LENGTH`).
- Arquivos são salvos em `uploads/` com um prefixo UUID e baixados por `/uploads/<stored_name>`.
- A remoção de um anexo (`/attachments/<id>/delete`) apaga também o arquivo do disco.

## Notificações, lembretes e automação

- **Atrasadas** (`/notify/overdue`): envia a lista de tarefas com prazo vencido e não concluídas.
- **Lembretes** (`/reminders`): envia tarefas que vencem em até `days` dias **e** as atrasadas.
- **In-app** (`/notifications`): alertas de atraso/prazo próximo criados no máximo uma vez por dia, com contador de não lidas no menu.
- **Automação opcional**: com `AUTO_REMINDERS=1`, o app dispara lembretes automaticamente no máximo a cada `AUTO_REMINDERS_MINUTES` (mínimo efetivo de 5 minutos), usando `REMINDER_DAYS_BEFORE`. É uma automação best-effort no processo web; para agendamento robusto em produção, use um cron/worker externo.
- Com `MAIL_MODE=console` (padrão), o conteúdo é impresso no terminal — útil para desenvolvimento.
- Com `MAIL_MODE=smtp`, o envio é feito via SMTP (com suporte opcional a TLS e autenticação).

## Kanban, paleta de comandos e PWA

- **Kanban**: `/kanban` mostra três colunas por status. Arraste um cartão para outra coluna (ou use o seletor no cartão) para atualizar o status; a contagem das colunas é ajustada na hora.
- **Paleta de comandos**: `Ctrl+K` / `Cmd+K` abre a busca global; `/` também abre quando o foco não está em um campo de texto. Use ↑/↓ para navegar, Enter para abrir e Esc para fechar.
- **Insights e foco**: os gráficos e indicadores são calculados no servidor; sessões do Pomodoro são enviadas por `/api/focus` e consolidadas em `/insights`.
- **PWA**: `static/manifest.webmanifest` + `static/service-worker.js` permitem instalar o app e navegar offline usando o cache. Recursos dinâmicos (API, envio de e-mail) ainda exigem conexão.

## Assistente IA

A página `/ai` oferece uma conversa contínua (o histórico fica no navegador e na sessão do servidor; o botão **Limpar conversa** reinicia ambos).

**Modo local (padrão, sem chave de API):**
- Conversa com small talk, respostas variadas e acompanhamento do contexto: "minhas pendentes" → "detalhes da primeira" → "por quê?".
- Perguntas sobre tarefas: resumo, atrasadas, prazo para hoje, busca, detalhes e sugestão do próximo passo.
- Ações por conversa: `criar tarefa pagar boleto amanhã`, `concluir tarefa X`, `mude a prioridade para alta`, `apagar tarefa X` (excluir pede confirmação com `sim`/`não`).
- Para assuntos fora do escopo, responde com honestidade em vez de inventar uma tarefa.

**Modo com modelo externo (opcional):**
- Defina `AI_API_KEY` (ou `OPENAI_API_KEY`); opcionalmente `AI_BASE_URL`, `AI_MODEL` e `AI_TIMEOUT`.
- Qualquer provedor compatível com a API de chat da OpenAI funciona (OpenAI, Together, Groq, etc.).
- O modelo recebe o resumo das tarefas e o histórico recente; se a chamada falhar, o assistente volta ao modo local automaticamente.
- Ações sobre tarefas continuam sendo executadas localmente, com confirmação quando necessário.

No serviço systemd de usuário, configure as variáveis em `~/.config/task-manager.env` e reinicie:

```bash
systemctl --user restart task-manager.service
```

## Internacionalização

- Idiomas: **Português (`pt`, padrão)** e **Inglês (`en`)**.
- As traduções ficam em `i18n.py` (dicionário `TRANSLATIONS`), sem dependências externas.
- Qualquer rota aceita `?lang=pt` ou `?lang=en`; a escolha é guardada na sessão.
- Datas são formatadas conforme o idioma (`DATE_FORMATS`).

## Tema, layout e acessibilidade

- **Tema claro/escuro** com alternância no topbar e preferência salva em `localStorage` (aplicada antes do CSS para evitar flash).
- **Sidebar colapsável** com estado persistente.
- **Breadcrumbs** nas páginas internas e **mensagens flash** dispensáveis (auto-ocultam após 4s).
- **Skip link**, foco visível, atributos ARIA, `aria-live` e suporte a `prefers-reduced-motion`.
- **Atalhos de teclado** na paleta de comandos (Ctrl+K / Cmd+K, `/`, Esc, setas e Enter).

## Apresentação (slides)

O arquivo `slides.html` contém uma apresentação do projeto usando reveal.js, com **alternância de tema claro/escuro** no canto superior direito.

Abra diretamente no navegador:

```bash
xdg-open slides.html    # Linux
# open slides.html      # macOS
```

## Testes

A suíte usa apenas a biblioteca padrão (`unittest`) e um banco SQLite temporário, isolado por teste.

```bash
python3 tests.py
# ou
python3 -m unittest
```

Cobertura atual inclui os fluxos de autenticação (acesso sem login, login correto/incorreto, logout, expiração, limitação de tentativas, CSRF e proteção de APIs/arquivos), preservação do SQLite, além de render da home, criação/listagem, validação de título e data, edição, toggle de status, exclusão, filtro por status, paginação, troca de idioma, CRUD da API e conversa do assistente.

## Observações

- O `SECRET_KEY` deve ser configurado no ambiente e mantido secreto. Trocá-lo invalida as sessões existentes.
- A aplicação roda com `debug=False` e `HOST=127.0.0.1` por padrão. Para produção, use um servidor WSGI (ex.: Gunicorn) atrás de HTTPS.
- O banco SQLite fica em `instance/tasks.db` e os anexos em `uploads/`; o schema é criado/gatilho de forma leve na primeira requisição (`ensure_schema`).
- A PWA requer `localhost` ou HTTPS para registrar o service worker.
- Não há build step nem dependências JavaScript: o front-end usa CSS e JS vanilla servidos diretamente pelo Flask.

## Melhorias futuras sugeridas

- [ ] Testes automatizados para Kanban, insights, Pomodoro, PWA e notificações
- [ ] Migrações de banco formais (ex.: Flask-Migrate)
- [ ] Agendador externo (cron/worker) para lembretes em produção
- [ ] Limpeza do CSS legado (overrides históricos) e consolidação dos tokens de design

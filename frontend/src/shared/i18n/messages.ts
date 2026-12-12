import { demoMessages } from './demoMessages';

export type Locale = 'en' | 'ru';
export type LocalePreference = Locale | 'system';
type Plurals = { one: string; other: string; few?: string; many?: string };
export type MessageValues = Record<string, string | number>;

/** Keep product copy separate from verbatim Docker, model, and server content. */
const russian = {
  checking: 'Проверяем',
  unavailable: 'Недоступно',
  'Your browser session uses an HttpOnly cookie. CSRF authority stays only in memory.':
    'Браузерный сеанс использует HttpOnly cookie. CSRF хранится только в памяти.',
  'Saved container scope': 'Сохранённая область контейнера',
  'Use host scope': 'Исследовать весь хост',
  'A saved model or target is unavailable. Choose a current model or scope to continue.':
    'Сохранённая модель или область недоступна. Выберите актуальную модель или область для продолжения.',
  'The saved container selection is unavailable. Select a current container by its exact ID.':
    'Сохранённый контейнер недоступен. Выберите актуальный контейнер по точному ID.',
  'Restoring your workspace…': 'Восстанавливаем рабочее пространство…',
  'Sign in to DockSight': 'Войти в DockSight',
  'Could not connect to the DockSight API.': 'Не удалось подключиться к API DockSight.',
  'Make sure the DockSight server is running and retry the connection. Demo works without the API.':
    'Проверьте, запущен ли сервер DockSight, и повторите подключение. Демо доступно без API.',
  'Your session is no longer valid. Sign in again.': 'Сессия недействительна. Войдите снова.',
  'Saved chats stay on your DockSight backend. Sign in to reopen your workspace.':
    'Сохранённые чаты хранятся на сервере DockSight. Войдите, чтобы продолжить работу.',
  'Explore Demo': 'Открыть демо',
  'Exit Demo': 'Выйти из демо',
  'Sign out': 'Выйти',
  'Could not restore saved workspace. Retry the read.':
    'Не удалось восстановить рабочее пространство. Повторите загрузку.',
  'Choose a configured host to continue. Saved evidence remains readable.':
    'Для продолжения выберите настроенный хост. Сохранённые наблюдения доступны для чтения.',
  'Loading saved chat…': 'Загружаем сохранённый чат…',
  'Could not refresh saved chat. Retry the read.': 'Не удалось обновить сохранённый чат. Повторите загрузку.',
  'Could not open saved chat. Retry the read.': 'Не удалось открыть сохранённый чат. Повторите загрузку.',
  'Could not create saved chat. Retry manually.': 'Не удалось создать сохранённый чат. Повторите вручную.',
  'Workspace preferences could not be saved. Choose the preference again to retry.':
    'Не удалось сохранить настройки. Повторите выбор.',
  'Draft saved': 'Черновик сохранён',
  'Saving draft…': 'Сохраняем черновик…',
  'This chat changed in another tab. Your draft is unsaved.': 'Чат изменён в другой вкладке. Ваш черновик не сохранён.',
  'Draft unsaved': 'Черновик не сохранён',
  'Reload saved draft': 'Загрузить сохранённый черновик',
  'Use this draft': 'Использовать этот черновик',
  'Retry save': 'Повторить сохранение',
  'Saved chats': 'Сохранённые чаты',
  'Diagnosis running': 'Диагностика выполняется',
  'Diagnosis running: {title}': 'Диагностика выполняется в чате «{title}»',
  'Search chats': 'Поиск по чатам',
  'Search containers': 'Поиск контейнеров',
  'Clear search': 'Очистить поиск',
  'No matching chats.': 'Чаты не найдены.',
  'No matching containers.': 'Контейнеры не найдены.',
  'Searching…': 'Поиск…',
  'Could not load search results.': 'Не удалось загрузить результаты поиска.',
  'More results': 'Ещё результаты',
  'Could not open this container.': 'Не удалось открыть контейнер.',
  'Search scope: {scope}': 'Область поиска: {scope}',
  'Back to latest answer': 'К последнему ответу',
  'Refresh saved chats': 'Обновить сохранённые чаты',
  'Loading saved chats…': 'Загружаем сохранённые чаты…',
  'No saved chats yet.': 'Сохранённых чатов пока нет.',
  'Untitled chat': 'Чат без названия',
  'Delete saved chat: {title}': 'Удалить сохранённый чат: {title}',
  'Could not load saved chats.': 'Не удалось загрузить сохранённые чаты.',
  'Could not delete chat. Running diagnoses must finish or be stopped first.':
    'Не удалось удалить чат. Дождитесь завершения диагностики или остановите её.',
  'Older chats': 'Предыдущие чаты',
  'Delete saved chat': 'Удалить сохранённый чат',
  'Delete the chat “{title}” with all its messages and its draft?':
    'Удалить чат «{title}» со всеми сообщениями и черновиком?',
  'The chat cannot be restored. The server keeps Docker action records to prevent accidental repeats.':
    'Восстановить чат нельзя. Сервер сохранит записи об операциях Docker, чтобы предотвратить их случайный повтор.',
  'Delete chat': 'Удалить чат',
  'Reconnect after refreshing this tab.': 'После обновления вкладки подключитесь снова.',
  'Saved chats stay on your backend.': 'Чаты хранятся на вашем сервере.',
  'Only acknowledged drafts are restored.': 'Восстанавливаются только сохранённые черновики.',
  'Demo chats are simulated and live only in this tab.': 'Демо-чаты симулируются и хранятся только в этой вкладке.',
  'Continuing a chat gathers fresh Docker evidence.': 'При продолжении чата собираются новые наблюдения Docker.',
  'Same-origin API login restores your session after refresh. A separate-origin API uses transient bearer access and requires reconnecting.':
    'Вход через API на том же сайте восстанавливается после обновления. Для API на другом сайте нужно подключиться снова.',
  'The token is cleared after login. Cookie and CSRF credentials are never stored in browser storage.':
    'Токен очищается после входа. Cookie и CSRF не записываются в хранилище браузера.',
  'Older answers': 'Предыдущие ответы',
  '{count} saved questions': {
    one: '{count} сохранённый вопрос',
    few: '{count} сохранённых вопроса',
    many: '{count} сохранённых вопросов',
    other: '{count} сохранённого вопроса',
  },
  '{count} diagnostic attempts': {
    one: '{count} попытка диагностики',
    few: '{count} попытки диагностики',
    many: '{count} попыток диагностики',
    other: '{count} попытки диагностики',
  },
  'Saved {time} · historical evidence': 'Сохранено {time} · исторические наблюдения',
  'This saved action is unavailable. Run a new diagnosis for current evidence.':
    'Сохранённое действие недоступно. Запустите новую диагностику для актуальных наблюдений.',
  'Observation disconnected. Reconnecting to the saved turn.':
    'Наблюдение прервано. Подключаемся к сохранённой диагностике.',
  'This saved turn is unavailable.': 'Сохранённая диагностика недоступна.',
  'Sign in again to observe this saved turn.': 'Войдите снова для просмотра сохранённой диагностики.',
  'Could not submit the question. Check saved history before trying again.':
    'Не удалось отправить вопрос. Проверьте сохранённые чаты перед повторной попыткой.',
  'Could not stop the diagnosis. Check the saved turn.':
    'Не удалось остановить диагностику. Проверьте её сохранённое состояние.',
  'Could not load older answers.': 'Не удалось загрузить предыдущие ответы.',
  'Unsupported saved answer': 'Неподдерживаемый сохранённый ответ',
  'This saved answer uses an unsupported schema.': 'Формат сохранённого ответа не поддерживается.',
  interrupted: 'Прервано',
  'About investigation scope': 'Об области диагностики',
  'Leave Automatic to investigate the host. Name a project, stack, or container in your question to narrow the scope.':
    'Оставьте «Автоматически», чтобы проверить хост. Укажите проект, стек или контейнер в вопросе, чтобы сузить область.',
  'Host overview': 'Обзор хоста',
  'Docker host inventory': 'Список контейнеров хоста Docker',
  'Observed containers': 'Наблюдаемые контейнеры',
  'Needs review': 'Требуют внимания',
  'Local Docker containers only. Remote Swarm replicas are not included.':
    'Только локальные контейнеры Docker. Реплики Swarm на других узлах не учитываются.',
  'Observation limits reached. More containers or group choices may exist.':
    'Достигнуты лимиты обзора. Могут существовать другие контейнеры или группы.',
  'Group discovery is incomplete. Local container observations are retained.':
    'Список групп неполон. Наблюдения локальных контейнеров сохранены.',
  'No observed group': 'Группа не определена',
  'Investigate container': 'Исследовать контейнер',
  'No containers in this observation.': 'В этом наблюдении нет контейнеров.',
  'Container preview omitted by collection limits.': 'Список контейнеров опущен из-за лимитов сбора.',
  'Actions unavailable': 'Действия недоступны',
  'Narrow to an observed group': 'Исследовать найденную группу',
  'Starts a new investigation. Your draft is preserved.': 'Начнётся новое расследование. Черновик будет сохранён.',
  'Automatic log reads are limited to four local containers.':
    'Автоматический сбор логов ограничен четырьмя локальными контейнерами.',
  'Investigate this container ({id}). What happened, and what evidence supports it?':
    'Проверь этот контейнер ({id}). Что произошло и какие наблюдения это подтверждают?',
  'Inspecting host observations': 'Проверка наблюдений хоста',
  'Health: healthy': 'В норме',
  'Health: unhealthy': 'Сбой',
  'Health: starting': 'Проверяется',
  'Health: not reported': 'Нет данных',
  'Docker healthcheck': 'Проверка здоровья Docker',
  Healthcheck: 'Проверка здоровья',
  'Last healthcheck': 'Последняя проверка',
  'Healthcheck passed': 'Пройдена',
  'Healthcheck failed': 'Не пройдена',
  'The model context window is full. Narrow the question or increase the configured context size.':
    'Контекстное окно модели заполнено. Уточните вопрос или увеличьте размер контекста в настройках.',
  'The model response reached its output limit. Ask for a shorter answer or increase the output limit.':
    'Ответ модели достиг лимита вывода. Запросите более короткий ответ или увеличьте лимит в настройках.',
  Retry: 'Повторить',
  'Choose model': 'Выбрать модель',
  'Model selection is available after this answer finishes.': 'Модель можно сменить после завершения ответа.',
  'Demo models · no provider requests': 'Демо-модели · без запросов к провайдерам',
  'Could not load providers. Your current model is unchanged.':
    'Не удалось загрузить провайдеров. Текущая модель сохранена.',
  'Loading providers…': 'Загружаем провайдеров…',
  'Not configured': 'Не настроен',
  'Search models': 'Поиск моделей',
  'Refresh models': 'Обновить модели',
  'Could not refresh the catalog. Showing previously received or configured models.':
    'Не удалось обновить список. Показаны ранее полученные модели и модели из настроек.',
  'Refreshing models…': 'Обновляем модели…',
  'Loading models…': 'Загружаем модели…',
  'Models: {count}': 'Моделей: {count}',
  Models: 'Модели',
  'No matching models.': 'Подходящих моделей нет.',
  'No models were returned.': 'Список моделей пуст.',
  'Applies to the next question. History is preserved.': 'Применяется к следующему вопросу. История сохраняется.',
  ...demoMessages,
  'Group clarification': 'Уточнение группы',
  'Resource clarification': 'Уточнение ресурса',
  'Which resource do you mean?': 'Какой ресурс вы имеете в виду?',
  'This name matches different resources. Choose one to continue the same question.':
    'Это имя совпадает у разных ресурсов. Выберите нужный, чтобы продолжить тот же вопрос.',
  'Choose a group to continue': 'Выберите группу, чтобы продолжить',
  'Select the observed group you meant. The original question will continue with that exact scope.':
    'Выберите нужную группу из найденных. Исходный вопрос продолжится для выбранной группы.',
  awaiting_selection: 'Ожидает выбора ресурса',
  'Requesting group selection': 'Уточнение выбора группы',
  'Container evidence: {name}': 'Доказательства контейнера: {name}',
  'State was not included in this answer.': 'Состояние не включено в этот ответ.',
  'No log card was returned for this container.': 'Карточка логов для этого контейнера не получена.',
  'Collapse logs': 'Свернуть логи',
  'Expand logs': 'Развернуть логи',
  'Investigation scope': 'Область диагностики',
  Automatic: 'Автоматически',
  Scope: 'Область',
  'Observation sources': 'Источники наблюдений по ресурсам',
  'Observation ID': 'ID наблюдения',
  'All containers': 'Все контейнеры',
  'Compose projects': 'Проекты Compose',
  'Swarm stacks': 'Стеки Swarm',
  Group: 'Группа',
  'Reading groups…': 'Читаем группы…',
  'Choose a group': 'Выберите группу',
  'Diagnose group': 'Диагностировать группу',
  'Refresh groups': 'Обновить группы',
  'Could not read stacks. Swarm requires a manager on this host.':
    'Не удалось прочитать стеки. Для Swarm нужен manager на выбранном хосте.',
  'Could not read Compose projects. Retry the group read.':
    'Не удалось прочитать проекты Compose. Повторите запрос групп.',
  'No groups of this kind were returned.': 'Группы этого типа не получены.',
  'Group inventory may be incomplete.': 'Список участников группы может быть неполным.',
  'Investigate the {kind} group {name}. Check every member and explain the failures.':
    'Проверь группу {kind} {name}. Проверь всех участников и объясни сбои.',
  'Partially explained': 'Причина объяснена частично',
  'Immediate failure': 'Непосредственная причина сбоя',
  'Underlying cause': 'Первопричина',
  'Still unknown': 'Пока неизвестно',
  'Group observations': 'Наблюдения группы',
  'Swarm stack': 'Стек Swarm',
  'containers running': 'контейнеров работает',
  'task replicas running': 'реплик задач работает',
  'task replicas': 'реплик задач',
  'Service counts include remote nodes. Container logs are limited to this engine.':
    'Счётчики сервисов учитывают удалённые узлы. Логи контейнеров доступны только на выбранном Docker Engine.',
  Service: 'Сервис',
  'Log read failed': 'Не удалось прочитать логи',
  'Logs not collected': 'Логи не собраны',
  'Problem containers with logs: {collected} / {total}': 'Проблемных контейнеров с логами: {collected} / {total}',
  'Inspecting group members': 'Проверка участников группы',
  'Resolving diagnostic scope': 'Определение области диагностики',
  'Local container discovery failed. Group observations are retained.':
    'Не удалось получить локальные контейнеры. Наблюдения группы сохранены.',
  'Supporting observations': 'Подтверждающие наблюдения',
  'Group members': 'Участники группы',
  'Collection limit reached': 'Достигнут лимит сбора',
  'Read unavailable': 'Чтение недоступно',
  'Local container log coverage': 'Охват логов локальных контейнеров',
  'Read-only diagnosis': 'Диагностика без изменений',
  Actions: 'Действия',
  'Available operations': 'Доступные операции',
  'Suggested by model': 'Предложено моделью',
  'Supporting evidence': 'Подтверждающие наблюдения',
  'Stop the restart loop while reviewing the configuration error.':
    'Остановите цикл перезапусков на время проверки ошибки конфигурации.',
  'Checks refresh every minute while this tab is visible.': 'Проверяем каждую минуту, пока вкладка видима.',
  'Automatic checks retry with increasing intervals.': 'Повторяем автоматические проверки с увеличением интервала.',
  'Automatic checks stopped. Retry manually.': 'Автоматические проверки остановлены. Повторите проверку вручную.',
  'Diagnostic trace': 'Трассировка диагностики',
  'Back to steps': 'К списку шагов',
  '{count} recorded steps': 'Шагов записано: {count}',
  'Not recorded': 'Не записана',
  'No trace was recorded for this turn. Run a new diagnosis to capture its steps.':
    'Трассировка этого запроса не записана. Запустите новую диагностику, чтобы увидеть её шаги.',
  'Copy trace': 'Скопировать трассировку',
  'Trace copied': 'Трассировка скопирована',
  'Could not copy trace': 'Не удалось скопировать трассировку',
  'Simulated trace · no model request': 'Демонстрационная трассировка · без обращения к модели',
  'Recorded by the diagnostic backend': 'Записано бэкендом диагностики',
  'Request ID': 'ID запроса',
  'Turn ID': 'ID диагностики',
  'Recorded diagnostic steps': 'Записанные шаги диагностики',
  'Trace step details': 'Детали шага трассировки',
  'Waiting for the first recorded step…': 'Ожидаем первый шаг…',
  Interrupted: 'Прервано',
  Running: 'Выполняется',
  Duration: 'Длительность',
  '{duration} ms': '{duration} мс',
  'Input tokens': 'Входные токены',
  'Output tokens': 'Выходные токены',
  'Collecting evidence with the model': 'Сбор доказательств с моделью',
  'Reviewing evidence for restart': 'Проверка оснований для перезапуска',
  'Generating the final response': 'Формирование ответа',
  'Repairing the model response': 'Исправление ответа модели',
  'Validating schema and evidence': 'Проверка схемы и доказательств',
  'Unapproved tool request': 'Запрос неразрешённого инструмента',
  'The stream ended before this step reported a result. Its completion is unknown.':
    'Поток завершился до получения результата этого шага. Его завершение не подтверждено.',
  'The schema and evidence references passed validation. Cards were assembled by the backend.':
    'Схема и ссылки на доказательства прошли проверку. Карточки собраны бэкендом.',
  'Model proposal · sanitized': 'Предложение модели · очищено',
  'Debug next request': 'Отладить следующий запрос',
  'Debug preview': 'Отладочные данные',
  'Some debug steps exceeded the preview size limit.': 'Некоторые шаги отладки превысили допустимый размер просмотра.',
  'Model response · sanitized': 'Ответ модели · очищено',
  'Sanitized model response': 'Очищенный ответ модели',
  'Adapter output: assistant text and requested tools. Tool arguments are untrusted until validated.':
    'Ответ адаптера: текст модели и запрошенные инструменты. Аргументы инструментов требуют проверки.',
  'No displayable model response has been received.': 'Ответ модели для просмотра пока не получен.',
  'Recognized proposal fields before card assembly. Formatting and secrets may be changed.':
    'Разрешённые поля ответа до сборки карточек. Форматирование и секретные значения могут быть изменены.',
  'Sanitized model proposal': 'Очищенное предложение модели',
  'Proposal unavailable. Invalid or oversized response bodies are withheld.':
    'Предложение недоступно. Некорректное или слишком большое содержимое ответа не передаётся.',
  'Preview limited to 16 KiB. The displayed response is incomplete.':
    'Просмотр ограничен 16 КиБ. Показан неполный ответ.',
  'This trace stays in this tab. Prompts, hidden reasoning, and provider-native data are excluded.':
    'Трассировка хранится в этой вкладке. Промпты, скрытые рассуждения и служебные данные провайдера не передаются.',
  'Inventory observed {time} · refreshes every 10 seconds': 'Список получен в {time} · обновляется каждые 10 секунд',
  'State refreshes every 10 seconds · logs and metrics refresh manually.':
    'Состояние обновляется каждые 10 секунд · логи и метрики обновляются вручную.',
  'This container no longer exists on the selected host.': 'Этот контейнер больше не существует на выбранном хосте.',
  'Workspace: choose host': 'Рабочее пространство: выбрать хост',
  'Choose a host': 'Выбрать хост',
  'Choose a configured Docker host. Selecting another host starts a separate session.':
    'Выберите настроенный хост Docker. При выборе другого хоста начнётся отдельная сессия.',
  'Current host': 'Текущий хост',
  'Refreshing container list…': 'Обновляем список контейнеров…',
  'Container list refreshed': 'Список контейнеров обновлён',
  'List received at {time}': 'Список получен в {time}',
  API: 'API',
  Docker: 'Docker',
  Model: 'Модель',
  Provider: 'Провайдер',
  Available: 'Доступно',
  'Not checked': 'Не проверено',
  'System status': 'Состояние системы',
  'View system status': 'Посмотреть состояние системы',
  'API & authorization': 'API и авторизация',
  'Provider & model': 'Провайдер и модель',
  'No host selected': 'Хост не выбран',
  'Check again': 'Проверить снова',
  'Checking dependencies…': 'Проверяем подключения…',
  'No background polling': 'Автоматического опроса нет',
  'API and authorization verified.': 'API доступен, авторизация подтверждена.',
  'The API rejected the bearer token.': 'API отклонил токен авторизации.',
  'API access is denied. Check permissions and allowed origins.':
    'Доступ к API запрещён. Проверьте права и разрешённые источники.',
  'No connection to the API. Check the endpoint and network.': 'Нет соединения с API. Проверьте адрес и сеть.',
  'Status checks are not supported by this API.': 'Этот API не поддерживает проверку состояния системы.',
  'The API could not complete the status check.': 'API не смог завершить проверку состояния системы.',
  'Demo statuses are simulated. No connections are checked.':
    'Статусы в демо смоделированы. Реальные подключения не проверяются.',
  'Dependency results are from the previous successful check.':
    'Показаны результаты последней успешной проверки подключений.',
  'Tools and structured output have not been tested.': 'Вызов инструментов и структурированный ответ не проверялись.',
  'This check reads metadata only and never generates an answer.':
    'Проверка читает только метаданные и не генерирует ответ.',
  'Provider and model settings are managed on the server.': 'Настройки провайдера и модели задаются на сервере.',
  'Docker is unavailable for this host. Diagnosis cannot collect evidence. Check the connection and try again.':
    'Docker выбранного хоста недоступен. Диагностика не сможет собрать данные. Проверьте подключение и повторите проверку.',
  'The configured model is unavailable. You can still inspect Docker directly.':
    'Настроенная модель недоступна. Данные Docker можно просматривать напрямую.',
  'The model provider is unavailable. You can still inspect Docker directly.':
    'Провайдер модели недоступен. Данные Docker можно просматривать напрямую.',
  'Availability check succeeded.': 'Проверка доступности выполнена успешно.',
  'Select a configured host to check Docker.': 'Выберите настроенный хост для проверки Docker.',
  'The availability check timed out.': 'Время проверки доступности истекло.',
  'Could not connect to the provider.': 'Не удалось подключиться к провайдеру.',
  'Could not connect to the selected Docker host.': 'Не удалось подключиться к выбранному хосту Docker.',
  'The provider rejected its server-configured credentials.':
    'Провайдер отклонил учётные данные, настроенные на сервере.',
  'Model metadata access is denied; generation access was not tested.':
    'Доступ к метаданным модели запрещён; возможность генерации не проверялась.',
  'The provider does not expose a supported model metadata endpoint.':
    'Провайдер не предоставляет поддерживаемый API метаданных модели.',
  'The configured model was not found by the provider.': 'Провайдер не нашёл настроенную модель.',
  'The model is not in the returned catalog; aliases and generation were not tested.':
    'Модель отсутствует в полученном каталоге; псевдонимы и генерация не проверялись.',
  'The provider rate-limited the availability check.': 'Провайдер ограничил частоту запросов проверки доступности.',
  'The provider could not complete the availability check.': 'Провайдер не смог завершить проверку доступности.',
  'The provider returned unsupported or oversized metadata.':
    'Провайдер вернул неподдерживаемые или слишком большие метаданные.',
  'Metadata checks are not configured for this model adapter.':
    'Проверка метаданных для этого адаптера модели не настроена.',
  'The availability check could not finish.': 'Не удалось завершить проверку доступности.',
  'Model availability was not checked because the provider check failed.':
    'Доступность модели не проверена из-за ошибки проверки провайдера.',
  'Refresh failed': 'Не удалось обновить список',
  'Showing the last received list.': 'Показан последний полученный список.',
  'Container overview': 'Обзор контейнера',
  'Container facts': 'Факты о контейнере',
  'Read-only · no model request': 'Только чтение · без запроса к модели',
  'Back to investigation': 'Вернуться к расследованию',
  'Refresh data': 'Обновить данные',
  'Retry data': 'Повторить загрузку данных',
  Diagnose: 'Диагностировать',
  'Diagnose in a new chat': 'Диагностика в новом чате',
  'Continue in current chat': 'Продолжить в текущем чате',
  'Why diagnosis is unavailable': 'Почему диагностика недоступна',
  'A request is running in the current chat.': 'В текущем чате выполняется запрос.',
  'A diagnosis is running in another chat on this host.': 'На этом хосте выполняется диагностика в другом чате.',
  'A diagnosis is already running on this host.': 'На этом хосте уже выполняется диагностика.',
  'Opening the chat…': 'Открываем чат…',
  'Open or create a chat to start a diagnosis.': 'Откройте или создайте чат, чтобы начать диагностику.',
  'Could not save the chat. Retry saving to continue.': 'Не удалось сохранить чат. Повторите сохранение.',
  'The selected model could not be verified yet. Open the model picker to check it.':
    'Доступность выбранной модели пока не подтверждена. Откройте список моделей, чтобы проверить её.',
  'The selected scope could not be verified yet.': 'Доступность выбранной области пока не подтверждена.',
  'Refresh container data before starting a diagnosis.': 'Обновите данные контейнера перед диагностикой.',
  'Demo chats': 'Демо-чаты',
  'Refreshing container data…': 'Обновляем данные контейнера…',
  'Snapshot only · refresh manually for current data.': 'Снимок данных · для актуальных значений обновите вручную.',
  'Current metrics': 'Текущие метрики',
  'Memory usage': 'Использование памяти',
  'Memory limit': 'Лимит памяти',
  'One measurement · no metric history': 'Один замер · без истории метрик',
  'Compose project': 'Проект Compose',
  Started: 'Время запуска',
  Received: 'Получено',
  'None reported': 'Не указан',
  'Could not read container state.': 'Не удалось получить состояние контейнера.',
  'Could not read container logs.': 'Не удалось получить логи контейнера.',
  'Could not read container metrics.': 'Не удалось получить метрики контейнера.',
  'Could not read allowlisted environment.': 'Не удалось получить разрешённые переменные окружения.',
  'Showing the last successful observation.': 'Показаны данные последнего успешного запроса.',
  Language: 'Язык',
  System: 'Системный',
  'Container investigation': 'Диагностика контейнера',
  'Docker diagnostics': 'Диагностика Docker',
  'Configured host': 'Настроенный хост',
  'Loading hosts…': 'Загрузка хостов…',
  'No configured hosts': 'Нет настроенных хостов',
  'Connect a backend to begin': 'Подключите бэкенд для начала',
  'Retry hosts': 'Повторить загрузку хостов',
  Diagnostics: 'Диагностика',
  'DockSight: return to diagnosis': 'DockSight: вернуться к диагностике',
  'New investigation': 'Новое расследование',
  Containers: 'Контейнеры',
  'Refresh container inventory': 'Обновить список контейнеров',
  'Retry inventory': 'Повторить загрузку',
  'Reading Docker inventory…': 'Чтение списка контейнеров Docker…',
  'No containers on this host.': 'На этом хосте нет контейнеров.',
  'Sessions live in this tab.': 'Сессии хранятся в этой вкладке.',
  'Backend state is temporary.': 'Состояние бэкенда временное.',
  'About this workspace': 'Об этом пространстве',
  'Connect your API': 'Подключить свой API',
  'Return to demo': 'Вернуться в демо',
  'Skip to investigation': 'Перейти к расследованию',
  'Host and container inventory': 'Хосты и контейнеры',
  'Open host and containers': 'Открыть хосты и контейнеры',
  Workspace: 'Рабочее пространство',
  'Docker hosts': 'Хосты Docker',
  Demo: 'Демо',
  'API mode': 'Режим API',
  'Connect API': 'Подключить API',
  'Change connection': 'Изменить подключение',
  'Inventory observed {time} · snapshots, not a live feed': 'Список получен в {time} · снимок, не прямой эфир',
  'Docker diagnostics · host-scoped sessions': 'Диагностика Docker · сессии привязаны к хосту',
  'Ask DockSight': 'Спросить DockSight',
  'Simulated observations · no Docker changes': 'Пример наблюдений · без изменений в Docker',
  Scenario: 'Сценарий',
  'Demo scenario': 'Демо-сценарий',
  'Test error states': 'Проверить ошибки',
  'Demo host / EU': 'Демо-хост / EU',
  'Demo host / Empty': 'Демо-хост / Пустой',
  'Example data from a fictional host. Connect an API to diagnose your Docker.':
    'Пример данных вымышленного хоста. Подключите API для диагностики своего Docker.',
  'Simulated connection': 'Имитация подключения',
  'Requests succeed normally.': 'Запросы выполняются без ошибок.',
  'Submit a question to simulate a failure after collecting evidence.':
    'Отправьте вопрос, чтобы увидеть ошибку после сбора данных.',
  'The container list cannot load; submitting a question also fails.':
    'Список контейнеров не загружается; отправка вопроса тоже завершится ошибкой.',
  'The container list is empty; new questions return no container evidence.':
    'Список контейнеров пуст; новые вопросы вернут ответ без данных о контейнерах.',
  'After action confirmation': 'После подтверждения действия',
  'Action outcome': 'Результат действия',
  'Choose a result, review a container action, then confirm it. Shown cards stay unchanged.':
    'Выберите результат, откройте действие контейнера и подтвердите его. Данные в карточках останутся прежними.',
  'Demo connection behavior': 'Подключение в демо',
  Normal: 'Обычное',
  'Turn fails after collection': 'Ошибка после сбора данных',
  'Connection unavailable': 'Нет подключения',
  'Empty inventory': 'Пустой список контейнеров',
  'Demo action outcome': 'Результат действия в демо',
  Succeeded: 'Успешно',
  Failed: 'Ошибка',
  Indeterminate: 'Результат не подтверждён',
  Expired: 'Срок истёк',
  'Retry connection': 'Повторить подключение',
  'Host & containers': 'Хосты и контейнеры',
  'Could not load configured hosts. Check the API endpoint, bearer token, and CORS.':
    'Не удалось загрузить хосты. Проверьте адрес API, Bearer-токен и CORS.',
  'Could not read Docker inventory.': 'Не удалось прочитать список контейнеров Docker.',
  'Crash loop': 'Цикл перезапусков',
  'Out of memory': 'Нехватка памяти',
  'Dependency unavailable': 'Недоступная зависимость',
  'Truncated logs': 'Обрезанные логи',
  'Unconfirmed exit': 'Неизвестная причина выхода',
  'Running / zero CPU': 'Работает / CPU равен нулю',
  'DockSight gathers read-only Docker observations and returns a model explanation with typed cards. The backend decides permitted operations.':
    'DockSight собирает наблюдения Docker без изменений и возвращает объяснение модели с типизированными карточками. Разрешённые операции определяет бэкенд.',
  'Conclusions are interpretations. Cards and the evidence trail show the observed facts and their UTC timestamps.':
    'Выводы — это интерпретации. Карточки и источники показывают наблюдаемые факты и время в UTC.',
  "Changing hosts starts a separate session. Conversations are held in this tab's memory; the API has no past-dialogue listing. Backend sessions and actions disappear after a restart or expiry.":
    'При смене хоста начинается отдельная сессия. Диалоги хранятся в памяти вкладки; API не предоставляет список прошлых диалогов. Сессии и действия бэкенда исчезают после перезапуска или истечения срока.',
  'All current observations are fixture-based examples. Connect an API for real Docker evidence.':
    'Все текущие наблюдения — примеры на основе тестовых данных. Подключите API для получения данных Docker.',
  'Your bearer token is held only in this tab’s memory and is discarded when you disconnect or reload.':
    'Bearer-токен хранится только в памяти вкладки и удаляется при отключении или перезагрузке.',
  'Connect to DockSight': 'Подключение к DockSight',
  'Use your DockSight backend and its configured Docker hosts.':
    'Используйте свой бэкенд DockSight и настроенные в нём хосты Docker.',
  'API base URL': 'Базовый адрес API',
  'Bearer token': 'Bearer-токен',
  Cancel: 'Отмена',
  Connect: 'Подключить',
  Close: 'Закрыть',
  'Close dialog': 'Закрыть диалог',
  'Use HTTPS, or HTTP on localhost.': 'Используйте HTTPS или HTTP на localhost.',
  'The API base must end in /api/v1 and contain no credentials or query.':
    'Адрес API должен заканчиваться на /api/v1 и не содержать учётные данные или параметры запроса.',
  'Enter a bearer token.': 'Введите Bearer-токен.',
  'Check the API endpoint.': 'Проверьте адрес API.',
  'The backend rejected this browser origin. Set DOCKSIGHT_BROWSER_ORIGIN={origin} and restart the backend.':
    'Сервер отклонил адрес этой страницы. Задайте DOCKSIGHT_BROWSER_ORIGIN={origin} и перезапустите сервер.',
  'For local HTTP, set DOCKSIGHT_COOKIE_SECURE=false and restart the backend. Use HTTPS in production.':
    'Для локального HTTP задайте DOCKSIGHT_COOKIE_SECURE=false и перезапустите сервер. Для production используйте HTTPS.',
  'The local Vite proxy forwards /api to 127.0.0.1:8000. A remote API must allow this browser origin through CORS.':
    'Локальный прокси Vite направляет /api на 127.0.0.1:8000. Удалённый API должен разрешать источник этой страницы через CORS.',
  "Kept only in this tab's memory. Refreshing disconnects the API and returns to demo.":
    'Хранится только в памяти вкладки. Перезагрузка отключает API и возвращает в демо.',
  '{count} turns in this tab session': {
    one: '{count} запрос в сессии вкладки',
    few: '{count} запроса в сессии вкладки',
    many: '{count} запросов в сессии вкладки',
    other: '{count} запроса в сессии вкладки',
  },
  Operator: 'Оператор',
  'Diagnostic progress': 'Ход диагностики',
  'Reading container inventory': 'Чтение списка контейнеров',
  'Inspecting container state': 'Проверка состояния контейнера',
  'Reading container logs': 'Чтение логов контейнера',
  'Measuring CPU and memory': 'Замер CPU и памяти',
  'Reading allowlisted environment': 'Чтение разрешённых переменных',
  'Reading stack context': 'Чтение состава стека',
  'Read tool: {tool}': 'Инструмент чтения: {tool}',
  ' · simulated': ' · имитация',
  'Following the evidence': 'Собираем доказательства',
  'Context budget': 'Бюджет контекста',
  'Context changes': 'Изменения контекста',
  'Context usage unavailable': 'Расход контекста неизвестен',
  'Context window unknown': 'Размер окна контекста неизвестен',
  '{usage} input tokens': '{usage} входных токенов',
  '{usage} tokens': '{usage} токенов',
  'Demo · Simulated context': 'Демо · Имитация контекста',
  'Compacting context…': 'Сжимаем контекст…',
  'Context compacted': 'Контекст сжат',
  'Some history was omitted from model input': 'Часть истории не передана модели',
  'Collecting read-only Docker observations. Cards arrive with the validated answer.':
    'Собираем наблюдения Docker без изменений. Карточки появятся вместе с проверенным ответом.',
  'Model explanation': 'Объяснение модели',
  'Diagnostic conclusion': 'Вывод диагностики',
  'Cause uncertain': 'Причина не установлена',
  'The collected observations do not establish a definitive cause.':
    'Собранных наблюдений недостаточно для однозначного определения причины.',
  'Trace the evidence': 'Перейти к доказательствам',
  'View log evidence': 'Открыть логи как доказательство',
  'View log evidence: {name}': 'Открыть логи как доказательство: {name}',
  'View container evidence': 'Открыть данные контейнера',
  'View container evidence: {name}': 'Открыть данные контейнера: {name}',
  'Log evidence': 'Логи как доказательство',
  'Log evidence: {name}': 'Логи как доказательство: {name}',
  'Container evidence': 'Данные контейнера',
  'No supporting evidence returned': 'Подтверждающие наблюдения не получены',
  'Diagnostic interruption': 'Прерывание диагностики',
  'Diagnosis stopped': 'Диагностика остановлена',
  'Diagnosis could not finish': 'Не удалось завершить диагностику',
  'The configured model was not found or is unavailable to this API key. Check the model name and your access.':
    'Настроенная модель не найдена или недоступна вашему API-ключу. Проверьте название модели и доступ к ней.',
  'Model request rejected; verify model capabilities and configuration':
    'Провайдер отклонил запрос к модели. Проверьте её возможности и настройки.',
  'Collection was cancelled. Submit again when you are ready.':
    'Сбор данных отменён. Когда будете готовы, отправьте запрос снова.',
  ' · Request {id}': ' · Запрос {id}',
  'Retry diagnosis': 'Повторить диагностику',
  'Start an investigation': 'Начните расследование',
  'Ask what happened on {host}. DockSight will gather observations before explaining them.':
    'Спросите, что произошло на хосте {host}. DockSight соберёт наблюдения и затем объяснит их.',
  'a configured host': 'из настроек',
  'Which containers need attention, and why?': 'Какие контейнеры требуют внимания и почему?',
  'Check this host': 'Проверить хост',
  'View example': 'Посмотреть пример',
  'Continue the investigation': 'Продолжить расследование',
  'What else should we check?': 'Что ещё нужно проверить?',
  'Why did this container exit?': 'Почему завершился этот контейнер?',
  'Select a host': 'Выберите хост',
  ' · Read-only diagnosis': ' · Диагностика без изменений',
  'Stop diagnosis': 'Остановить диагностику',
  Investigate: 'Исследовать',
  'Ctrl / ⌘ + Enter to send': 'Ctrl / ⌘ + Enter — отправить',
  'Runtime evidence': 'Данные Docker',
  'Server observations': 'Наблюдения сервера',
  'No UI cards were returned for this answer.': 'В этом ответе нет карточек.',
  'Evidence and context': 'Доказательства и контекст',
  'Evidence trail': 'Источники наблюдений',
  '{count} references': {
    one: '{count} источник',
    few: '{count} источника',
    many: '{count} источников',
    other: '{count} источника',
  },
  'Inspect {kind} observation {count}': 'Наблюдение {count}: {kind}',
  State: 'Состояние',
  Logs: 'Логи',
  Env: 'Переменные',
  Metrics: 'Метрики',
  Stack: 'Стек',
  'Container status': 'Состояние контейнера',
  'Container logs': 'Логи контейнера',
  'Stack context': 'Состав стека',
  Environment: 'Окружение',
  'View {name} source': 'Источник: {name}',
  Source: 'Источник',
  'Exit code': 'Код выхода',
  'About exit codes': 'О кодах выхода',
  'By convention, code 0 indicates successful completion and a nonzero code indicates an unsuccessful exit. The specific meaning depends on the program.':
    'Как правило, код 0 означает успешное завершение, а ненулевой код — неуспешное. Точное значение кода зависит от программы.',
  'OOM killed': 'Убит из-за OOM',
  Yes: 'Да',
  No: 'Нет',
  Restarts: 'Перезапуски',
  CPU: 'CPU',
  Memory: 'Память',
  Unavailable: 'Недоступно',
  'No permitted actions': 'Нет разрешённых действий',
  'Review stop': 'Проверить остановку',
  'Review restart': 'Проверить перезапуск',
  '{count} lines returned': {
    one: 'Получена {count} строка',
    few: 'Получены {count} строки',
    many: 'Получено {count} строк',
    other: 'Получено {count} строки',
  },
  'Truncated · partial evidence': 'Логи обрезаны · данные неполные',
  'Within requested bounds': 'В пределах запроса',
  'Latest log window · oldest first': 'Последние логи · сначала более ранние',
  'No complete log lines fit within the limit. The log is incomplete.':
    'В лимит не поместились целые строки логов. Данные неполные.',
  'Timestamped container logs': 'Логи контейнера с временными метками',
  'No time': 'Нет времени',
  'No log entries returned. An empty log does not establish the cause.':
    'Строки логов не получены. Пустые логи не объясняют причину.',
  'Docker logs · sanitized text': 'Логи Docker · очищенный текст',
  'Earlier output was omitted': 'Более ранний вывод опущен',
  'Docker Compose': 'Docker Compose',
  'Docker Swarm': 'Docker Swarm',
  '{running} of {total} running': 'Работают {running} из {total}',
  'No stacks in this observation.': 'В этом наблюдении нет стеков.',
  'Allowlisted variables · read only': 'Разрешённые переменные · только чтение',
  'No allowlisted variables returned.': 'Разрешённые переменные не получены.',
  Observation: 'Наблюдение',
  '{name} · {source}': '{name} · {source}',
  'Evidence observation': 'Наблюдение-источник',
  'Observed fact': 'Наблюдаемый факт',
  Host: 'Хост',
  Container: 'Контейнер',
  'Host scope': 'Весь хост',
  Observed: 'Время наблюдения',
  'Docker inspect': 'Проверка Docker',
  'Docker logs': 'Логи Docker',
  'Docker stats': 'Метрики Docker',
  'Docker stack inventory': 'Список стеков Docker',
  'Allowlisted environment': 'Разрешённые переменные окружения',
  'Inspect observation data': 'Посмотреть данные наблюдения',
  'Select an evidence reference to inspect its source and observation.':
    'Выберите источник, чтобы посмотреть происхождение и данные наблюдения.',
  prepared: 'ожидает подтверждения',
  running: 'работает',
  succeeded: 'успешно',
  failed: 'ошибка',
  expired: 'срок истёк',
  indeterminate: 'результат не подтверждён',
  created: 'создан',
  paused: 'приостановлен',
  restarting: 'перезапускается',
  removing: 'удаляется',
  exited: 'завершён',
  dead: 'неработоспособен',
  completed: 'завершён',
  stopped: 'остановлен',
  'Stop container': 'Остановить контейнер',
  'Restart container': 'Перезапустить контейнер',
  stop: 'остановка',
  restart: 'перезапуск',
  'Confirm stop': 'Подтвердить остановку',
  'Confirm restart': 'Подтвердить перезапуск',
  'Retry confirmed stop': 'Повторить подтверждённую остановку',
  'Retry confirmed restart': 'Повторить подтверждённый перезапуск',
  'Demo operation · no Docker mutation': 'Демо-действие · без изменений в Docker',
  'The container will stop serving its workload.': 'Остановка прервёт работу контейнера.',
  'The container will be interrupted and started again.':
    'Работа контейнера будет прервана, затем он будет запущен снова.',
  'Exact target below': 'Точная цель указана ниже',
  'Exact container ID': 'Точный ID контейнера',
  Expires: 'Срок действия',
  'Prepared action ID': 'ID подготовленного действия',
  'Check existing action': 'Проверить это действие',
  'Checking delivery…': 'Проверяем выполнение…',
  'The Docker result is not confirmed. Inspect Docker directly. This mutation cannot be repeated automatically; the target is fenced by the backend.':
    'Результат Docker не подтверждён. Проверьте Docker напрямую. Автоматически повторять операцию нельзя; бэкенд блокирует изменения этой цели.',
  'These cards remain historical observations. Run a new diagnosis to observe the current container state.':
    'В карточках сохранены исходные наблюдения. Запустите новую диагностику, чтобы получить текущее состояние контейнера.',
  'This action has expired. Run a new diagnosis to obtain a fresh server-prepared action.':
    'Срок действия истёк. Запустите новую диагностику для получения нового подготовленного действия.',
  'Execution response unavailable. Check the existing action.':
    'Ответ о выполнении недоступен. Проверьте это действие.',
  'Execution response unavailable. The Docker result is unconfirmed. Check this existing action before retrying.':
    'Ответ о выполнении недоступен. Результат Docker не подтверждён. Проверьте это действие перед повторной отправкой.',
  'Investigate {name} ({id}). What happened, and what evidence supports it?':
    'Проверь контейнер {name} ({id}). Что произошло и какие наблюдения это подтверждают?',
  actionRunning: 'выполняется',
  'Connection failed. Retry manually.': 'Не удалось подключиться. Повторите запрос вручную.',
  'Connection ended before the diagnostic turn completed. Retry manually.':
    'Соединение прервалось до завершения диагностики. Повторите запрос вручную.',
  'The diagnostic stream has no body.': 'В потоке диагностики нет данных.',
  'Diagnostic event exceeded the supported size.': 'Событие диагностики превысило допустимый размер.',
  'The API did not return a diagnostic event stream.': 'API не вернул поток событий диагностики.',
  'Demo: connection lost before the diagnostic stream opened.':
    'Демо: соединение прервалось до открытия потока диагностики.',
  'Demo: host connection unavailable.': 'Демо: подключение к хосту недоступно.',
  'Technical details': 'Технические подробности',
  'Cannot read this action. The Docker result remains unconfirmed. After a backend restart, inspect Docker before preparing another action.':
    'Не удалось прочитать состояние действия. Результат Docker не подтверждён. После перезапуска бэкенда проверьте Docker перед подготовкой нового действия.',
} as const;

export type MessageKey = keyof typeof russian;
export const diagnosticErrors: Readonly<Partial<Record<string, MessageKey>>> = {
  model_unavailable:
    'The configured model was not found or is unavailable to this API key. Check the model name and your access.',
  model_not_supported: 'Model request rejected; verify model capabilities and configuration',
  model_context_limit: 'The model context window is full. Narrow the question or increase the configured context size.',
  model_truncated:
    'The model response reached its output limit. Ask for a shorter answer or increase the output limit.',
};

export const diagnosticOperations: Record<string, MessageKey> = {
  inspect_host: 'Inspecting host observations',
  resolve_target: 'Resolving diagnostic scope',
  inspect_group: 'Inspecting group members',
  request_group_selection: 'Requesting group selection',
  list_containers: 'Reading container inventory',
  inspect_container: 'Inspecting container state',
  get_container_logs: 'Reading container logs',
  get_container_stats: 'Measuring CPU and memory',
  get_container_env: 'Reading allowlisted environment',
  list_stacks: 'Reading stack context',
  collect_evidence: 'Collecting evidence with the model',
  review_restart_evidence: 'Reviewing evidence for restart',
  final_response: 'Generating the final response',
  repair_response: 'Repairing the model response',
  validate_diagnosis: 'Validating schema and evidence',
  unapproved_tool: 'Unapproved tool request',
};
export type Translator = (key: MessageKey, values?: MessageValues) => string;

const englishOverrides: Partial<Record<MessageKey, string | Plurals>> = {
  'Health: healthy': 'Healthy',
  'Health: unhealthy': 'Unhealthy',
  'Health: starting': 'Starting',
  'Health: not reported': 'Not reported',
  'Healthcheck passed': 'Passed',
  'Healthcheck failed': 'Failed',
  awaiting_selection: 'Awaiting resource selection',
  actionRunning: 'running',
  '{count} lines returned': { one: '{count} line returned', other: '{count} lines returned' },
  '{count} references': { one: '{count} reference', other: '{count} references' },
  '{count} turns in this tab session': {
    one: '{count} turn in this tab session',
    other: '{count} turns in this tab session',
  },
};

/** Narrow locally authored error messages without treating server prose as translation keys. */
export function isMessageKey(value: string): value is MessageKey {
  return Object.hasOwn(russian, value);
}

/** Resolve supported browser preferences without consulting or changing the operating system. */
export function resolveLocale(preference: LocalePreference, languages: readonly string[]): Locale {
  if (preference !== 'system') return preference;
  for (const language of languages) {
    const base = language.toLowerCase().split(/[-_]/)[0];
    if (base === 'en' || base === 'ru') return base;
  }
  return 'en';
}

/** Translate only typed product copy, using locale-specific plural and number formatting. */
export function translate(locale: Locale, key: MessageKey, values: MessageValues = {}): string {
  const entry: string | Plurals = locale === 'ru' ? russian[key] : (englishOverrides[key] ?? key);
  const template =
    typeof entry === 'string'
      ? entry
      : (entry[new Intl.PluralRules(locale).select(Number(values.count)) as keyof Plurals] ?? entry.other);
  return template.replace(/\{(\w+)\}/g, (placeholder: string, name: string) => {
    const value = values[name];
    return typeof value === 'number' ? new Intl.NumberFormat(locale).format(value) : (value ?? placeholder);
  });
}

/** Display a known contract state without altering the underlying server value. */
export function stateLabel(state: string, t: Translator, action = false): string {
  if (action && state === 'running') return t('actionRunning');
  return Object.hasOwn(russian, state) ? t(state as MessageKey) : state;
}

/** Name the observed resource namespace consistently in clarification, scope and history. */
export function targetKindLabel(kind: 'container' | 'compose' | 'swarm', t: Translator): string {
  return t(kind === 'container' ? 'Container' : kind === 'compose' ? 'Docker Compose' : 'Docker Swarm');
}

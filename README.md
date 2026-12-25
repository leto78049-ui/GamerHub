# GameHub — личный игровой лаунчер

Простой лаунчер для **Geometry Dash**, **Roblox** и **Minecraft** на Python + tkinter.
Без внешних зависимостей и без читов — только запуск игр, поиск установленных копий,
учёт наигранного времени и журнал событий.

## Запуск

- Дважды кликни `GameHub.bat` (окно консоли не появляется).
- Или ярлык **GameHub** на рабочем столе.
- Или из терминала: `python launcher.py`

## Возможности

- **Автопоиск игр**
  - Geometry Dash — через Steam (реестр + `libraryfolders.vdf` всех библиотек);
  - Roblox — `%LOCALAPPDATA%\Roblox\Versions\*\RobloxPlayerBeta.exe` (берётся самая свежая версия);
  - Minecraft — официальный `MinecraftLauncher.exe`, а также PrismLauncher, MultiMC, TLauncher/LegacyLauncher.
- **Ручной выбор .exe** — кнопка «Указать путь», путь сохраняется.
- **Запуск в один клик**, для ненайденных Geometry Dash/Roblox — запасной запуск через
  `steam://rungameid/322170` и `roblox://`, если соответствующий протокол зарегистрирован.
- **Учёт времени**: лаунчер следит за процессом игры, копит наигранные часы и показывает их на карточке.
- **Кнопка «Папка»** — открывает проводник с выделенным exe.
- **Журнал** всех действий внизу окна.

## Где хранятся данные

`%APPDATA%\GameHub\config.json` — пути к играм и наигранное время.

## Файлы

- `launcher.py` — приложение;
- `GameHub.bat` — запуск без консоли;
- `gamehub.ico` — иконка лаунчера (используется ярлыком).

Ярлык: `%USERPROFILE%\Desktop\GameHub.lnk` → `pythonw.exe "D:\XboxGames\gamehub\launcher.py"`.

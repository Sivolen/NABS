# Обновление NABS до 2.12.0 и откат

Инструкция для Linux с systemd, PostgreSQL и каталогом `/opt/NABS`.
Для первой установки см. [README](../README.md#quick-install-recommended).
Переход с трёх служб требует окна обслуживания. Запускайте команды по этапам.
При ошибке остановитесь и проверьте журнал перед продолжением.

## Подготовка до обновления файлов

1. Выберите время вне расписания, запретите новые ручные запуски на время работ.
   Дождитесь завершения одиночных и массовых копий, проверок, восстановления и его подтверждения.
   Остановите вручную запущенные экземпляры, в том числе режим `--inspect-only`.
2. Проверьте рабочее дерево, пользователя служб и локальные изменения systemd.
   Сохраните вывод команд и предыдущую ревизию. Согласуйте локальные правки перед обновлением.
   В примере используется учётная запись nabs. Для другой учётной записи укажите
   `NABS_SERVICE_USER` и `NABS_SERVICE_GROUP` при запуске установщика.
3. Сначала остановите процессы старой версии. Это важно для установок, где
   файлы в /etc/systemd/system ссылаются на шаблоны из каталога Git.

```bash
cd /opt/NABS
git status --short
git rev-parse HEAD
systemctl list-unit-files 'nabs*'
systemctl cat nabs.service
sudo systemctl stop nabs.target             # если установлен target
sudo systemctl stop nabs.service
sudo systemctl stop nabs-scheduler.service nabs-restore-worker.service  # если установлены
systemctl list-units --state=active,activating,deactivating 'nabs*'
```

Продолжайте, когда все компоненты остановлены. На последующих обновлениях достаточно
`sudo systemctl stop nabs.service`. Установщик проверяет состояние служб перед установкой пакетов.

## Резервная копия

Сохраните рабочую копию вместе с .git, config.py, исходным ключом шифрования,
venv, сертификатами и миграциями. Пример для локальной БД nabs и стандартных путей.
Для удалённой БД используйте параметры своего PostgreSQL. Храните копии с правами root.

```bash
sudo -i
set -e
umask 077
cd /opt/NABS
backup=/var/backups/nabs-$(date +%Y%m%d-%H%M%S)
mkdir -m 700 "$backup"
echo "$backup"
tar -C /opt -cpf "$backup/app.tar" NABS
tar -C /etc/systemd -cpf "$backup/units.tar" system
sudo -u postgres pg_dump -Fc nabs > "$backup/db.dump"
pg_restore -l "$backup/db.dump" > "$backup/db.list"
tar -tf "$backup/app.tar" | grep -Fx NABS/config.py
exit
```

Сохраните путь к копии. Проверьте возможность восстановления дампа на отдельной базе.
Снимок systemd содержит старые ссылки автозапуска. Сохраните также локальные внешние
файлы окружения и параметры нестандартных служб.

## Установка

В примере текущая ветка уже отслеживает ветку с версией 2.12.0. Проверьте версию
и наличие nabs.py до запуска. Обновляйте Git от владельца рабочей копии.

```bash
cd /opt/NABS && git pull --ff-only &&
    grep -E '^__version__ = "2[.]12[.]0"' app/__init__.py &&
    test -f nabs.py && sudo bash ./Install_v2.sh --skip-nginx
```

Флаг `--skip-nginx` подходит для уже настроенного прокси. При наличии nabs.service
установщик пропускает apt, требует существующие config.py и venv/bin/python
и проверяет Waitress в существующем окружении. Для перехода с 2.11 на 2.12 он устанавливает только
отсутствующую Waitress. Без доступа к PyPI заранее положите wheel из доверенного
источника в /opt/wheels и передайте `sudo env PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels bash ./Install_v2.sh --skip-nginx`.
При ошибке импорта проверьте права пользователя nabs на каталог приложения и venv.
Установщик применяет миграции и проверяет схему. Он сохраняет config.py.
Можно добавить `WEB_THREADS = 8`. Старый параметр GUNICORN_WORKERS больше не используется.

Установщик печатает путь к копии в `/etc/systemd/system/nabs-backup-*`.
Он заменяет nabs.service, отключает старые службы и target, убирает привязки
50-nabs-target.conf. Сверьте собственные настройки, особенно User, Group,
Environment и ExecStart. Проверьте оставшиеся переопределения через systemctl cat.
Переносите нужные параметры через `sudo systemctl edit nabs.service`.
Внешние задания cron и Supervisor со старым запуском отключите до миграции.

## Проверка

```bash
systemctl is-enabled nabs.service
systemctl status nabs.service --no-pager
sudo journalctl -u nabs.service -b -n 80 --no-pager
curl -fsS -o /dev/null http://127.0.0.1:8000/login
sudo -u nabs ./venv/bin/python scripts/check_db_connections.py
```

Ожидаются enabled, active (running) и сообщения ready для web, scheduler и restore.
После запуска главный процесс повторно запускает завершившийся компонент через 10 секунд.
При ошибках проверьте журнал и индикаторы Scheduler и Restore в интерфейсе.
Сверьте время следующего запуска, выполните одиночную проверку тестового устройства и
проверьте запись результата. Служба слушает 127.0.0.1:8000, nginx принимает внешний трафик.

## Откат

При ошибке загрузки, включения, запуска или проверки активности службы установщик
пытается вернуть сохранённые unit-файлы и оставляет службу остановленной.
Код, окружение Python, БД и автозапуск восстанавливаются отдельно.
При сбое nginx проверьте состояние уже запущенной службы.
Перед откатом дождитесь завершения работ на устройствах. Через 300 секунд после
запроса остановки systemd может принудительно завершить процессы. При статусе
unknown проверьте фактическую конфигурацию устройства до повторного запуска.

1. Остановите новую службу, если она загружена, и отключите её автозапуск.
2. Верните код и venv по исходному пути. Сохраните неудачную установку и журналы.
   В примере подставьте записанный путь к резервной копии.

```bash
sudo -i
set -e
backup=/var/backups/nabs-YYYYMMDD-HHMMSS
cd /opt
test -r "$backup/app.tar"
test -r "$backup/units.tar"
if systemctl cat nabs.service >/dev/null 2>&1; then
    systemctl stop nabs.service
    systemctl disable nabs.service
fi
mv NABS "NABS.failed-$(date +%Y%m%d%H%M%S)"
tar -xpf "$backup/app.tar" -C /opt
mkdir -p "$backup/old-units"
tar -xpf "$backup/units.tar" -C "$backup/old-units"
cp -a "$backup/old-units/system/"nabs* /etc/systemd/system/
systemctl daemon-reload
exit
```

3. Если схема изменилась и предыдущая версия с ней несовместима, восстановите
   дамп в отдельную пустую базу с владельцем nabs и укажите её в прежнем config.py.
   Сверьте изменения данных со времени копирования. Сохраните исходный ключ шифрования.
4. Восстановите исходный автозапуск по сохранённому списку. Для установки с target
   выполните `sudo systemctl enable --now nabs.target`. Для отдельных служб включите
   только ранее включённые службы. Проверьте интерфейс, расписание и очередь восстановления.

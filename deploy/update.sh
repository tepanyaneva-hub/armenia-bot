#!/bin/bash
# Проверяет GitHub и обновляет бота, если там появилась новая версия.
# Всё тело скрипта в функции: так обновление самого этого файла не ломает запуск.
main() {
  cd /root/armenia-bot || exit 1

  git fetch --quiet origin main || exit 0   # нет связи с GitHub: попробуем в следующий раз

  LOCAL=$(git rev-parse HEAD)
  REMOTE=$(git rev-parse origin/main)
  [ "$LOCAL" = "$REMOTE" ] && exit 0        # обновлений нет

  echo "Новая версия: $LOCAL -> $REMOTE"
  CHANGED=$(git diff --name-only "$LOCAL" "$REMOTE")

  # Случайные правки файлов на сервере не должны блокировать обновление.
  # Файлы .env и data/ в Git не входят, поэтому reset их не затрагивает.
  git reset --hard origin/main || { echo "Не удалось обновить файлы"; exit 1; }

  # Библиотеки ставим только если изменился список requirements.txt
  if echo "$CHANGED" | grep -q '^requirements.txt$'; then
    echo "Обновляю библиотеки"
    .venv/bin/python -m pip install -r requirements.txt --quiet
  fi

  systemctl restart armenia-bot
  sleep 8
  if systemctl is-active --quiet armenia-bot; then
    echo "Бот перезапущен и работает"
  else
    echo "ВНИМАНИЕ: после обновления бот не запустился"
  fi
}

main
exit

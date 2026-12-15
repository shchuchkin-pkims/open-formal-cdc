# Воспроизводимые эксперименты для статьи

Сборщик реализует задание `docs/paper/EXPERIMENTS.md`: автоматические и полные конфигурации A/H, парный CRT S/F, направленные повторы, независимый аудит вердиктов, масштабирование и отчёт. Рукопись `docs/paper/manuscript.md` не изменяется.

## 1. Изоляция и окружение

- Работы выполняются в отдельной копии исходников без старых build и кэшей. HEAD, diff и SHA-256 новых файлов сохраняются отдельно.
- Результаты пишутся в `build/paper/<run_id>/`, компактные таблицы – в `benchmarks/paper/results/<run_id>/`. Существующие `benchmarks/results` не перезаписываются.
- Требуются Python 3.12+, Yosys с slang и SymbiYosys. На расчётном ПК перед запуском:

```bash
export PATH="$HOME/Tools/oss-cad-suite/bin:$PATH"
python3 -m venv .venv
.venv/bin/python -m pip install -e . pytest
.venv/bin/python -m pytest tests/unit -q
```

- Все формальные задания используют `--executor local`. SSH применяется только для копирования изолированной копии и запуска команды на расчётном ПК, а не для каждого задания.
- Коммерческие инструменты не запускаются. Сравнение с Jasper использует только явно обозначенные архивные нормализованные JSON с SHA-256.

## 2. Запуск всех стадий

Из корня изолированной копии:

```bash
.venv/bin/python benchmarks/paper/run.py --run-dir build/paper/<run_id>
```

Порядок: `automation`, `crt`, `directed`, `scaling`, `handshake`, `crux`, `audit`, `recompute`, `report`. Для возобновления:

```bash
.venv/bin/python benchmarks/paper/run.py --run-dir build/paper/<run_id> --stage audit
.venv/bin/python benchmarks/paper/run.py --run-dir build/paper/<run_id> --stage recompute
.venv/bin/python benchmarks/paper/run.py --run-dir build/paper/<run_id> --stage report
```

Команды, коды завершения и время записываются в `commands.jsonl`. При восстановлении истории прежнего запуска длительность может быть `null`; это не нулевое время.

## 3. Отдельные команды

```bash
# A/H на всех 19 вариантах
.venv/bin/python benchmarks/paper/automation.py --executor local \
  --run-dir build/paper/<run_id>/automation

# CRT S, затем F на тех же нетлистах и парный пересчёт
.venv/bin/python tests/external/crt.py --executor local -j 4 \
  --export-dir build/paper/<run_id>/crt/S
.venv/bin/python tests/external/crt.py --executor local --no-build --formal -j 4 \
  --export-dir build/paper/<run_id>/crt/F
.venv/bin/python benchmarks/paper/crt_pair.py \
  --S build/paper/<run_id>/crt/S --F build/paper/<run_id>/crt/F \
  --out build/paper/<run_id>/crt/paired

# Направленные повторы и масштабирование
.venv/bin/python benchmarks/paper/directed.py --run-dir build/paper/<run_id>/directed --repeat 3
.venv/bin/python benchmarks/paper/scaling.py --run-dir build/paper/<run_id>/scaling_v2 \
  --repeat 3 --parallel 4

# Спорный handshake и crux/OpenTitan
.venv/bin/python benchmarks/paper/handshake.py \
  --config build/paper/<run_id>/crt/F/fx_cdc012_good_handshake/config.json \
  --run-dir build/paper/<run_id>/handshake --executor local
.venv/bin/python tests/external/crux.py --executor local --out build/paper/<run_id>/crux
```

## 4. Метрики и первичные данные

- `provenance.json` содержит предложения до объединения с YAML, выбранные проверки, происхождение `automatic`, `automatic_option`, `explicit_yaml`, коллизии, вытесненные предложения, связи с переходами и исполнения по моделям. Обычный запуск без `options.provenance` не создаёт этот файл и не меняет статусы.
- A удаляет явные `checks`/`crossings`, H сохраняет их. Ожидаемые ответы удалены из входных YAML и хранятся отдельно. Остальная среда одинакова.
- Знаменатель автоматизации – уникальные структурные переходы данных в A, включая `no_scheme`. Проверки для таблицы 3 считаются в H по `(variant, name)` до размножения моделей. Twin, baseline и служебные задачи идут отдельно.
- CRT сравнивает мультимножества правил и отдельно пары `(rule, line)`. `a` – оба точных, `b` – только F, `c` – только S, `d` – оба неточных. Ошибка сборки не является пустым эталоном.
- Повторный frontend в F записывается отдельно. Сырой SHA нетлиста может отличаться из-за путей `src`; семантический SHA вычисляется после удаления `src` и дополняется сравнением имён переходов.
- `audit.py` не вызывает `crossing_verdict`. Он независимо вычисляет зависимости и проверяет исходные `job_<model>_prove/cover/status`. Positive без проверок, с циклом, неизвестным именем или неполным proof/cover отмечается, но не переписывается.
- `scaling_worker.py` измеряет стадии по монотонным часам. `common.py` вычисляет максимум суммарного мгновенного VmRSS процессов группы. Это не сумма индивидуальных пиков; общие страницы учитываются в RSS каждого процесса.
- `recompute.py` без решателей повторно вычисляет сводки и создаёт `cases.jsonl` и `crossings.jsonl`.

## 5. Итоговые файлы

- `report.md` – готовые числа для аннотации, таблиц 2/3, раздела 6 и ограничения.
- `manifest.json` – протокол, команды, окружение, SHA-256 таблиц и архива, отсутствующие данные.
- `evidence.tar.gz` – первичные результаты, конфигурации, provenance, логи и доступные VCD.
- `automation.csv`, `paired.csv`, `per_rule.csv`, `changed_cases.csv`, `audit.csv`, `time_models.csv`, `scaling.csv`, `directed.csv` – компактные таблицы.
- `cases.jsonl`, `crossings.jsonl`, `recompute.json`, `recomputed.json` – первичные записи и независимые проверки.

Финальный компактный набор копируется в `benchmarks/paper/results/<run_id>/`.

## 6. Тесты

```bash
.venv/bin/python -m pytest tests/unit -q
OFCDC_EXECUTOR=local .venv/bin/python -m pytest tests/flow -q
```

Фикстурные тесты проверяют дедупликацию и коллизии, приоритет ручного пути, пустой эталон, сдвиг строки, отсутствие нетлиста, ветви b/c, нулевые знаменатели, advisory CEX, структурный приоритет, model mismatch, транзитивное environment, цикл, повторную нестабильность и групповую память. Фикстуры не входят в численные результаты статьи.

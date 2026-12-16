# Приёмный и передающий FIFO AXI SPI

`ofcdc.yaml` сохраняет исходные настройки для сопоставления с прежними сериями. `indexed.yaml` включает разделение задач доказательства и покрытия для восьми автоматически извлечённых слов. В каждом задании доказательство допускает любые значения двух сигналов записи. Для поиска примера на исходной схеме используется транзакция SPI. См. [методику и границы применимости](../../../docs/validation-axi-spi.md).

## Запуск на вычислительной машине

Нужны Python проекта, Yosys со slang, SBY, rIC3, Boolector, Icarus и Verilator. Используются [фиксированные ревизии IP](../README.md). При отсутствии кэша его можно заполнить командой `python benchmarks/real_ip/fetch.py`. Команды ниже выполняются из корня проекта в Bash. Каталог результатов должен быть новым.

```bash
export PATH="$HOME/Tools/oss-cad-suite/bin:$PWD/.venv/bin:$PATH"
export PYTHONPATH="$PWD/src"
export OFCDC_EXECUTOR=local
python benchmarks/real_ip/fetch.py --check
ip=benchmarks/real_ip/axi_spi
out=$(mktemp -d -p "$PWD" axi-spi.XXXXXXXX)
args=()
for lo in 0 32 64 96 128 160 192 224; do
  args+=(--check "en_u_dcfifo_rx_u_din_buffer_data_$((lo+31))_${lo}__u_axiplug_curr_data_rx")
done
python -m open_formal_cdc.cli run "$ip/indexed.yaml" -o "$out/rx" -j 2 "${args[@]}"
python -m open_formal_cdc.binding_guard "$out/rx" --transition >"$out/bindings.json"
python "$ip/mutation.py" "$out/loss"
python "$ip/verify.py" "$out/rx" --mutant "$out/loss" >"$out/verified.json"
bash "$ip/simulate.sh" "$out/rx" "$out/loss"
```

Ожидаются восемь доказательств и 16 достигнутых покрытий. `mutation.py` создаёт копию одного исходного файла и меняет удержание буфера на очистку при простое. Для первого переданного слова №3 ожидаются `unknown` при произвольном потоке и `cex` при восстановленных связях. `verify.py` проверяет отдельные трассы обоих прогонов. Совпадение произвольных входных значений этих трасс не требуется.

`simulate.sh` собирает самостоятельный стенд для исходной и изменённой схем. Icarus использует `-gsupported-assertions` из-за отложенных проверок в библиотеке IP. Verilator для RTL использует `--public-flat-rw`. Для нетлиста этот флаг не нужен. Скрипт сверяет выдачу восьми слов между симуляторами, а стенд сравнивает каждое слово с входным образцом. Для диагностики расхождения на исходном RTL можно собрать тот же стенд без указанного флага. В проверенной сборке Verilator 5.055 такой запуск завершился без транзакций.

## Повтор для одного слова на ABC PDR

```bash
python - "$out" <<'PY'
from pathlib import Path
import sys
from open_formal_cdc.config import load_config
from open_formal_cdc.executor import LocalExecutor
from open_formal_cdc.flow import run

cfg = load_config(Path("benchmarks/real_ip/axi_spi/indexed.yaml"))
cfg.options.prove_engine = "abc pdr"
name = "en_u_dcfifo_rx_u_din_buffer_data_31_0__u_axiplug_curr_data_rx"
result = run(cfg, Path(sys.argv[1]) / "abc", LocalExecutor(), 1, [name])
print(result.outcomes[0].status)
PY
```

Время поиска зависит от загрузки и версии решателя. Превышение лимита даёт `unknown`. Для анализа результата сохраняются оба журнала SBY и свидетельства покрытий.

## Передача из AXI в SPI

В [отчёте TX](../../../docs/validation-axi-spi-tx.md) разобраны границы задержки ответа AXI, при которых одно слово передаётся повторно. Для воспроизведения нужны те же программы, кэш и переменные окружения, что и для RX. Используется отдельный каталог. Для первой команды выбраны только восемь слов TX и проверка доступности данных. Вторая проверяет два указателя записи на стороне источника.

```bash
export PATH="$HOME/Tools/oss-cad-suite/bin:$PWD/.venv/bin:$PATH"
export PYTHONPATH="$PWD/src"
export OFCDC_EXECUTOR=local
python benchmarks/real_ip/fetch.py --check
ip=benchmarks/real_ip/axi_spi
out=$(mktemp -d -p "$PWD" axi-spi-tx.XXXXXXXX)
args=(--check tx_pop)
for lo in 0 32 64 96 128 160 192 224; do
  args+=(--check "en_u_dcfifo_tx_u_din_buffer_data_$((lo+31))_${lo}__u_slave_sm_tx_data")
done
python -m open_formal_cdc.cli run "$ip/tx.yaml" -o "$out/tx" -j 5 "${args[@]}"
python -m open_formal_cdc.cli run "$ip/tx.yaml" -o "$out/rings" -j 2 \
  --check ring_u_dcfifo_rx_u_din_write_tr_state --check ring_u_dcfifo_tx_u_din_write_tr_state
python -m open_formal_cdc.binding_guard "$out/tx" --transition --selected-only >"$out/bindings.json"
python "$ip/verify_tx.py" "$out/tx" --rings "$out/rings" >"$out/verified.json"
python "$ip/mutation.py" "$out/loss"
python "$ip/sweep_tx.py" "$out/tx" --mutant "$out/loss/concrete"
```

В каталоге `tx` ожидаются девять контрпримеров в направленном поиске, в каталоге `rings` два доказательства. `verify_tx.py` проверяет привязки и примеры в VCD, заново генерирует обёртки и сценарии SBY из сохранённого нетлиста и сверяет их байты. Свободный поиск может завершиться по лимиту времени. Для отрицательного контроля можно повторно использовать каталог `loss/concrete` из опыта RX, пропустив создание мутации.

Сводка по исходной схеме сохраняется в `$out/tx/tx_sim/sweep.csv`, по изменённой в `$out/tx/tx_loss/sweep.csv`. Для каждого случая рядом находятся четыре журнала моделирования. В имени журнала после названия модели идут полупериод SPI в нс, длина чтения, индекс задержанного ответа с нуля и число дополнительных тактов AXI. Скрипт проверяет значения слов на выводе SPI, время ответа и наличие данных при каждом запуске передачи. При расхождении между симуляторами или с расчётом для исходной схемы скрипт завершается с ошибкой.

## Сопоставление с сохранённым результатом Jasper CDC

```bash
python "$ip/compare_saved.py" benchmarks/large/results/axi_spi__base/jasper.json \
  "$out/tx" "$out/rings" >"$out/compared.json"
```

Для включения результата из раздела RX добавляют `--rx ПУТЬ_К_КАТАЛОГУ_RX`. Команда читает готовый JSON без запуска Jasper. Сверяются список исходников, контрольные суммы файлов Open Formal CDC и общая SHA-256 исходников в порядке компиляции Jasper. При несовпадении исходников сравнение прерывается. Группы соответствуют связанным трактам. Эквивалентность свойств и условий среды не предполагается.

## Проверка FIFO и назначения адреса записи

Команды запускаются в Bash из корня проекта при наличии того же кэша IP. [Отчёт](../../../docs/validation-axi-spi-receiver.md) содержит ограничения моделей, адреса и границы задержки. Конфигурация `fifo.yaml` задаёт два свойства и два контрольных запуска без инъекции. В `address.yaml` четыре проверки назначены вручную. Параметры `--check` исключают дополнительные автоматические задания из других серий.

```bash
export PATH="$HOME/Tools/oss-cad-suite/bin:$PWD/.venv/bin:$PATH"
export PYTHONPATH="$PWD/src"
export OFCDC_EXECUTOR=local
python benchmarks/real_ip/fetch.py --check
ip=benchmarks/real_ip/axi_spi
mkdir -p "$PWD/build"
out=$(mktemp -d -p "$PWD/build" spi-receiver.XXXXXXXX)
python -m open_formal_cdc.cli run "$ip/fifo.yaml" -o "$out/fifo" -j 2
python "$ip/fifo_mutation.py" "$out/loss"
python -m open_formal_cdc.cli run "$ip/address.yaml" -o "$out/address" -j 4 \
  --check aw_hold --check addr_init --check wrap_write --check wrap_read
python "$ip/sweep_address.py" "$out/address"
python "$ip/verify_receiver.py" "$out/address" "$out/fifo" "$out/loss" \
  --jasper benchmarks/large/results/axi_spi__base/jasper.json >"$out/verified.json"
```

Стенд сохраняет `sweep.csv` и `wrap.csv` в `$out/address/address_sim`. Для 108 опытов с двумя записями и 96 с настройкой длины проверяются две пары адресов и данных, байтовые маски, число завершённых передач и момент изменения адреса. Для каждого набора параметров ожидается совпадение четырёх моделей. `fifo_mutation.py` меняет только копию буфера. Для неё ожидаются два нарушения `p_data`.

Проверка `verify_receiver.py` сверяет исходники и задания, контролирует именованные покрытия, декодирует VCD и проверяет 816 журналов моделирования. Параметр `--jasper` включает проверку совпадения RTL полносистемного прогона с сохранёнными результатами Jasper. Он не вызывает коммерческую САПР. Номера шагов и конкретные значения в трассах могут зависеть от версии решателя.

## Условная повторная загрузка адреса

[Отчёт и ограничения](../../../docs/validation-axi-spi-reload.md). В `reload.yaml` нет ручных проверок. Выбраны пять автоматически полученных свойств, относящихся к трём входным путям `curr_addr`. В `repeat.yaml` отдельно задано требование для двух принятых адресов при длине 1. Для проверки подготовленного кэша, запуска и разбора из корня проекта нужны те же программы, что в предыдущих сериях.

```bash
export PATH="$HOME/Tools/oss-cad-suite/bin:$PWD/.venv/bin:$PATH"
export PYTHONPATH="$PWD/src"
export OFCDC_EXECUTOR=local
python benchmarks/real_ip/fetch.py --check
ip=benchmarks/real_ip/axi_spi
mkdir -p "$PWD/build"
out=$(mktemp -d -p "$PWD/build" spi-reload.XXXXXXXX)
python -m open_formal_cdc.cli run examples/conditional_reload/ofcdc.yaml -j 3 -o "$out/demo"
python -m open_formal_cdc.binding_guard "$out/demo" --transition --selected-only
python -m open_formal_cdc.cli run "$ip/reload.yaml" -j 4 -o "$out/reload" \
  --check en_u_axiplug_curr_addr__load \
  --check en_u_axiplug_curr_addr__reload_u_axiplug_incr_addr_w \
  --check en_u_axiplug_curr_addr__reload_u_axiplug_incr_addr_r \
  --check en_u_axiplug_curr_addr__limit_u_axiplug_incr_addr_w \
  --check en_u_axiplug_curr_addr__limit_u_axiplug_incr_addr_r
python -m open_formal_cdc.binding_guard "$out/reload" --transition --selected-only
python -m open_formal_cdc.cli run "$ip/repeat.yaml" -o "$out/repeat" --check aw_repeat
python "$ip/sweep_reload.py" "$out/reload"
python "$ip/verify_reload.py" "$out/reload" "$out/repeat" \
  --jasper benchmarks/large/results/axi_spi__base/jasper.json >"$out/verified.json"
```

Скрипт `sweep_reload.py` запускает Icarus и Verilator на RTL и нетлисте. Он сохраняет 432 журнала и таблицу `$out/reload/reload_sim/reload.csv`. Параметр `--replay` повторяет сверку готовых журналов без моделирования. Скрипт `verify_reload.py` дополнительно проверяет входные файлы, заново строит задания по сохранённому нетлисту, сопоставляет условия с тремя ручными проверками из `address.yaml` и разбирает VCD. При отсутствии экспорта Jasper опустите параметр `--jasper`. Коммерческая САПР для воспроизведения не требуется.

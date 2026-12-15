#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Build the paper-ready report, independent metric checks, and evidence archive."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import tarfile
from collections import defaultdict
from pathlib import Path

from common import file_manifest, sha256, write_json
from crt_pair import paired_counts

ROOT = Path(__file__).resolve().parents[2]


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def automation_totals(records: list[dict]) -> dict:
    grouped = defaultdict(lambda: defaultdict(float))
    for record in records:
        if record["status"] != "completed":
            continue
        counts = record["counts"]
        found = sum(f["detected"] is True for f in record["faults"])
        for group in (record["example"], "all"):
            if record["mode"] == "A":
                for key in ("structural_crossings", "crossings_with_auto"):
                    grouped[group][key] += counts[key]
            else:
                for key in ("auto_checks", "explicit_checks", "auto_executed", "explicit_executed",
                            "standalone_auto", "standalone_explicit"):
                    grouped[group][key] += counts[key]
            grouped[group][f"found_{record['mode']}"] += found
            grouped[group][f"known_{record['mode']}"] += len(record["faults"])
            grouped[group][f"seconds_{record['mode']}"] += record["seconds"]
    return grouped


def _fmt(value, digits=2):
    if value is None:
        return "NA"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _bool_text(value):
    return "True" if value else "False"


def build_report(run_dir: Path) -> tuple[str, dict]:
    records = load_json(run_dir / "automation" / "automation_records.json")
    totals = automation_totals(records)
    paired = load_json(run_dir / "crt" / "paired" / "paired_summary.json")
    directed = load_json(run_dir / "directed" / "directed_summary.json")
    directed_cases = list(csv.DictReader((run_dir / "directed" / "directed.csv").open(encoding="utf-8")))
    scaling = list(csv.DictReader((run_dir / "scaling_v2" / "scaling_medians.csv").open(encoding="utf-8")))
    audit = load_json(run_dir / "audit" / "audit_summary.json")
    crux = load_json(run_dir / "crux" / "results.json")
    jasper_rows = list(csv.DictReader((run_dir / "automation" / "jasper.csv").open(encoding="utf-8")))

    changes = list(csv.DictReader((run_dir / "crt/paired/changed_cases.csv").open(encoding="utf-8")))
    changed = {kind: ", ".join(sorted({r["case_id"] for r in changes if r["transition"] == kind}))
               or "нет" for kind in ("b", "c")}
    lines = ["# Экспериментальные результаты для статьи", "",
             f"Серия `{run_dir.name}`. Jasper приведён по архивным JSON. Коммерческих запусков не было.", "",
             "## 1. Сводка", ""]
    lines.append(f"- Назначение автоматических проверок по всем направленным примерам: "
                 f"**{int(totals['all']['crossings_with_auto'])}/{int(totals['all']['structural_crossings'])}** "
                 f"переходов ({100 * totals['all']['crossings_with_auto'] / totals['all']['structural_crossings']:.2f} %).")
    lines.append(f"- CRT: **{paired['all']['S_exact']}/{paired['all']['N']} → {paired['all']['F_exact']}/{paired['all']['N']}** точных случаев; "
                 f"улучшения b={paired['all']['b']}, ухудшения c={paired['all']['c']}, "
                 f"изменение **{paired['all']['delta_pp']:+.4f} п.п.**")
    lines.append(f"- Направленные испытания: **{directed['faults_detected']}/{directed['faults_known']}** "
                 f"первопричин; согласие моделей на общей выборке: "
                 f"**{directed['agree']}/{directed['common_checks']}**.")
    lines.append(f"- Независимый аудит: **{audit['unjustified_positive']}** записей positive не удовлетворяют "
                 f"строгому критерию из {audit['positive']}; несоответствий вердиктов {audit['verdict_mismatches']}, "
                 f"пропусков исходных proof/cover {audit['missing_raw_evidence']}.")
    lines += ["", "## 2. Таблица 2. Парное сравнение S/F", "",
              "| Структурный режим S | F совпал | F разошёлся |", "|:---|:---:|:---:|",
              f"| Совпал с эталоном | {paired['all']['a']} | {paired['all']['c']} |",
              f"| Разошёлся с эталоном | {paired['all']['b']} | {paired['all']['d']} |", "",
              f"N={paired['all']['N']}; S={paired['all']['S_exact']}; F={paired['all']['F_exact']}; "
              f"Δ={paired['all']['delta_pp']:+.4f} п.п.",
              f"Внутри {paired['selected']['N']} случаев с формальными заданиями: a={paired['selected']['a']}, b={paired['selected']['b']}, "
              f"c={paired['selected']['c']}, d={paired['selected']['d']}.",
              f"При непустом эталоне S совпал в {paired['nonempty_oracle']['S_exact']} случаях "
              f"из {paired['nonempty_oracle']['N']}, F в {paired['nonempty_oracle']['F_exact']}. "
              f"При пустом эталоне S совпал в {paired['empty_oracle']['S_exact']} случаях "
              f"из {paired['empty_oracle']['cases']}, F в {paired['empty_oracle']['F_exact']}.",
              f"Ухудшения – {changed['c']}. Улучшения – {changed['b']}.", "",
              "### TP/FP/FN", "",
              "| Режим | TP | FP | FN | Precision | Recall |", "|---|---:|---:|---:|---:|---:|"]
    per_rule = list(csv.DictReader((run_dir / "crt" / "paired" / "per_rule.csv").open(encoding="utf-8")))
    for mode in ("S", "F"):
        selected = [r for r in per_rule if r["mode"] == mode]
        tp = sum(int(r["tp"]) for r in selected)
        fp = sum(int(r["fp"]) for r in selected)
        fn = sum(int(r["fn"]) for r in selected)
        lines.append(f"| {mode} | {tp} | {fp} | {fn} | {tp / (tp + fp):.4f} | {tp / (tp + fn):.4f} |")
    lines += ["", "## 3. Таблица 3. Автоматизация и обнаружение", "",
              "| Режим | Варианты завершены / всего | Переходы с автопроверкой / все | Авто / явные проверки | Найдено причин |",
              "|---|---:|---:|---:|---:|"]
    for mode in ("A", "H"):
        subset = [r for r in records if r["mode"] == mode]
        done = [r for r in subset if r["status"] == "completed"]
        counts = {key: sum(r["counts"][key] for r in done)
                  for key in ("crossings_with_auto", "structural_crossings", "auto_checks", "explicit_checks")}
        t = totals["all"]
        lines.append(f"| {mode} | {len(done)}/{len(subset)} | "
                     f"{counts['crossings_with_auto']}/{counts['structural_crossings']} | "
                     f"{counts['auto_checks']}/{counts['explicit_checks']} | "
                     f"{int(t['found_' + mode])}/{int(t['known_' + mode])} |")
    lines += ["", "A использует автоматические проверки. H допускает явные мониторы. "
              "Наборы переходов могут различаться из-за синтетических путей FIFO. "
              "Общий монитор нескольких переходов учтён один раз.", "",
              *(f"FIFO-OVERFLOW, свидетельства: A = {row.get('A_evidence') or 'нет'}, "
                f"H = {row.get('H_evidence') or 'нет'}."
                for row in jasper_rows if row.get("fault") == "FIFO-OVERFLOW"), "",
              "### A, H и архивный Jasper по первопричинам", "",
              f"A: {sum(r['A_detected'] == 'True' for r in jasper_rows)}/{len(jasper_rows)}; "
              f"H: {sum(r['H_detected'] == 'True' for r in jasper_rows)}/{len(jasper_rows)}; "
              f"Jasper: {sum(r['jasper_detected'] == 'True' for r in jasper_rows)}/{len(jasper_rows)}.",
              "Сопоставление по именам не доказывает одинаковую семантику. Ручной FIFO-интерфейс и коммерческие "
              "автоматические свойства не эквивалентны. Подробности и хеши архивных файлов – `automation/jasper.csv`.",
              ""]
    pairs = run_dir / "assignment_pairs.csv"
    if pairs.is_file():
        with pairs.open(encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            before, after = reader.fieldnames[-2:]
            rows = list(reader)
        common = [r for r in rows if "absent" not in (r[before], r[after])]
        lines += [f"Сопоставление A по паре (вариант, имя перехода) с `{before}` "
                  f"даёт {len(common)} общих переходов. Автоматические проверки назначены "
                  f"для {sum(r[before] == 'True' for r in common)} из них до изменения и "
                  f"для {sum(r[after] == 'True' for r in common)} после. "
                  f"Изменили статус назначения {sum(r[before] != r[after] for r in common)}, "
                  f"добавлено {sum(r[before] == 'absent' for r in rows)}, "
                  f"удалено {sum(r[after] == 'absent' for r in rows)}. "
                  "См. `assignment_pairs.csv`. Сопоставление по имени не устанавливает эквивалентность свойств."]
    lines += [
              "", "## 4. Направленные повторы и модели времени", "",
              f"Повторов на вариант – {directed['repeat']}, вариантов – {directed['cases']}, "
              f"сумма медиан **{directed['total_median_seconds']:.2f} с**. "
              f"Расхождений ticks/clk2fflogic – {directed['disagree']}, "
              f"исключено необщих проверок – {directed['non_common_checks_excluded']}. "
              "Согласие на выборке не доказывает эквивалентность.",
              "", "| Пример | Медианное время, с | Найдено |", "|---|---:|---:|"]
    for row in directed_cases:
        lines.append(f"| {row['case']} | {float(row['seconds_median']):.2f} | {row['faults_found']}/{row['faults_known']} |")
    lines += ["", "## 5. Масштабирование cdc_array", "",
              "Три независимых повтора на размер, `parallel=4`. Память – максимум суммарного мгновенного RSS "
              "группы процессов, не сумма индивидуальных пиков. Время формальной стадии включает генерацию заданий, "
              "SBY и отчёт.", "",
              "| Размер | Переходы | Проверки | Unresolved | Frontend, с | Структура, с | Формальная, с | Полное, с | Пик RSS, МиБ |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for row in scaling:
        denominator = int(row["unresolved_denominator"])
        unresolved = int(row["unresolved"])
        lines.append(f"| {row['case']} | {row['crossings']} | {row['unique_checks']} | "
                     f"{unresolved}/{denominator} ({100 * unresolved / denominator:.1f} %) | "
                     f"{float(row['seconds_frontend']):.2f} | {float(row['seconds_structural']):.2f} | "
                     f"{float(row['seconds_formal_and_report']):.2f} | {float(row['seconds_total']):.2f} | "
                     f"{float(row['process_peak_rss_kib']) / 1024:.1f} |")
    lines += ["", "Асимптотическая зависимость по трём точкам не утверждается. Сырые времена и память каждого "
              "повтора находятся в `scaling_v2/scaling.csv` и `scaling_records.json`.",
              "", "## 6. Достоверность положительных вердиктов", "",
              f"Проверено {audit['rows']} записей, positive={audit['positive']}. "
              f"Необоснованных по строгому критерию: {audit['unjustified_positive']}; "
              f"несоответствий вердиктов: {audit['verdict_mismatches']}; циклов: {audit['cycles']}; "
              f"неизвестных имён: {audit['unknown_names']}; отсутствующих proof/cover: {audit['missing_raw_evidence']}.",
              "Для разбора отдельных свидетельств см. `audit/audit.csv`.",
              "", "## 7. Публичный crux/OpenTitan-контроль", ""]
    expected = sum(sum(r["expected"].values()) for r in crux["cases"])
    known = sum(len(r["expected"]) for r in crux["cases"])
    lines += [f"Найдено {expected}/{known} размеченных первопричин. "
              "Дополнительные пути и протокольные CEX не засчитаны как подтверждённые ошибки. Подробности – `crux/summary.md`.",
              "", "## 8. Отдельный handshake-эксперимент", ""]
    handshake_path = run_dir / "handshake" / "handshake_records.json"
    if handshake_path.is_file():
        handshake = load_json(handshake_path)
        for record in handshake:
            statuses = ", ".join(f"{o['check']}={o['status']}" for o in record["outcomes"])
            lines.append(f"- `{record['mode']}`: {statuses}.")
        lines += ["", "В режиме hold ограничивается удержание src_req в ожидании смены ack_sync. "
                  "Результаты с допущениями следует рассматривать отдельно от свободной среды. "
                  "См. `handshake/handshake_records.json` и `handshake/trace_excerpts.json`.", ""]
    else:
        lines.append("Не выполнен.")
    lines += ["", "## 9. Ограничения и неподтверждённые утверждения", "",
              "- Совпадение ticks и clk2fflogic на тестах не доказывает эквивалентность моделей.",
              "- M4 CEX обозначает function-hazard кандидата, не физическую иголку или MTBF.",
              "- Результат CRT относится к восьми выбранным правилам и исходной политике сбросов/адаптера.",
              "- Направленный набор использовался при разработке; независимой экспертной разметки новых IP нет.",
              "- Jasper не запускался повторно; сравнение ограничено архивной конфигурацией и сопоставимыми по имени свидетельствами.",
              "- Положительный вердикт без проверок не считается достаточным доказательством по критерию статьи.",
              "- Три размера cdc_array не дают основания для асимптотической оценки.",
              "", "## 10. Воспроизведение", "",
              "Протокол: `protocol.json`. Команды: `manifest.json`. Парные записи: `crt/paired/cases_merged.jsonl`. "
              "Происхождение проверок: `provenance.json` в каждом запуске. Иллюстрации: `automation/illustrations.md`. "
              "Архив первичных свидетельств: `evidence.tar.gz`."]
    protocol = run_dir / "protocol.json"
    if protocol.is_file() and (note := load_json(protocol).get("run_note")):
        lines.extend(["", note])
    return "\n".join(lines) + "\n", {"automation": totals, "paired": paired, "directed": directed,
                                     "scaling": scaling, "audit": audit, "crux_expected": expected}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--results", type=Path)
    args = ap.parse_args()
    run_dir = args.run_dir.resolve()
    results = args.results or ROOT / "benchmarks" / "paper" / "results" / run_dir.name
    report, recomputed = build_report(run_dir)
    (run_dir / "report.md").write_text(report, encoding="utf-8")
    write_json(run_dir / "recomputed.json", recomputed)
    shutil.copy2(ROOT / "benchmarks" / "paper" / "README.md", run_dir / "README.md")
    required = ["protocol.json", "tool_check.log", "README.md",
                "automation/automation.csv", "automation/automation_records.json",
                "automation/illustrations.md", "automation/jasper.csv", "crt/paired/paired.csv",
                "crt/paired/per_rule.csv", "crt/paired/changed_cases.csv", "crt/paired/paired_summary.json",
                "crt/paired/cases_merged.jsonl", "directed/directed.csv", "directed/directed_faults.csv",
                "directed/time_models.csv", "directed/directed_summary.json", "scaling_v2/scaling.csv",
                "scaling_v2/scaling_medians.csv", "scaling_v2/scaling_records.json", "audit/audit.csv",
                "audit/audit_summary.json", "crux/results.json", "crux/summary.md", "handshake/handshake.csv",
                "handshake/handshake_records.json", "handshake/trace_excerpts.json", "report.md", "recomputed.json",
                "cases.jsonl", "crossings.jsonl", "recompute.json", "source_final.json", "automation.csv", "paired.csv", "per_rule.csv",
                "changed_cases.csv", "directed.csv", "time_models.csv", "scaling.csv", "audit.csv",
                "commands.jsonl", "unit_tests.log", "full_flow.log"]
    if (run_dir / "assignment_pairs.csv").is_file():
        required.append("assignment_pairs.csv")
    missing = [name for name in required if not (run_dir / name).is_file()]
    evidence = run_dir / "evidence.tar.gz"
    with tarfile.open(evidence, "w:gz") as archive:
        archive.add(run_dir / "protocol.json", arcname=f"{run_dir.name}/protocol.json")
        for name in ("automation", "crt", "directed", "scaling_v2", "handshake", "audit", "crux"):
            path = run_dir / name
            if path.is_dir():
                archive.add(path, arcname=f"{run_dir.name}/{name}")
        archive.add(run_dir / "report.md", arcname=f"{run_dir.name}/report.md")
        for name in required:
            path = run_dir / name
            if path.is_file() and path.parent == run_dir:
                archive.add(path, arcname=f"{run_dir.name}/{name}")
    commands = load_json(run_dir / "protocol.json")["commands"]
    if "scaling" in commands:
        commands["scaling"] = commands["scaling"].replace("/scaling ", "/scaling_v2 ")
    manifest = {"run_id": run_dir.name, "missing_required": missing,
                "protocol_sha256": sha256(run_dir / "protocol.json"),
                "source_final_sha256": sha256(run_dir / "source_final.json") if (run_dir / "source_final.json").is_file() else None,
                "commands": commands, "command_history": "commands.jsonl",
                "environment": load_json(run_dir / "protocol.json")["environment"],
                "evidence_archive": {"path": evidence.name, "sha256": sha256(evidence),
                                     "bytes": evidence.stat().st_size},
                "files": file_manifest(run_dir, [run_dir / name for name in required if (run_dir / name).is_file()])}
    write_json(run_dir / "manifest.json", manifest)
    results.mkdir(parents=True, exist_ok=True)
    for name in required + ["manifest.json"]:
        source = run_dir / name
        if source.is_file():
            target = results / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    shutil.copy2(evidence, results / evidence.name)
    print(f"report: {run_dir / 'report.md'}")
    print(f"manifest: {run_dir / 'manifest.json'}")
    print(f"missing: {missing}")
    return int(bool(missing))


if __name__ == "__main__":
    raise SystemExit(main())
